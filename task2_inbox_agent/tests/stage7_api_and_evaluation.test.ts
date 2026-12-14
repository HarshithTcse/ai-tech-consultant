import http from "node:http";
import type { AddressInfo } from "node:net";
import { afterEach, describe, expect, it } from "vitest";
import { buildInboxAgentServer } from "../src/api/index.js";
import { classifyCliFailure } from "../src/api/portalRoutes.js";
import type { LlmTextClient } from "../src/classification/index.js";
import { loadConfig } from "../src/config/index.js";
import { runEvaluationSuite } from "../src/evaluation/index.js";
import { KnowledgeBrainClient } from "../src/knowledge_client/index.js";

async function startKbServer() {
  const server = http.createServer((req, res) => {
    const chunks: Buffer[] = [];
    req.on("data", (c: Buffer) => chunks.push(c));
    req.on("end", () => {
      if (req.url === "/health") {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            status: "ok",
            database: "ok",
            environment: "test",
            last_sync_at: null,
          }),
        );
        return;
      }
      const body = chunks.length
        ? (JSON.parse(Buffer.concat(chunks).toString("utf8")) as { question?: string })
        : {};
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(
        JSON.stringify({
          question: body.question ?? "question",
          answer: "Go to My Members > Member Categories and click Import Categories CSV.",
          abstained: false,
          abstention_reason: null,
          answer_confidence: "high",
          retrieval_relevance: {
            best_distance: 0.14,
            retrieved_chunks: 1,
            retrieval_ms: 3.0,
            embedding_model: "text-embedding-3-small",
          },
          citations: [
            {
              article_id: "5000558401",
              title: "How To Import Categories Via CSV File",
              section_heading: "Step 2",
              source_url:
                "https://support.brilliantdirectories.com/support/solutions/articles/5000558401",
              chunk_kind: "text",
              distance: 0.14,
            },
          ],
          model_name: "claude-sonnet-4-6",
          generation_ms: 42.0,
        }),
      );
    });
  });

  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const addr = server.address() as AddressInfo;
  let closed = false;
  return {
    baseUrl: `http://127.0.0.1:${addr.port}`,
    close: () => {
      if (closed) return Promise.resolve();
      closed = true;
      server.closeAllConnections?.();
      return new Promise<void>((resolve, reject) => {
        server.close((err) => {
          if (err && (err as NodeJS.ErrnoException).code !== "ERR_SERVER_NOT_RUNNING") {
            reject(err);
            return;
          }
          resolve();
        });
      });
    },
  };
}

function createApiMockLlm(): LlmTextClient {
  return {
    modelName: "claude-sonnet-4-6",
    async generateText({ systemPrompt }) {
      if (systemPrompt.includes("email classification engine")) {
        return {
          modelName: "claude-sonnet-4-6",
          text: JSON.stringify({
            category: "HOW_TO_SUPPORT",
            subtype: "CATEGORY_CSV_IMPORT",
            shortSummary: "Customer wants steps to import categories from CSV.",
            customerIntent: "Import categories via CSV",
            urgency: "LOW",
            sentiment: "POSITIVE",
            importantExtractedDetails: {},
            requiresPreviousContext: false,
            requiresHumanReview: false,
            confidence: 0.95,
            knowledgeQuestions: ["How do I import categories via CSV file?"],
          }),
        };
      }
      if (systemPrompt.includes("extract concise, reusable, PII-free")) {
        return {
          modelName: "claude-sonnet-4-6",
          text: JSON.stringify({
            corrections: ["Clarified step formatting"],
            preferences: ["Use concise numbered steps."],
          }),
        };
      }
      return {
        modelName: "claude-sonnet-4-6",
        text: JSON.stringify({
          suggestedSubject: "Re: How do I import member categories from a CSV file?",
          replyBody:
            "Hi Sarah,\n\nPlease open My Members > Member Categories and click Import Categories CSV.\n\nBest regards,\nBrilliant Directories Support",
          replyType: "KNOWLEDGE_BASED",
          reasoningSummary: "Grounded in CSV category import documentation.",
          missingInformationQuestions: [],
          usedCitationIndices: [1],
        }),
      };
    },
  };
}

describe("Stage 7: Fastify API, Dashboard UI & Full Workflow Integration", () => {
  const cleanups: Array<() => Promise<void>> = [];

  afterEach(async () => {
    while (cleanups.length > 0) {
      const fn = cleanups.pop();
      if (fn) await fn();
    }
  });

  it("serves dashboard UI, exposes safe /health without secrets, and completes full inbox workflow", async () => {
    const kbSrv = await startKbServer();
    cleanups.push(kbSrv.close);

    const fakeApiKey = "sk-ant-secret-key-should-never-leak-99999";
    const config = loadConfig({
      env: {
        INBOX_DB_PATH: ":memory:",
        KB_API_BASE_URL: kbSrv.baseUrl,
        ANTHROPIC_API_KEY: fakeApiKey,
      },
      loadDotEnv: false,
    });

    const server = buildInboxAgentServer({
      config,
      llmClient: createApiMockLlm(),
      kbClient: new KnowledgeBrainClient({ baseUrl: kbSrv.baseUrl }),
    });
    cleanups.push(() => server.close());

    // 1. UI endpoints (Command Center + Inbox + Portal subpages)
    const portalRes = await server.app.inject({ method: "GET", url: "/" });
    expect(portalRes.statusCode).toBe(200);
    expect(portalRes.body).toContain("AI Tech Consultant");
    expect(portalRes.body).toContain("Open Knowledge Brain");
    expect(portalRes.body).toContain("Open Inbox Agent");
    expect(portalRes.body).toContain("Open Meeting-to-Scope");
    expect(portalRes.body).not.toContain(fakeApiKey);

    const uiRes = await server.app.inject({ method: "GET", url: "/inbox" });
    expect(uiRes.statusCode).toBe(200);
    expect(uiRes.body).toContain("Inbox Agent Console");
    expect(uiRes.body).not.toContain(fakeApiKey);

    const kbPageRes = await server.app.inject({ method: "GET", url: "/knowledge-brain" });
    expect(kbPageRes.statusCode).toBe(200);
    expect(kbPageRes.body).toContain("Knowledge Brain Q&amp;A");

    const m2sPageRes = await server.app.inject({ method: "GET", url: "/meeting-to-scope" });
    expect(m2sPageRes.statusCode).toBe(200);
    expect(m2sPageRes.body).toContain("Meeting-to-Scope Guided Workflow");

    const portalStatusRes = await server.app.inject({ method: "GET", url: "/api/portal/status" });
    expect(portalStatusRes.statusCode).toBe(200);
    expect(portalStatusRes.body).not.toContain(fakeApiKey);
    const portalJson = portalStatusRes.json();
    expect(portalJson.knowledgeBrain.inventoryStatus).toBe("Knowledge base empty");
    expect(portalJson.inboxAgent.globalKillSwitch).toBe(true);
    expect(portalJson.inboxAgent.autoSendEnabled).toBe(false);

    const portalAskRes = await server.app.inject({
      method: "POST",
      url: "/api/portal/knowledge-brain/ask",
      payload: { question: "How to import categories?" },
    });
    expect(portalAskRes.statusCode).toBe(200);
    expect(portalAskRes.json().data.citations).toHaveLength(1);

    const badM2sRes = await server.app.inject({
      method: "POST",
      url: "/api/portal/meeting-to-scope/run",
      payload: { action: "review_doc", docId: "../bad;rm -rf" },
    });
    expect(badM2sRes.statusCode).toBe(400);

    // Accurate HTTP status classification for Task 3 CLI errors
    expect(
      classifyCliFailure("", "credit balance is too low", null, false).httpStatus,
    ).toBe(402);
    expect(
      classifyCliFailure("", "", { error_type: "ConfigurationError", detail: "missing key" }, false).httpStatus,
    ).toBe(503);
    expect(
      classifyCliFailure("", "", { error_type: "DocumentNotFoundError", detail: "nope" }, false).httpStatus,
    ).toBe(404);
    expect(
      classifyCliFailure("", "", { error_type: "ReleaseGateError", detail: "still DRAFT" }, false).httpStatus,
    ).toBe(400);
    expect(classifyCliFailure("", "", null, true).httpStatus).toBe(504);
    expect(
      classifyCliFailure("", "Task 1 returned HTTP 502", null, false).httpStatus,
    ).toBe(503);

    const jsRes = await server.app.inject({ method: "GET", url: "/ui/app.js" });
    expect(jsRes.statusCode).toBe(200);

    // 2. Health endpoint never exposes API key and reports safe defaults
    const healthRes = await server.app.inject({ method: "GET", url: "/health" });
    expect(healthRes.statusCode).toBe(200);
    expect(healthRes.body).not.toContain(fakeApiKey);
    const healthJson = healthRes.json();
    expect(healthJson.mockProviderOnly).toBe(true);
    expect(healthJson.automation.autoSendEnabled).toBe(false);
    expect(healthJson.automation.globalKillSwitch).toBe(true);
    expect(healthJson.kbHealth.healthy).toBe(true);

    // 3. Seed 52 sample fixtures and search
    const seedRes = await server.app.inject({
      method: "POST",
      url: "/api/emails/seed-fixtures",
    });
    expect(seedRes.statusCode).toBe(200);
    expect(seedRes.json().seededCount).toBe(52);

    const listRes = await server.app.inject({
      method: "GET",
      url: "/api/emails?search=categories",
    });
    expect(listRes.statusCode).toBe(200);
    expect(listRes.json().total).toBeGreaterThanOrEqual(1);

    // 4. Classify -> Draft -> Regenerate -> Approve & Edit flows
    const draftRes = await server.app.inject({
      method: "POST",
      url: "/api/emails/email-001/draft",
      payload: { actor: "reviewer-1" },
    });
    expect(draftRes.statusCode).toBe(200);
    const draft1 = draftRes.json().draft;
    expect(draft1.citations).toHaveLength(1);
    expect(draft1.status).toBe("PENDING_REVIEW");

    const regenRes = await server.app.inject({
      method: "POST",
      url: "/api/emails/email-001/regenerate",
      payload: { actor: "reviewer-1" },
    });
    expect(regenRes.statusCode).toBe(200);
    const draft2 = regenRes.json().draft;
    expect(draft2.draftId).not.toBe(draft1.draftId);

    // Auto-send gate must block while kill switch active and streak < 20
    const autoSendBlocked = await server.app.inject({
      method: "POST",
      url: "/api/emails/email-001/auto-send",
      payload: { draftId: draft2.draftId },
    });
    expect(autoSendBlocked.statusCode).toBe(200);
    expect(autoSendBlocked.json().sent).toBe(false);
    expect(autoSendBlocked.json().blockedReasons).toContain(
      "Global kill switch is active.",
    );

    // Approve unchanged
    const approveRes = await server.app.inject({
      method: "POST",
      url: "/api/emails/email-001/approve",
      payload: { draftId: draft2.draftId, actor: "reviewer-1" },
    });
    expect(approveRes.statusCode).toBe(200);
    expect(approveRes.json().subtypeStreak).toBe(1);
    expect(approveRes.json().sendRecord.simulatedOnly).toBe(true);

    // Edit flow on email-002 resets streak
    const draftEmail2 = await server.app.inject({
      method: "POST",
      url: "/api/emails/email-002/draft",
      payload: { actor: "reviewer-1" },
    });
    const d2 = draftEmail2.json().draft;
    const editRes = await server.app.inject({
      method: "POST",
      url: "/api/emails/email-002/edit",
      payload: {
        draftId: d2.draftId,
        editedBody: "1. Click Forgot Password on the login screen.",
        actor: "reviewer-1",
      },
    });
    expect(editRes.statusCode).toBe(200);
    expect(editRes.json().subtypeStreak).toBe(0);

    // 5. Learning & Automation dashboards
    const metricsRes = await server.app.inject({
      method: "GET",
      url: "/api/learning/metrics",
    });
    expect(metricsRes.statusCode).toBe(200);
    expect(metricsRes.json().totalLearningEvents).toBe(2);

    const autoStatusRes = await server.app.inject({
      method: "GET",
      url: "/api/automation/status",
    });
    expect(autoStatusRes.statusCode).toBe(200);
    expect(autoStatusRes.json().globalSettings.globalKillSwitch).toBe(true);

    // Enabling global auto-send without confirmation=true returns 400
    const unconfirmedGlobal = await server.app.inject({
      method: "POST",
      url: "/api/automation/global",
      payload: { enabled: true, confirmed: false, actor: "admin", reason: "test" },
    });
    expect(unconfirmedGlobal.statusCode).toBe(400);

    // Validation errors return 400 safely
    const badIngest = await server.app.inject({
      method: "POST",
      url: "/api/emails/ingest",
      payload: { emails: [] },
    });
    expect(badIngest.statusCode).toBe(400);
  }, 15_000);

  it("runs the 37-case offline evaluation suite across holdout, KB, drafting, learning, and automation", async () => {
    const report = await runEvaluationSuite({ mode: "OFFLINE_MOCKED" });

    expect(report.mode).toBe("OFFLINE_MOCKED");
    expect(report.totalCases).toBeGreaterThanOrEqual(20);
    expect(report.totalCases).toBe(37);
    expect(report.failedCases).toBe(0);
    expect(report.overallPassRate).toBe(1);
    expect(report.holdoutClassificationAccuracy).toBe(1);
    expect(report.totalInputTokens).toBeNull();
  });
});
