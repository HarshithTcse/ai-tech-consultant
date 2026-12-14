import fs from "node:fs";
import path from "node:path";
import { z } from "zod";
import { TASK2_ROOT } from "../config/index.js";
import {
  type ClassificationResult,
  CustomerEmailSchema,
  EmailCategorySchema,
  EmailSentimentSchema,
  EmailUrgencySchema,
  SubtypeKeySchema,
} from "../models/index.js";

export const EmailFixtureExpectedSchema = z.object({
  category: EmailCategorySchema,
  subtype: SubtypeKeySchema,
  urgency: EmailUrgencySchema,
  requiresHumanReview: z.boolean(),
  traits: z.array(z.string()).default([]),
});
export type EmailFixtureExpected = z.infer<typeof EmailFixtureExpectedSchema>;

export const EmailFixtureSchema = z.object({
  email: CustomerEmailSchema,
  expected: EmailFixtureExpectedSchema,
});
export type EmailFixture = z.infer<typeof EmailFixtureSchema>;

export function loadEmailFixtures(
  relativeOrAbsolutePath = path.join(TASK2_ROOT, "fixtures", "customer_emails.json"),
): EmailFixture[] {
  const resolved = path.isAbsolute(relativeOrAbsolutePath)
    ? relativeOrAbsolutePath
    : path.resolve(TASK2_ROOT, relativeOrAbsolutePath);
  const raw = fs.readFileSync(resolved, "utf8");
  return EmailFixtureSchema.array().parse(JSON.parse(raw));
}

export function loadHoldoutFixtures(
  relativeOrAbsolutePath = path.join(
    TASK2_ROOT,
    "fixtures",
    "unseen_holdout_emails.json",
  ),
): EmailFixture[] {
  return loadEmailFixtures(relativeOrAbsolutePath);
}

const NormalizedSubtypeSchema = z
  .string()
  .trim()
  .min(1)
  .max(64)
  .transform((val) =>
    val
      .toUpperCase()
      .replace(/[^A-Z0-9]+/g, "_")
      .replace(/^_+|_+$/g, ""),
  )
  .pipe(SubtypeKeySchema);

export const ClaudeClassificationOutputSchema = z.object({
  category: EmailCategorySchema,
  subtype: NormalizedSubtypeSchema,
  shortSummary: z.string().trim().min(1).max(400),
  customerIntent: z.string().trim().min(1).max(300),
  urgency: EmailUrgencySchema,
  sentiment: EmailSentimentSchema,
  importantExtractedDetails: z
    .record(z.string(), z.union([z.string(), z.number(), z.boolean(), z.null()]))
    .default({})
    .transform((obj) => {
      const normalized: Record<string, string> = {};
      for (const [key, value] of Object.entries(obj)) {
        if (value !== null && value !== undefined) {
          normalized[key] = String(value);
        }
      }
      return normalized;
    }),
  requiresPreviousContext: z.boolean(),
  requiresHumanReview: z.boolean(),
  confidence: z.number().min(0).max(1),
  knowledgeQuestions: z.array(z.string().trim().min(1)).max(5).default([]),
});
export type ClaudeClassificationOutput = z.infer<
  typeof ClaudeClassificationOutputSchema
>;

export interface LlmTextResponse {
  text: string;
  modelName: string;
  inputTokens?: number | null;
  outputTokens?: number | null;
}

export interface LlmTextClient {
  readonly modelName: string;
  generateText(params: {
    systemPrompt: string;
    userPrompt: string;
    maxTokens?: number;
    temperature?: number;
  }): Promise<LlmTextResponse>;
}

export interface ClassificationOutcome {
  ok: boolean;
  classification: ClassificationResult;
  fallbackUsed: boolean;
  errorMessage: string | null;
  /** Classification alone can NEVER authorize automatic sending. */
  autoSendAuthorized: false;
  injectionSignals: string[];
}
