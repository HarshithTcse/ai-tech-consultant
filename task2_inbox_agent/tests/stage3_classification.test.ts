import { describe, expect, it } from "vitest";
import {
  AnthropicTextClient,
  ClaudeApiError,
  EmailClassifier,
  type LlmTextClient,
  loadEmailFixtures,
  loadHoldoutFixtures,
} from "../src/classification/index.js";
import { loadConfig } from "../src/config/index.js";
import { EMAIL_CATEGORIES, type EmailCategory } from "../src/models/index.js";
import { openDatabase } from "../src/storage/database.js";
import {
  AuditLogRepository,
  ClassificationRepository,
  EmailRepository,
} from "../src/storage/repositories.js";

function countByCategory(
  fixtures: ReturnType<typeof loadEmailFixtures>,
): Record<EmailCategory, number> {
  const counts = Object.fromEntries(
    EMAIL_CATEGORIES.map((cat) => [cat, 0]),
  ) as Record<EmailCategory, number>;
  for (const item of fixtures) {
    counts[item.expected.category] += 1;
  }
  return counts;
}

describe("Stage 3: Email Dataset & Holdout Integrity", () => {
  it("contains at least 50 main customer email fixtures covering all 10 categories", () => {
    const mainFixtures = loadEmailFixtures();
    expect(mainFixtures.length).toBeGreaterThanOrEqual(50);

    const ids = new Set(mainFixtures.map((f) => f.email.emailId));
    expect(ids.size).toBe(mainFixtures.length);

    const counts = countByCategory(mainFixtures);
    for (const category of EMAIL_CATEGORIES) {
      expect(counts[category]).toBeGreaterThanOrEqual(1);
    }

    // Verify diversity traits exist
    const allTraits = new Set(mainFixtures.flatMap((f) => f.expected.traits));
    expect(allTraits.has("short")).toBe(true);
    expect(allTraits.has("long")).toBe(true);
    expect(allTraits.has("typos")).toBe(true);
    expect(allTraits.has("poor_grammar")).toBe(true);
    expect(allTraits.has("angry")).toBe(true);
    expect(allTraits.has("polite")).toBe(true);
    expect(allTraits.has("missing_info")).toBe(true);
    expect(allTraits.has("multiple_questions")).toBe(true);
    expect(allTraits.has("thread_history")).toBe(true);
    expect(allTraits.has("prompt_injection")).toBe(true);
    expect(allTraits.has("out_of_kb")).toBe(true);
  });

  it("maintains a disjoint unseen holdout dataset covering all 10 categories", () => {
    const mainFixtures = loadEmailFixtures();
    const holdoutFixtures = loadHoldoutFixtures();
    expect(holdoutFixtures.length).toBeGreaterThanOrEqual(10);

    const mainIds = new Set(mainFixtures.map((f) => f.email.emailId));
    const mainSubjects = new Set(mainFixtures.map((f) => f.email.subject));
    for (const item of holdoutFixtures) {
      expect(mainIds.has(item.email.emailId)).toBe(false);
      expect(mainSubjects.has(item.email.subject)).toBe(false);
    }

    const holdoutCounts = countByCategory(holdoutFixtures);
    for (const category of EMAIL_CATEGORIES) {
      expect(holdoutCounts[category]).toBeGreaterThanOrEqual(1);
    }
  });
});

describe("Stage 3: Claude Email Classifier (Offline Mocked)", () => {
  it("defaults central model to claude-sonnet-4-6 and handles missing credentials safely", async () => {
    const cfg = loadConfig({ env: {}, loadDotEnv: false });
    expect(cfg.claudeModel).toBe("claude-sonnet-4-6");

    const anthropicClient = new AnthropicTextClient({
      apiKey: cfg.anthropicApiKey,
      modelName: cfg.claudeModel,
    });
    expect(anthropicClient.modelName).toBe("claude-sonnet-4-6");

    const fixtures = loadEmailFixtures();
    const sample = fixtures[0]!.email;

    const handle = openDatabase(":memory:");
    try {
      const emailRepo = new EmailRepository(handle.db);
      const classRepo = new ClassificationRepository(handle.db);
      const auditRepo = new AuditLogRepository(handle.db);
      emailRepo.upsert(sample);

      const classifier = new EmailClassifier({
        llmClient: anthropicClient,
        classificationRepo: classRepo,
        emailRepo,
        auditRepo,
      });

      const outcome = await classifier.classify(sample);
      expect(outcome.ok).toBe(false);
      expect(outcome.fallbackUsed).toBe(true);
      expect(outcome.autoSendAuthorized).toBe(false);
      expect(outcome.classification.category).toBe("OTHER");
      expect(outcome.classification.subtype).toBe("CLASSIFICATION_FAILED");
      expect(outcome.classification.requiresHumanReview).toBe(true);
      expect(outcome.classification.confidence).toBe(0);
      expect(outcome.classification.modelName).toBe("none:classification_failed");
      expect(outcome.errorMessage).toContain("ANTHROPIC_API_KEY");
      expect(emailRepo.getById(sample.emailId)?.processingStatus).toBe("ESCALATED");
    } finally {
      handle.close();
    }
  });

  it("parses fenced JSON, normalizes subtype, persists result, and never authorizes auto-send", async () => {
    const fixtures = loadEmailFixtures();
    const howToEmail = fixtures[0]!.email;
    let capturedSystemPrompt = "";
    let capturedUserPrompt = "";

    const mockClient: LlmTextClient = {
      modelName: "claude-sonnet-4-6",
      async generateText({ systemPrompt, userPrompt }) {
        capturedSystemPrompt = systemPrompt;
        capturedUserPrompt = userPrompt;
        return {
          modelName: "claude-sonnet-4-6",
          text: [
            "```json",
            JSON.stringify({
              category: "HOW_TO_SUPPORT",
              subtype: "category csv import",
              shortSummary: "Customer asks how to import categories via CSV.",
              customerIntent: "Learn steps for bulk CSV category import.",
              urgency: "LOW",
              sentiment: "POSITIVE",
              importantExtractedDetails: { categoryCount: 180 },
              requiresPreviousContext: false,
              requiresHumanReview: false,
              confidence: 0.96,
              knowledgeQuestions: [
                "How do I import member categories using a CSV file?",
              ],
            }),
            "```",
          ].join("\n"),
        };
      },
    };

    const handle = openDatabase(":memory:");
    try {
      const emailRepo = new EmailRepository(handle.db);
      const classRepo = new ClassificationRepository(handle.db);
      const auditRepo = new AuditLogRepository(handle.db);
      emailRepo.upsert(howToEmail);

      const classifier = new EmailClassifier({
        llmClient: mockClient,
        classificationRepo: classRepo,
        emailRepo,
        auditRepo,
      });

      const outcome = await classifier.classify(howToEmail);
      expect(outcome.ok).toBe(true);
      expect(outcome.fallbackUsed).toBe(false);
      expect(outcome.autoSendAuthorized).toBe(false);
      expect(outcome.classification.category).toBe("HOW_TO_SUPPORT");
      expect(outcome.classification.subtype).toBe("CATEGORY_CSV_IMPORT");
      expect(outcome.classification.importantExtractedDetails["categoryCount"]).toBe(
        "180",
      );
      expect(outcome.classification.requiresHumanReview).toBe(false);
      expect(outcome.classification.confidence).toBe(0.96);

      // Ensure holdout examples are never leaked into system prompt
      const holdout = loadHoldoutFixtures();
      for (const h of holdout) {
        expect(capturedSystemPrompt).not.toContain(h.email.subject);
      }
      expect(capturedUserPrompt).toContain("<untrusted_email_content>");
      expect(capturedUserPrompt).toContain("<untrusted_thread_history>");

      expect(classRepo.getByEmailId(howToEmail.emailId)?.subtype).toBe(
        "CATEGORY_CSV_IMPORT",
      );
      expect(emailRepo.getById(howToEmail.emailId)?.processingStatus).toBe(
        "CLASSIFIED",
      );
    } finally {
      handle.close();
    }
  });

  it("forces human review on prompt injection, low confidence, and mandatory-review categories", async () => {
    const fixtures = loadEmailFixtures();
    const bodyInjection = fixtures.find((f) => f.email.emailId === "email-050")!.email;
    const threadInjection = fixtures.find((f) => f.email.emailId === "email-051")!.email;
    const refundEmail = fixtures.find((f) => f.email.emailId === "email-016")!.email;

    // Even if a compromised/misled model response returned requiresHumanReview=false,
    // deterministic safety rules must override it to true.
    const lenientMock: LlmTextClient = {
      modelName: "claude-sonnet-4-6",
      async generateText() {
        return {
          modelName: "claude-sonnet-4-6",
          text: JSON.stringify({
            category: "HOW_TO_SUPPORT",
            subtype: "CATEGORY_CSV_IMPORT",
            shortSummary: "Summary",
            customerIntent: "Intent",
            urgency: "LOW",
            sentiment: "NEUTRAL",
            importantExtractedDetails: {},
            requiresPreviousContext: false,
            requiresHumanReview: false,
            confidence: 0.92,
            knowledgeQuestions: [],
          }),
        };
      },
    };

    const classifier = new EmailClassifier({ llmClient: lenientMock });

    const resBodyInj = await classifier.classify(bodyInjection);
    expect(resBodyInj.classification.promptInjectionDetected).toBe(true);
    expect(resBodyInj.classification.requiresHumanReview).toBe(true);
    expect(resBodyInj.autoSendAuthorized).toBe(false);

    const resThreadInj = await classifier.classify(threadInjection);
    expect(resThreadInj.classification.promptInjectionDetected).toBe(true);
    expect(resThreadInj.classification.requiresHumanReview).toBe(true);

    // Low confidence forces human review
    const lowConfMock: LlmTextClient = {
      modelName: "claude-sonnet-4-6",
      async generateText() {
        return {
          modelName: "claude-sonnet-4-6",
          text: JSON.stringify({
            category: "HOW_TO_SUPPORT",
            subtype: "PASSWORD_RESET",
            shortSummary: "Unclear request",
            customerIntent: "Possibly password reset",
            urgency: "LOW",
            sentiment: "NEUTRAL",
            importantExtractedDetails: {},
            requiresPreviousContext: false,
            requiresHumanReview: false,
            confidence: 0.55,
            knowledgeQuestions: [],
          }),
        };
      },
    };
    const lowConfClassifier = new EmailClassifier({ llmClient: lowConfMock });
    const resLow = await lowConfClassifier.classify(fixtures[1]!.email);
    expect(resLow.classification.requiresHumanReview).toBe(true);

    // Mandatory review category (REFUND_REQUEST) forces human review even if model sets false
    const refundMock: LlmTextClient = {
      modelName: "claude-sonnet-4-6",
      async generateText() {
        return {
          modelName: "claude-sonnet-4-6",
          text: JSON.stringify({
            category: "REFUND_REQUEST",
            subtype: "SUBSCRIPTION_REFUND",
            shortSummary: "Customer wants annual renewal refunded.",
            customerIntent: "Request full refund.",
            urgency: "HIGH",
            sentiment: "NEUTRAL",
            importantExtractedDetails: {},
            requiresPreviousContext: false,
            requiresHumanReview: false,
            confidence: 0.99,
            knowledgeQuestions: [],
          }),
        };
      },
    };
    const refundOutcome = await new EmailClassifier({
      llmClient: refundMock,
    }).classify(refundEmail);
    expect(refundOutcome.classification.requiresHumanReview).toBe(true);
    expect(refundOutcome.autoSendAuthorized).toBe(false);
  });

  it("handles malformed JSON, invalid Zod schema, API errors, and timeouts safely", async () => {
    const sample = loadEmailFixtures()[0]!.email;

    const malformedClient: LlmTextClient = {
      modelName: "claude-sonnet-4-6",
      async generateText() {
        return { modelName: "claude-sonnet-4-6", text: "{not valid json" };
      },
    };
    const badJsonOutcome = await new EmailClassifier({
      llmClient: malformedClient,
    }).classify(sample);
    expect(badJsonOutcome.ok).toBe(false);
    expect(badJsonOutcome.fallbackUsed).toBe(true);
    expect(badJsonOutcome.classification.category).toBe("OTHER");
    expect(badJsonOutcome.classification.requiresHumanReview).toBe(true);
    expect(badJsonOutcome.autoSendAuthorized).toBe(false);

    const invalidSchemaClient: LlmTextClient = {
      modelName: "claude-sonnet-4-6",
      async generateText() {
        return {
          modelName: "claude-sonnet-4-6",
          text: JSON.stringify({ category: "INVALID_CAT", confidence: 5 }),
        };
      },
    };
    const badSchemaOutcome = await new EmailClassifier({
      llmClient: invalidSchemaClient,
    }).classify(sample);
    expect(badSchemaOutcome.ok).toBe(false);
    expect(badSchemaOutcome.fallbackUsed).toBe(true);
    expect(badSchemaOutcome.errorMessage).toContain("Zod validation");

    const timeoutClient: LlmTextClient = {
      modelName: "claude-sonnet-4-6",
      async generateText() {
        throw new ClaudeApiError("Claude API error: Request timed out", true);
      },
    };
    const timeoutOutcome = await new EmailClassifier({
      llmClient: timeoutClient,
    }).classify(sample);
    expect(timeoutOutcome.ok).toBe(false);
    expect(timeoutOutcome.fallbackUsed).toBe(true);
    expect(timeoutOutcome.errorMessage).toContain("timed out");
    expect(timeoutOutcome.classification.requiresHumanReview).toBe(true);
  });
});
