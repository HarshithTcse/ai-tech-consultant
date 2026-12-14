import Anthropic from "@anthropic-ai/sdk";
import type { StructuredLogger } from "../config/index.js";
import type { LlmTextClient, LlmTextResponse } from "./schemas.js";

export class MissingAnthropicCredentialsError extends Error {
  constructor() {
    super("ANTHROPIC_API_KEY is not configured.");
    this.name = "MissingAnthropicCredentialsError";
  }
}

export class ClaudeApiError extends Error {
  constructor(
    message: string,
    public readonly retryable: boolean,
    public readonly statusCode?: number,
  ) {
    super(message);
    this.name = "ClaudeApiError";
  }
}

export interface AnthropicTextClientOptions {
  apiKey: string | undefined;
  modelName?: string;
  timeoutMs?: number;
  maxRetries?: number;
  logger?: StructuredLogger;
}

export class AnthropicTextClient implements LlmTextClient {
  readonly modelName: string;
  private readonly client: Anthropic | null;
  private readonly timeoutMs: number;
  private readonly maxRetries: number;
  private readonly logger: StructuredLogger | undefined;

  constructor(options: AnthropicTextClientOptions) {
    this.modelName = options.modelName ?? "claude-sonnet-4-6";
    this.timeoutMs = options.timeoutMs ?? 30000;
    this.maxRetries = options.maxRetries ?? 2;
    this.logger = options.logger;

    const trimmedKey = options.apiKey?.trim();
    this.client =
      trimmedKey && trimmedKey.length > 0
        ? new Anthropic({
            apiKey: trimmedKey,
            timeout: this.timeoutMs,
            maxRetries: this.maxRetries,
          })
        : null;
  }

  async generateText(params: {
    systemPrompt: string;
    userPrompt: string;
    maxTokens?: number;
    temperature?: number;
  }): Promise<LlmTextResponse> {
    if (!this.client) {
      throw new MissingAnthropicCredentialsError();
    }

    try {
      const response = await this.client.messages.create({
        model: this.modelName,
        max_tokens: params.maxTokens ?? 1200,
        temperature: params.temperature ?? 0,
        system: params.systemPrompt,
        messages: [{ role: "user", content: params.userPrompt }],
      });

      const textParts: string[] = [];
      for (const block of response.content) {
        if (block.type === "text") {
          textParts.push(block.text);
        }
      }
      const joined = textParts.join("\n").trim();
      if (!joined) {
        throw new ClaudeApiError("Claude returned an empty text response.", false);
      }

      return {
        text: joined,
        modelName: response.model || this.modelName,
        inputTokens: response.usage.input_tokens,
        outputTokens: response.usage.output_tokens,
      };
    } catch (err) {
      if (err instanceof MissingAnthropicCredentialsError || err instanceof ClaudeApiError) {
        throw err;
      }

      const status =
        typeof (err as { status?: unknown })?.status === "number"
          ? ((err as { status: number }).status)
          : undefined;
      const errName = err instanceof Error ? err.name : "UnknownError";
      const errMsg = err instanceof Error ? err.message : String(err);
      const retryable =
        status === 429 ||
        status === 500 ||
        status === 502 ||
        status === 503 ||
        status === 529 ||
        errName === "APIConnectionTimeoutError" ||
        errName === "APIConnectionError";

      this.logger?.error("Claude API request failed", {
        modelName: this.modelName,
        status,
        retryable,
        error: errMsg,
      });

      throw new ClaudeApiError(
        `Claude API error${status !== undefined ? ` (${status})` : ""}: ${errMsg}`,
        retryable,
        status,
      );
    }
  }
}
