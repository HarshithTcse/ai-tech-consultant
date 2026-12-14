import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import dotenv from "dotenv";
import { z } from "zod";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
export const TASK2_ROOT = path.resolve(__dirname, "..", "..");
export const REPO_ROOT = path.resolve(TASK2_ROOT, "..");

const booleanFromEnv = z
  .union([z.boolean(), z.string()])
  .transform((val, ctx) => {
    if (typeof val === "boolean") {
      return val;
    }
    const normalized = val.trim().toLowerCase();
    if (["true", "1", "yes", "on"].includes(normalized)) {
      return true;
    }
    if (["false", "0", "no", "off"].includes(normalized)) {
      return false;
    }
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      message: `Invalid boolean env value: "${val}"`,
    });
    return z.NEVER;
  });

const ConfigSchema = z.object({
  nodeEnv: z.enum(["development", "test", "production"]).default("development"),
  host: z.string().min(1).default("127.0.0.1"),
  port: z.coerce.number().int().min(1).max(65535).default(3001),
  logLevel: z.enum(["debug", "info", "warn", "error"]).default("info"),
  kbApiBaseUrl: z
    .string()
    .url()
    .transform((url) => url.replace(/\/+$/, ""))
    .default("http://127.0.0.1:8000"),
  kbApiTimeoutMs: z.coerce.number().int().min(100).max(120000).default(10000),
  kbApiMaxRetries: z.coerce.number().int().min(0).max(5).default(2),
  anthropicApiKey: z
    .string()
    .optional()
    .transform((val) => {
      const trimmed = val?.trim();
      return trimmed && trimmed.length > 0 ? trimmed : undefined;
    }),
  anthropicKeySource: z
    .enum(["ANTHROPIC_API_KEY", "KB_ANTHROPIC_API_KEY", "NONE"])
    .default("NONE"),
  claudeModel: z.string().min(1).default("claude-sonnet-4-6"),
  claudeTimeoutMs: z.coerce.number().int().min(500).max(120000).default(30000),
  claudeMaxRetries: z.coerce.number().int().min(0).max(5).default(2),
  dbPath: z.string().min(1).default(path.join(TASK2_ROOT, "data", "inbox_agent.db")),
  autoSendEnabled: booleanFromEnv.default(false),
  globalKillSwitch: booleanFromEnv.default(true),
  autoSendStreakThreshold: z.coerce.number().int().min(1).max(1000).default(20),
  companyName: z.string().min(1).default("Brilliant Directories Support"),
});

export type AppConfig = z.infer<typeof ConfigSchema>;

export interface LoadConfigOptions {
  env?: NodeJS.ProcessEnv;
  loadDotEnv?: boolean;
  envFilePath?: string;
}

export function loadConfig(options: LoadConfigOptions = {}): AppConfig {
  if (options.loadDotEnv !== false && options.env === undefined) {
    if (options.envFilePath) {
      dotenv.config({ path: options.envFilePath, quiet: true });
    } else {
      const taskEnv = path.join(TASK2_ROOT, ".env");
      const rootEnv = path.join(REPO_ROOT, ".env");
      if (fs.existsSync(taskEnv)) {
        dotenv.config({ path: taskEnv, override: false, quiet: true });
      }
      if (fs.existsSync(rootEnv)) {
        dotenv.config({ path: rootEnv, override: false, quiet: true });
      }
    }
  }

  const source = options.env ?? process.env;
  const directKey = source["ANTHROPIC_API_KEY"]?.trim();
  const sharedKbKey = source["KB_ANTHROPIC_API_KEY"]?.trim();
  const resolvedAnthropicKey =
    directKey && directKey.length > 0
      ? directKey
      : sharedKbKey && sharedKbKey.length > 0
        ? sharedKbKey
        : undefined;
  const anthropicKeySource =
    directKey && directKey.length > 0
      ? "ANTHROPIC_API_KEY"
      : sharedKbKey && sharedKbKey.length > 0
        ? "KB_ANTHROPIC_API_KEY"
        : "NONE";

  const raw = {
    nodeEnv: source["NODE_ENV"],
    host: source["INBOX_HOST"],
    port: source["INBOX_PORT"],
    logLevel: source["INBOX_LOG_LEVEL"],
    kbApiBaseUrl: source["KB_API_BASE_URL"],
    kbApiTimeoutMs: source["KB_API_TIMEOUT_MS"],
    kbApiMaxRetries: source["KB_API_MAX_RETRIES"],
    anthropicApiKey: resolvedAnthropicKey,
    anthropicKeySource,
    claudeModel: source["INBOX_CLAUDE_MODEL"],
    claudeTimeoutMs: source["INBOX_CLAUDE_TIMEOUT_MS"],
    claudeMaxRetries: source["INBOX_CLAUDE_MAX_RETRIES"],
    dbPath: source["INBOX_DB_PATH"],
    autoSendEnabled: source["INBOX_AUTO_SEND_ENABLED"],
    globalKillSwitch: source["INBOX_GLOBAL_KILL_SWITCH"],
    autoSendStreakThreshold: source["INBOX_AUTO_SEND_STREAK_THRESHOLD"],
    companyName: source["INBOX_COMPANY_NAME"],
  };

  const parsed = ConfigSchema.parse(raw);

  // Resolve relative dbPath against TASK2_ROOT so CWD never fragments databases
  const resolvedDbPath =
    parsed.dbPath === ":memory:" || path.isAbsolute(parsed.dbPath)
      ? parsed.dbPath
      : path.resolve(TASK2_ROOT, parsed.dbPath);

  return {
    ...parsed,
    dbPath: resolvedDbPath,
  };
}

const SECRET_KEY_PATTERN =
  /(api[-_]?key|secret|token|password|authorization|credential)/i;
const SECRET_VALUE_PATTERNS = [
  /sk-ant-[a-zA-Z0-9_-]{8,}/g,
  /sk-[a-zA-Z0-9_-]{16,}/g,
  /Bearer\s+[A-Za-z0-9._-]{8,}/gi,
];

export function redactString(input: string, extraSecrets: readonly string[] = []): string {
  let output = input;
  for (const pattern of SECRET_VALUE_PATTERNS) {
    output = output.replace(pattern, "[REDACTED]");
  }
  for (const secret of extraSecrets) {
    if (secret.length >= 6) {
      output = output.split(secret).join("[REDACTED]");
    }
  }
  return output;
}

export function redactValue(
  value: unknown,
  extraSecrets: readonly string[] = [],
  seen: WeakSet<object> = new WeakSet(),
): unknown {
  if (typeof value === "string") {
    return redactString(value, extraSecrets);
  }
  if (value === null || typeof value !== "object") {
    return value;
  }
  if (value instanceof Error) {
    return {
      name: value.name,
      message: redactString(value.message, extraSecrets),
    };
  }
  if (seen.has(value)) {
    return "[Circular]";
  }
  seen.add(value);

  if (Array.isArray(value)) {
    return value.map((item) => redactValue(item, extraSecrets, seen));
  }

  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(value)) {
    if (SECRET_KEY_PATTERN.test(k)) {
      out[k] = v === undefined || v === null || v === "" ? v : "[REDACTED]";
    } else {
      out[k] = redactValue(v, extraSecrets, seen);
    }
  }
  return out;
}

export type LogLevel = "debug" | "info" | "warn" | "error";

const LOG_PRIORITY: Record<LogLevel, number> = {
  debug: 10,
  info: 20,
  warn: 30,
  error: 40,
};

export interface StructuredLogger {
  debug(message: string, meta?: Record<string, unknown>): void;
  info(message: string, meta?: Record<string, unknown>): void;
  warn(message: string, meta?: Record<string, unknown>): void;
  error(message: string, meta?: Record<string, unknown>): void;
}

export function createLogger(
  level: LogLevel = "info",
  options: {
    extraSecrets?: readonly string[];
    sink?: (line: string) => void;
  } = {},
): StructuredLogger {
  const minPriority = LOG_PRIORITY[level];
  const secrets = options.extraSecrets ?? [];
  const sink =
    options.sink ??
    ((line: string) => {
      process.stdout.write(`${line}\n`);
    });

  const emit = (msgLevel: LogLevel, message: string, meta?: Record<string, unknown>) => {
    if (LOG_PRIORITY[msgLevel] < minPriority) {
      return;
    }
    const entry: Record<string, unknown> = {
      timestamp: new Date().toISOString(),
      level: msgLevel,
      message: redactString(message, secrets),
    };
    if (meta !== undefined) {
      entry["meta"] = redactValue(meta, secrets);
    }
    sink(JSON.stringify(entry));
  };

  return {
    debug: (message, meta) => emit("debug", message, meta),
    info: (message, meta) => emit("info", message, meta),
    warn: (message, meta) => emit("warn", message, meta),
    error: (message, meta) => emit("error", message, meta),
  };
}
