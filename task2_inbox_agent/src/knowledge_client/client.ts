import crypto from "node:crypto";
import type { StructuredLogger } from "../config/index.js";
import type { KnowledgeLookupResult } from "../models/index.js";
import type {
  AuditLogRepository,
  KnowledgeLookupRepository,
} from "../storage/repositories.js";
import {
  type AskOutcome,
  type HealthCheckOutcome,
  mapTask1Citation,
  type Task1AskRequest,
  Task1AskRequestSchema,
  Task1AskResponseSchema,
  Task1HealthResponseSchema,
} from "./schemas.js";

const RETRYABLE_HTTP_STATUSES = new Set([429, 502, 503, 504]);

export interface KnowledgeBrainClientOptions {
  baseUrl: string;
  timeoutMs?: number;
  maxRetries?: number;
  baseBackoffMs?: number;
  maxBackoffMs?: number;
  fetchFn?: typeof fetch;
  sleepFn?: (ms: number) => Promise<void>;
  logger?: StructuredLogger;
  lookupRepo?: KnowledgeLookupRepository;
  auditRepo?: AuditLogRepository;
}

class TransientHttpError extends Error {
  constructor(
    public readonly statusCode: number,
    message: string,
    public readonly retryAfterMs?: number,
  ) {
    super(message);
    this.name = "TransientHttpError";
  }
}

class NonRetryableHttpError extends Error {
  constructor(
    public readonly statusCode: number,
    message: string,
  ) {
    super(message);
    this.name = "NonRetryableHttpError";
  }
}

class InvalidApiResponseError extends Error {
  constructor(
    public readonly statusCode: number,
    message: string,
  ) {
    super(message);
    this.name = "InvalidApiResponseError";
  }
}

function defaultSleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function parseRetryAfterMs(headerValue: string | null): number | undefined {
  if (!headerValue) {
    return undefined;
  }
  const seconds = Number(headerValue.trim());
  if (Number.isFinite(seconds) && seconds >= 0) {
    return Math.round(seconds * 1000);
  }
  return undefined;
}

function isAbortOrTimeoutError(err: unknown): boolean {
  if (!(err instanceof Error)) {
    return false;
  }
  return err.name === "AbortError" || err.name === "TimeoutError";
}

function describeError(err: unknown): string {
  if (err instanceof Error) {
    return err.message || err.name;
  }
  return String(err);
}

export class KnowledgeBrainClient {
  private readonly baseUrl: string;
  private readonly timeoutMs: number;
  private readonly maxRetries: number;
  private readonly baseBackoffMs: number;
  private readonly maxBackoffMs: number;
  private readonly fetchFn: typeof fetch;
  private readonly sleepFn: (ms: number) => Promise<void>;
  private readonly logger: StructuredLogger | undefined;
  private readonly lookupRepo: KnowledgeLookupRepository | undefined;
  private readonly auditRepo: AuditLogRepository | undefined;

  constructor(options: KnowledgeBrainClientOptions) {
    this.baseUrl = options.baseUrl.replace(/\/+$/, "");
    this.timeoutMs = options.timeoutMs ?? 10000;
    this.maxRetries = options.maxRetries ?? 2;
    this.baseBackoffMs = options.baseBackoffMs ?? 200;
    this.maxBackoffMs = options.maxBackoffMs ?? 2000;
    this.fetchFn = options.fetchFn ?? fetch;
    this.sleepFn = options.sleepFn ?? defaultSleep;
    this.logger = options.logger;
    this.lookupRepo = options.lookupRepo;
    this.auditRepo = options.auditRepo;
  }

  async checkHealth(): Promise<HealthCheckOutcome> {
    const url = `${this.baseUrl}/health`;
    try {
      const response = await this.fetchWithTimeout(url, {
        method: "GET",
        headers: { Accept: "application/json" },
      });

      const rawText = await response.text();
      let parsedJson: unknown;
      try {
        parsedJson = JSON.parse(rawText);
      } catch {
        return {
          reachable: true,
          healthy: false,
          httpStatus: response.status,
          details: null,
          errorMessage: `Invalid JSON from /health (status ${response.status})`,
        };
      }

      const validated = Task1HealthResponseSchema.safeParse(parsedJson);
      if (!validated.success) {
        return {
          reachable: true,
          healthy: false,
          httpStatus: response.status,
          details: null,
          errorMessage: `Invalid /health response schema: ${validated.error.message}`,
        };
      }

      const healthy = response.ok && validated.data.status === "ok";
      return {
        reachable: true,
        healthy,
        httpStatus: response.status,
        details: validated.data,
        errorMessage: healthy
          ? null
          : `Knowledge Brain reported status="${validated.data.status}" (database="${validated.data.database}")`,
      };
    } catch (err) {
      return {
        reachable: false,
        healthy: false,
        httpStatus: null,
        details: null,
        errorMessage: describeError(err),
      };
    }
  }

  async ask(emailId: string, request: Task1AskRequest): Promise<AskOutcome> {
    const validatedReq = Task1AskRequestSchema.parse(request);
    const payload: Record<string, unknown> = {
      question: validatedReq.question,
      include_images: validatedReq.include_images ?? true,
    };
    if (validatedReq.top_k !== undefined && validatedReq.top_k !== null) {
      payload["top_k"] = validatedReq.top_k;
    }
    if (validatedReq.category !== undefined && validatedReq.category !== null) {
      payload["category"] = validatedReq.category;
    }
    if (validatedReq.folder !== undefined && validatedReq.folder !== null) {
      payload["folder"] = validatedReq.folder;
    }
    if (
      validatedReq.max_distance !== undefined &&
      validatedReq.max_distance !== null
    ) {
      payload["max_distance"] = validatedReq.max_distance;
    }

    const url = `${this.baseUrl}/ask`;
    let attempts = 0;

    while (attempts <= this.maxRetries) {
      attempts += 1;
      try {
        const response = await this.fetchWithTimeout(url, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Accept: "application/json",
          },
          body: JSON.stringify(payload),
        });

        if (RETRYABLE_HTTP_STATUSES.has(response.status)) {
          const retryAfterMs = parseRetryAfterMs(
            response.headers.get("retry-after"),
          );
          throw new TransientHttpError(
            response.status,
            `Knowledge Brain returned transient HTTP ${response.status}`,
            retryAfterMs,
          );
        }

        if (!response.ok) {
          throw new NonRetryableHttpError(
            response.status,
            `Knowledge Brain rejected request with HTTP ${response.status}`,
          );
        }

        const rawText = await response.text();
        let parsedJson: unknown;
        try {
          parsedJson = JSON.parse(rawText);
        } catch {
          throw new InvalidApiResponseError(
            response.status,
            "Knowledge Brain returned malformed JSON",
          );
        }

        const parsedResponse = Task1AskResponseSchema.safeParse(parsedJson);
        if (!parsedResponse.success) {
          throw new InvalidApiResponseError(
            response.status,
            `Knowledge Brain response failed schema validation: ${parsedResponse.error.issues[0]?.message ?? "invalid payload"}`,
          );
        }

        const data = parsedResponse.data;
        const citations = data.citations.map(mapTask1Citation);
        const abstained = data.abstained;
        const status = abstained ? "ABSTAINED" : "ANSWERED";

        const lookup: KnowledgeLookupResult = {
          lookupId: crypto.randomUUID(),
          emailId,
          question: validatedReq.question,
          status,
          answer: data.answer,
          abstained,
          abstentionReason: data.abstention_reason ?? null,
          answerConfidence: data.answer_confidence,
          bestDistance: data.retrieval_relevance.best_distance,
          retrievedChunks: data.retrieval_relevance.retrieved_chunks,
          citations,
          errorMessage: null,
          createdAt: new Date().toISOString(),
        };

        this.persistLookup(lookup);
        return {
          lookup,
          requiresHumanEscalation: abstained || citations.length === 0,
          attempts,
          httpStatus: response.status,
          rawModelName: data.model_name,
        };
      } catch (err) {
        if (err instanceof InvalidApiResponseError) {
          this.logger?.error("Invalid response from Task 1 /ask", {
            emailId,
            statusCode: err.statusCode,
            error: err.message,
          });
          const lookup = this.buildFailureLookup(
            emailId,
            validatedReq.question,
            "INVALID_RESPONSE",
            err.message,
          );
          this.persistLookup(lookup);
          this.recordFailureAudit(emailId, lookup.status, err.message, attempts);
          return {
            lookup,
            requiresHumanEscalation: true,
            attempts,
            httpStatus: err.statusCode,
            rawModelName: null,
          };
        }

        if (err instanceof NonRetryableHttpError) {
          this.logger?.warn("Non-retryable HTTP error from Task 1 /ask", {
            emailId,
            statusCode: err.statusCode,
            error: err.message,
          });
          const lookup = this.buildFailureLookup(
            emailId,
            validatedReq.question,
            "UNAVAILABLE",
            err.message,
          );
          this.persistLookup(lookup);
          this.recordFailureAudit(emailId, lookup.status, err.message, attempts);
          return {
            lookup,
            requiresHumanEscalation: true,
            attempts,
            httpStatus: err.statusCode,
            rawModelName: null,
          };
        }

        const canRetry = attempts <= this.maxRetries;
        if (canRetry) {
          const computedBackoff = Math.min(
            this.maxBackoffMs,
            this.baseBackoffMs * 2 ** (attempts - 1),
          );
          const delayMs =
            err instanceof TransientHttpError && err.retryAfterMs !== undefined
              ? Math.min(this.maxBackoffMs, err.retryAfterMs)
              : computedBackoff;

          this.logger?.warn("Retrying transient Task 1 /ask failure", {
            emailId,
            attempt: attempts,
            maxRetries: this.maxRetries,
            delayMs,
            error: describeError(err),
          });
          await this.sleepFn(delayMs);
          continue;
        }

        const statusCode = err instanceof TransientHttpError ? err.statusCode : null;
        const reason = isAbortOrTimeoutError(err)
          ? `Knowledge Brain request timed out after ${this.timeoutMs}ms`
          : describeError(err);

        this.logger?.error("Knowledge Brain /ask unavailable after retries", {
          emailId,
          attempts,
          statusCode,
          error: reason,
        });
        const lookup = this.buildFailureLookup(
          emailId,
          validatedReq.question,
          "UNAVAILABLE",
          reason,
        );
        this.persistLookup(lookup);
        this.recordFailureAudit(emailId, lookup.status, reason, attempts);
        return {
          lookup,
          requiresHumanEscalation: true,
          attempts,
          httpStatus: statusCode,
          rawModelName: null,
        };
      }
    }

    // Defensive fallback (unreachable given loop bounds)
    const fallback = this.buildFailureLookup(
      emailId,
      validatedReq.question,
      "UNAVAILABLE",
      "Knowledge Brain lookup exhausted attempts",
    );
    this.persistLookup(fallback);
    return {
      lookup: fallback,
      requiresHumanEscalation: true,
      attempts,
      httpStatus: null,
      rawModelName: null,
    };
  }

  private async fetchWithTimeout(
    url: string,
    init: RequestInit,
  ): Promise<Response> {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), this.timeoutMs);
    try {
      return await this.fetchFn(url, {
        ...init,
        signal: controller.signal,
      });
    } finally {
      clearTimeout(timer);
    }
  }

  private buildFailureLookup(
    emailId: string,
    question: string,
    status: "UNAVAILABLE" | "INVALID_RESPONSE",
    errorMessage: string,
  ): KnowledgeLookupResult {
    return {
      lookupId: crypto.randomUUID(),
      emailId,
      question,
      status,
      answer: null,
      abstained: true,
      abstentionReason: errorMessage,
      answerConfidence: null,
      bestDistance: null,
      retrievedChunks: 0,
      citations: [],
      errorMessage,
      createdAt: new Date().toISOString(),
    };
  }

  private persistLookup(lookup: KnowledgeLookupResult): void {
    if (!this.lookupRepo) {
      return;
    }
    this.lookupRepo.save(lookup);
  }

  private recordFailureAudit(
    emailId: string,
    status: string,
    errorMessage: string,
    attempts: number,
  ): void {
    if (!this.auditRepo) {
      return;
    }
    this.auditRepo.record({
      action: "KB_LOOKUP_ESCALATED",
      actor: "knowledge_client",
      emailId,
      details: {
        status,
        errorMessage,
        attempts,
      },
    });
  }
}
