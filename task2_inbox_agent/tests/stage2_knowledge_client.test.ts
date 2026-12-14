import http from "node:http";
import type { AddressInfo } from "node:net";
import { afterEach, describe, expect, it } from "vitest";
import { KnowledgeBrainClient } from "../src/knowledge_client/index.js";
import type { CustomerEmail } from "../src/models/index.js";
import { openDatabase } from "../src/storage/database.js";
import {
  AuditLogRepository,
  EmailRepository,
  KnowledgeLookupRepository,
} from "../src/storage/repositories.js";

type RouteHandler = (
  req: http.IncomingMessage,
  body: string,
  res: http.ServerResponse,
) => void;

async function startMockServer(handler: RouteHandler): Promise<{
  baseUrl: string;
  close: () => Promise<void>;
}> {
  const server = http.createServer((req, res) => {
    const chunks: Buffer[] = [];
    req.on("data", (chunk: Buffer) => chunks.push(chunk));
    req.on("end", () => {
      const body = Buffer.concat(chunks).toString("utf8");
      handler(req, body, res);
    });
  });

  await new Promise<void>((resolve) => {
    server.listen(0, "127.0.0.1", () => resolve());
  });

  let closed = false;
  const addr = server.address() as AddressInfo;
  return {
    baseUrl: `http://127.0.0.1:${addr.port}`,
    close: () => {
      if (closed) {
        return Promise.resolve();
      }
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

function seedSampleEmail(emailRepo: EmailRepository, emailId = "email-kb-1"): void {
  const email: CustomerEmail = {
    emailId,
    senderName: "Bob Smith",
    senderEmail: "bob@example.com",
    recipient: "support@brilliantdirectories.com",
    subject: "CSV categories import",
    body: "How do I import member categories via CSV?",
    receivedAt: "2026-12-11T09:00:00.000Z",
    threadId: "thread-kb-1",
    previousMessages: [],
    attachments: [],
    processingStatus: "RECEIVED",
  };
  emailRepo.upsert(email);
}

describe("Stage 2: Knowledge Brain HTTP Client", () => {
  const cleanups: Array<() => Promise<void>> = [];

  afterEach(async () => {
    while (cleanups.length > 0) {
      const fn = cleanups.pop();
      if (fn) {
        await fn();
      }
    }
  });

  it("checks GET /health for healthy, degraded (503), and unreachable Task 1 states", async () => {
    let mode: "ok" | "degraded" | "bad_json" = "ok";
    const srv = await startMockServer((req, _body, res) => {
      if (req.url === "/health" && req.method === "GET") {
        if (mode === "ok") {
          res.writeHead(200, { "Content-Type": "application/json" });
          res.end(
            JSON.stringify({
              status: "ok",
              database: "ok",
              environment: "local",
              last_sync_at: null,
            }),
          );
          return;
        }
        if (mode === "degraded") {
          res.writeHead(503, { "Content-Type": "application/json" });
          res.end(
            JSON.stringify({
              status: "degraded",
              database: "error",
              environment: "local",
              last_sync_at: null,
            }),
          );
          return;
        }
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end("not-json");
      }
    });
    cleanups.push(srv.close);

    const client = new KnowledgeBrainClient({ baseUrl: srv.baseUrl });

    const okHealth = await client.checkHealth();
    expect(okHealth.reachable).toBe(true);
    expect(okHealth.healthy).toBe(true);
    expect(okHealth.details?.database).toBe("ok");

    mode = "degraded";
    const degradedHealth = await client.checkHealth();
    expect(degradedHealth.reachable).toBe(true);
    expect(degradedHealth.healthy).toBe(false);
    expect(degradedHealth.httpStatus).toBe(503);
    expect(degradedHealth.details?.status).toBe("degraded");

    mode = "bad_json";
    const badHealth = await client.checkHealth();
    expect(badHealth.reachable).toBe(true);
    expect(badHealth.healthy).toBe(false);

    await srv.close();
    const downHealth = await client.checkHealth();
    expect(downHealth.reachable).toBe(false);
    expect(downHealth.healthy).toBe(false);
    expect(downHealth.httpStatus).toBeNull();
  });

  it("calls POST /ask, preserves answer and citations, and persists lookup", async () => {
    const srv = await startMockServer((req, body, res) => {
      expect(req.url).toBe("/ask");
      expect(req.method).toBe("POST");
      const parsed = JSON.parse(body) as { question: string; top_k?: number };
      expect(parsed.question).toBe("How do I import categories via CSV?");
      expect(parsed.top_k).toBe(4);

      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(
        JSON.stringify({
          question: parsed.question,
          answer: "Go to My Members > Member Categories and click Import Categories CSV.",
          abstained: false,
          abstention_reason: null,
          answer_confidence: "high",
          retrieval_relevance: {
            best_distance: 0.14,
            retrieved_chunks: 2,
            retrieval_ms: 4.5,
            embedding_model: "text-embedding-3-small",
          },
          citations: [
            {
              article_id: "5000558401",
              title: "How To Import Categories Via CSV File",
              section_heading: "Step 2: Import The Category Structure",
              source_url:
                "https://support.brilliantdirectories.com/support/solutions/articles/5000558401-how-to-import-categories-via-csv-file",
              chunk_kind: "text",
              distance: 0.14,
              image_src: null,
              image_alt: null,
            },
          ],
          model_name: "claude-sonnet-4-6",
          generation_ms: 112.4,
          input_tokens: 310,
          output_tokens: 45,
        }),
      );
    });
    cleanups.push(srv.close);

    const handle = openDatabase(":memory:");
    try {
      const emailRepo = new EmailRepository(handle.db);
      const lookupRepo = new KnowledgeLookupRepository(handle.db);
      const auditRepo = new AuditLogRepository(handle.db);
      seedSampleEmail(emailRepo, "email-kb-1");

      const client = new KnowledgeBrainClient({
        baseUrl: srv.baseUrl,
        lookupRepo,
        auditRepo,
      });

      const outcome = await client.ask("email-kb-1", {
        question: "  How do I import categories via CSV?  ",
        top_k: 4,
      });

      expect(outcome.attempts).toBe(1);
      expect(outcome.httpStatus).toBe(200);
      expect(outcome.requiresHumanEscalation).toBe(false);
      expect(outcome.lookup.status).toBe("ANSWERED");
      expect(outcome.lookup.abstained).toBe(false);
      expect(outcome.lookup.answer).toContain("Member Categories");
      expect(outcome.lookup.answerConfidence).toBe("high");
      expect(outcome.lookup.bestDistance).toBe(0.14);
      expect(outcome.lookup.retrievedChunks).toBe(2);
      expect(outcome.lookup.citations).toHaveLength(1);
      expect(outcome.lookup.citations[0]?.articleId).toBe("5000558401");
      expect(outcome.lookup.citations[0]?.title).toBe(
        "How To Import Categories Via CSV File",
      );

      const persisted = lookupRepo.listByEmailId("email-kb-1");
      expect(persisted).toHaveLength(1);
      expect(persisted[0]?.citations[0]?.sourceUrl).toContain("5000558401");
    } finally {
      handle.close();
    }
  });

  it("escalates cleanly when Task 1 abstains or returns zero citations", async () => {
    let scenario: "abstain" | "missing_citations" = "abstain";
    const srv = await startMockServer((_req, body, res) => {
      const parsed = JSON.parse(body) as { question: string };
      res.writeHead(200, { "Content-Type": "application/json" });
      if (scenario === "abstain") {
        res.end(
          JSON.stringify({
            question: parsed.question,
            answer: "I don't have enough information in the retrieved articles.",
            abstained: true,
            abstention_reason: "No sufficiently relevant chunks.",
            answer_confidence: "none",
            retrieval_relevance: {
              best_distance: null,
              retrieved_chunks: 0,
              retrieval_ms: 2.0,
              embedding_model: "text-embedding-3-small",
            },
            citations: [],
            model_name: "claude-sonnet-4-6",
            generation_ms: 0.0,
          }),
        );
        return;
      }
      res.end(
        JSON.stringify({
          question: parsed.question,
          answer: "Uncited claim.",
          abstained: false,
          abstention_reason: null,
          answer_confidence: "low",
          retrieval_relevance: {
            best_distance: 0.5,
            retrieved_chunks: 1,
            retrieval_ms: 3.0,
            embedding_model: "text-embedding-3-small",
          },
          citations: [],
          model_name: "claude-sonnet-4-6",
          generation_ms: 20.0,
        }),
      );
    });
    cleanups.push(srv.close);

    const client = new KnowledgeBrainClient({ baseUrl: srv.baseUrl });

      const abstained = await client.ask("email-abs", {
        question: "What is your refund policy SLA?",
      });
      expect(abstained.lookup.status).toBe("ABSTAINED");
      expect(abstained.lookup.abstained).toBe(true);
      expect(abstained.lookup.abstentionReason).toBe(
        "No sufficiently relevant chunks.",
      );
      expect(abstained.requiresHumanEscalation).toBe(true);

      // Verify omitted optional fields per Task 1 OpenAPI spec (e.g. omitted best_distance)
      const omittedOptionalParsed = (
        await import("../src/knowledge_client/schemas.js")
      ).Task1AskResponseSchema.parse({
        question: "test?",
        answer: "Abstained",
        abstained: true,
        answer_confidence: "none",
        retrieval_relevance: {
          retrieved_chunks: 0,
          retrieval_ms: 1.0,
          embedding_model: "text-embedding-3-small",
        },
        citations: [],
        model_name: "claude-sonnet-4-6",
        generation_ms: 0,
      });
      expect(omittedOptionalParsed.retrieval_relevance.best_distance).toBeNull();
      expect(omittedOptionalParsed.abstention_reason).toBeNull();

    scenario = "missing_citations";
    const uncited = await client.ask("email-uncited", {
      question: "Some question",
    });
    expect(uncited.requiresHumanEscalation).toBe(true);
  });

  it("retries safe transient 502/503 failures and does not retry 422 validation errors", async () => {
    let calls = 0;
    let mode: "transient_then_ok" | "validation_422" = "transient_then_ok";
    const srv = await startMockServer((_req, body, res) => {
      calls += 1;
      const parsed = JSON.parse(body) as { question: string };
      if (mode === "validation_422") {
        res.writeHead(422, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ detail: "Invalid question" }));
        return;
      }
      if (calls < 3) {
        res.writeHead(502, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ detail: "Upstream error" }));
        return;
      }
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(
        JSON.stringify({
          question: parsed.question,
          answer: "Recovered answer after transient glitch.",
          abstained: false,
          abstention_reason: null,
          answer_confidence: "medium",
          retrieval_relevance: {
            best_distance: 0.25,
            retrieved_chunks: 1,
            retrieval_ms: 4.0,
            embedding_model: "text-embedding-3-small",
          },
          citations: [
            {
              article_id: "100",
              title: "Guide",
              section_heading: null,
              source_url: "https://support.brilliantdirectories.com/a/100",
              chunk_kind: "text",
              distance: 0.25,
            },
          ],
          model_name: "claude-sonnet-4-6",
          generation_ms: 50.0,
        }),
      );
    });
    cleanups.push(srv.close);

    const client = new KnowledgeBrainClient({
      baseUrl: srv.baseUrl,
      maxRetries: 2,
      baseBackoffMs: 1,
      maxBackoffMs: 5,
    });

    const recovered = await client.ask("email-retry", {
      question: "How do I configure email templates?",
    });
    expect(calls).toBe(3);
    expect(recovered.attempts).toBe(3);
    expect(recovered.lookup.status).toBe("ANSWERED");
    expect(recovered.requiresHumanEscalation).toBe(false);

    calls = 0;
    mode = "validation_422";
    const nonRetryable = await client.ask("email-422", {
      question: "Bad payload test",
    });
    expect(calls).toBe(1);
    expect(nonRetryable.attempts).toBe(1);
    expect(nonRetryable.httpStatus).toBe(422);
    expect(nonRetryable.lookup.status).toBe("UNAVAILABLE");
    expect(nonRetryable.lookup.answer).toBeNull();
    expect(nonRetryable.lookup.abstained).toBe(true);
    expect(nonRetryable.requiresHumanEscalation).toBe(true);
  });

  it("handles timeouts, unavailable service, and invalid Zod payloads safely without inventing answers", async () => {
    const timers: Array<ReturnType<typeof setTimeout>> = [];
    let mode: "timeout" | "bad_schema" = "timeout";

    const srv = await startMockServer((_req, _body, res) => {
      if (mode === "timeout") {
        const t = setTimeout(() => {
          if (!res.writableEnded) {
            res.writeHead(200);
            res.end("{}");
          }
        }, 300);
        timers.push(t);
        return;
      }
      res.writeHead(200, { "Content-Type": "application/json" });
      // Missing required retrieval_relevance and citations fields
      res.end(JSON.stringify({ answer: "Partial broken payload", abstained: false }));
    });
    cleanups.push(async () => {
      for (const t of timers) {
        clearTimeout(t);
      }
      await srv.close();
    });

    const handle = openDatabase(":memory:");
    try {
      const emailRepo = new EmailRepository(handle.db);
      const lookupRepo = new KnowledgeLookupRepository(handle.db);
      const auditRepo = new AuditLogRepository(handle.db);
      seedSampleEmail(emailRepo, "email-err-1");
      seedSampleEmail(emailRepo, "email-err-2");

      const client = new KnowledgeBrainClient({
        baseUrl: srv.baseUrl,
        timeoutMs: 40,
        maxRetries: 1,
        baseBackoffMs: 1,
        maxBackoffMs: 5,
        lookupRepo,
        auditRepo,
      });

      const timedOut = await client.ask("email-err-1", {
        question: "Will this time out?",
      });
      expect(timedOut.attempts).toBe(2);
      expect(timedOut.lookup.status).toBe("UNAVAILABLE");
      expect(timedOut.lookup.answer).toBeNull();
      expect(timedOut.lookup.abstained).toBe(true);
      expect(timedOut.lookup.citations).toEqual([]);
      expect(timedOut.requiresHumanEscalation).toBe(true);
      expect(timedOut.lookup.errorMessage).toContain("timed out");

      mode = "bad_schema";
      const invalidSchema = await client.ask("email-err-2", {
        question: "Invalid response check?",
      });
      expect(invalidSchema.attempts).toBe(1);
      expect(invalidSchema.lookup.status).toBe("INVALID_RESPONSE");
      expect(invalidSchema.lookup.answer).toBeNull();
      expect(invalidSchema.lookup.abstained).toBe(true);
      expect(invalidSchema.requiresHumanEscalation).toBe(true);

      expect(auditRepo.listRecent(10).length).toBeGreaterThanOrEqual(2);
    } finally {
      handle.close();
    }
  });
});
