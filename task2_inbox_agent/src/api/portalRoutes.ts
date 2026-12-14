import { execFile } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { promisify } from "node:util";
import type { FastifyInstance } from "fastify";
import { z } from "zod";
import { REPO_ROOT, redactString } from "../config/index.js";
import type { ApiContext } from "./routes.js";

const execFileAsync = promisify(execFile);

const TASK3_DIR = path.join(REPO_ROOT, "task3_meeting_to_scope");
const TASK3_SRC_DIR = path.join(TASK3_DIR, "src");

const ALLOWED_MEETING_PDFS = [
  "Meeting 1 Discovery Questions and Client Responses.pdf",
  "Meeting 2 Follow-up Questions and Client Responses.pdf",
  "Meeting 3 Scope Validation and Final Approval.pdf",
] as const;

const PortalAskBodySchema = z.object({
  question: z.string().trim().min(1, "Question must not be empty").max(2000),
  top_k: z.number().int().min(1).max(20).optional().default(5),
  include_images: z.boolean().optional().default(true),
});

const DocIdSchema = z
  .string()
  .trim()
  .regex(/^[A-Za-z0-9_-]{3,64}$/, "Invalid Task 3 document ID");

const Task3RunBodySchema = z.discriminatedUnion("action", [
  z.object({ action: z.literal("list_docs") }),
  z.object({
    action: z.literal("ingest_pdf"),
    meetingFile: z.enum(ALLOWED_MEETING_PDFS),
  }),
  z.object({
    action: z.literal("generate_docs"),
    includeExtraOpen: z.boolean().optional().default(true),
  }),
  z.object({
    action: z.literal("review_doc"),
    docId: DocIdSchema,
    showMarkdown: z.boolean().optional().default(true),
  }),
  z.object({
    action: z.literal("approve_doc"),
    docId: DocIdSchema,
    reviewer: z.string().trim().min(1).max(80).default("Portal Reviewer"),
    role: z.string().trim().min(1).max(80).default("Senior Consultant"),
    decision: z.enum(["APPROVED", "CHANGES_REQUESTED", "REJECTED"]).default("APPROVED"),
    notes: z.string().trim().max(400).optional(),
  }),
  z.object({
    action: z.literal("export_doc"),
    docId: DocIdSchema,
    actor: z.string().trim().min(1).max(80).default("Portal Reviewer"),
    role: z.string().trim().min(1).max(80).default("Release Reviewer"),
  }),
  z.object({
    action: z.literal("run_eval"),
  }),
]);

function resolvePythonExecutable(): string {
  const winVenv = path.join(REPO_ROOT, ".venv", "Scripts", "python.exe");
  if (fs.existsSync(winVenv)) {
    return winVenv;
  }
  const unixVenv = path.join(REPO_ROOT, ".venv", "bin", "python");
  if (fs.existsSync(unixVenv)) {
    return unixVenv;
  }
  return process.platform === "win32" ? "python" : "python3";
}

export function classifyCliFailure(
  rawStdout: string,
  rawStderr: string,
  parsedData: unknown,
  timedOut: boolean,
): {
  httpStatus: number;
  errorCategory: string;
  userMessage: string;
} {
  if (timedOut) {
    return {
      httpStatus: 504,
      errorCategory: "CLI_TIMEOUT",
      userMessage:
        "Task 3 CLI operation timed out before completing. Non-AI operations remain available offline.",
    };
  }

  const parsedObj =
    parsedData && typeof parsedData === "object"
      ? (parsedData as { error_type?: string; detail?: string })
      : null;
  const errType = String(parsedObj?.error_type ?? "");
  const combined = `${errType}\n${parsedObj?.detail ?? ""}\n${rawStderr}\n${rawStdout}`;

  if (
    /credit balance is too low|credit_balance_exhausted|insufficient_quota/i.test(
      combined,
    )
  ) {
    return {
      httpStatus: 402,
      errorCategory: "AI_CREDITS_UNAVAILABLE",
      userMessage:
        "AI API credits are unavailable (Anthropic/OpenAI quota exhausted). Paid AI operations cannot run, while deterministic PDF ingestion, storage, listing, approval, and export continue working offline.",
    };
  }

  if (
    errType === "ConfigurationError" ||
    /api key is not configured|require_anthropic_api_key/i.test(combined)
  ) {
    return {
      httpStatus: 503,
      errorCategory: "MISSING_CREDENTIALS",
      userMessage:
        "Anthropic API key is not configured for paid AI extraction.",
    };
  }

  if (errType === "DocumentNotFoundError") {
    return {
      httpStatus: 404,
      errorCategory: "DOCUMENT_NOT_FOUND",
      userMessage: parsedObj?.detail ?? "Requested Task 3 document was not found.",
    };
  }

  if (
    [
      "ReleaseGateError",
      "DocumentValidationError",
      "WorkflowError",
      "TranscriptIngestionError",
      "UnreadableTranscriptError",
      "ValueError",
    ].includes(errType)
  ) {
    return {
      httpStatus: 400,
      errorCategory: errType,
      userMessage: parsedObj?.detail ?? "Task 3 workflow validation blocked this action.",
    };
  }

  if (
    errType === "KnowledgeClientError" ||
    /KnowledgeBrain|Task 1 returned HTTP 50[23]/i.test(combined)
  ) {
    return {
      httpStatus: 503,
      errorCategory: "KNOWLEDGE_BRAIN_UNAVAILABLE",
      userMessage:
        "Task 1 Knowledge Brain could not verify citations (service offline or API credits unavailable).",
    };
  }

  return {
    httpStatus: 500,
    errorCategory: errType || "CLI_EXECUTION_ERROR",
    userMessage:
      parsedObj?.detail ||
      rawStderr ||
      "Task 3 CLI exited with an unexpected error.",
  };
}

async function runTask3Cli(
  args: string[],
  kbUrl: string,
  extraSecrets: readonly string[],
): Promise<{
  ok: boolean;
  exitCode: number;
  httpStatus: number;
  errorCategory: string | null;
  userMessage: string | null;
  commandPreview: string;
  data: unknown;
  rawStdout: string;
  rawStderr: string;
}> {
  const pythonBin = resolvePythonExecutable();
  const fullArgs = ["-m", "meeting_to_scope", "--kb-url", kbUrl, ...args];
  const preview = `python -m meeting_to_scope --kb-url ${kbUrl} ${args.join(" ")}`;
  const existingPyPath = process.env["PYTHONPATH"]
    ? `${TASK3_SRC_DIR}${path.delimiter}${process.env["PYTHONPATH"]}`
    : TASK3_SRC_DIR;

  const cleanEnv: NodeJS.ProcessEnv = { ...process.env, PYTHONPATH: existingPyPath };
  delete cleanEnv["HTTP_PROXY"];
  delete cleanEnv["HTTPS_PROXY"];
  delete cleanEnv["ALL_PROXY"];
  delete cleanEnv["http_proxy"];
  delete cleanEnv["https_proxy"];
  delete cleanEnv["all_proxy"];

  try {
    const { stdout, stderr } = await execFileAsync(pythonBin, fullArgs, {
      cwd: REPO_ROOT,
      env: cleanEnv,
      timeout: 90_000,
      maxBuffer: 4 * 1024 * 1024,
      windowsHide: true,
    });
    const cleanOut = redactString(stdout ?? "", extraSecrets).trim();
    const cleanErr = redactString(stderr ?? "", extraSecrets).trim();
    let parsed: unknown = null;
    if (cleanOut) {
      try {
        parsed = JSON.parse(cleanOut);
      } catch {
        parsed = { text: cleanOut };
      }
    }
    return {
      ok: true,
      exitCode: 0,
      httpStatus: 200,
      errorCategory: null,
      userMessage: null,
      commandPreview: preview,
      data: parsed,
      rawStdout: cleanOut,
      rawStderr: cleanErr,
    };
  } catch (err) {
    const e = err as {
      code?: number | string;
      killed?: boolean;
      signal?: string;
      stdout?: string;
      stderr?: string;
      message?: string;
    };
    const cleanOut = redactString(String(e.stdout ?? ""), extraSecrets).trim();
    const cleanErr = redactString(
      String(e.stderr ?? e.message ?? "Task 3 CLI execution failed"),
      extraSecrets,
    ).trim();
    let parsed: unknown = null;
    const rawCandidate = cleanErr || cleanOut;
    if (rawCandidate) {
      try {
        parsed = JSON.parse(rawCandidate);
      } catch {
        parsed = null;
      }
    }
    const timedOut = Boolean(e.killed || e.signal === "SIGTERM");
    const classified = classifyCliFailure(cleanOut, cleanErr, parsed, timedOut);
    return {
      ok: false,
      exitCode: typeof e.code === "number" ? e.code : 1,
      httpStatus: classified.httpStatus,
      errorCategory: classified.errorCategory,
      userMessage: classified.userMessage,
      commandPreview: preview,
      data: parsed,
      rawStdout: cleanOut,
      rawStderr: cleanErr,
    };
  }
}

export function registerPortalRoutes(
  app: FastifyInstance,
  ctx: ApiContext,
  uiDir: string,
  extraSecrets: readonly string[],
): void {
  const sendHtml = (filename: string) => async (_req: unknown, reply: { type: (t: string) => { send: (c: string) => unknown } }) => {
    const html = fs.readFileSync(path.join(uiDir, filename), "utf8");
    return reply.type("text/html; charset=utf-8").send(html);
  };

  // Portal HTML Pages
  app.get("/", sendHtml("command_center.html"));
  app.get("/inbox", sendHtml("index.html"));
  app.get("/knowledge-brain", sendHtml("knowledge_brain.html"));
  app.get("/meeting-to-scope", sendHtml("meeting_to_scope.html"));

  app.get("/ui/portal.css", async (_req, reply) => {
    const css = fs.readFileSync(path.join(uiDir, "portal.css"), "utf8");
    return reply.type("text/css; charset=utf-8").send(css);
  });

  // Aggregated Honest System Status for Command Center
  app.get("/api/portal/status", async () => {
    const kbHealth = await ctx.kbClient.checkHealth();
    const globals = ctx.automationService.getGlobalSettings();
    const emailCount = ctx.emailRepo.list().length;

    const articleCount = kbHealth.details?.article_count ?? 0;
    const chunkCount = kbHealth.details?.chunk_count ?? 0;
    const kbServiceStatus = kbHealth.healthy
      ? "Running"
      : kbHealth.reachable
        ? "Degraded"
        : "Not running";
    const kbInventoryStatus = !kbHealth.reachable
      ? "Disconnected"
      : articleCount > 0
        ? "Knowledge base populated"
        : "Knowledge base empty";

    const availablePdfs = ALLOWED_MEETING_PDFS.filter((name) =>
      fs.existsSync(path.join(TASK3_DIR, name)),
    );
    const pythonBin = resolvePythonExecutable();
    const m2sEntry = path.join(TASK3_SRC_DIR, "meeting_to_scope", "__main__.py");
    const m2sAvailable = fs.existsSync(m2sEntry) && fs.existsSync(pythonBin);
    const m2sDbInitialized = fs.existsSync(
      path.join(TASK3_DIR, "data", "meeting_to_scope.db"),
    );
    const outputsDir = path.join(TASK3_DIR, "outputs");
    const exportedOutputsCount = fs.existsSync(outputsDir)
      ? fs.readdirSync(outputsDir).filter((f) => f.endsWith(".md")).length
      : 0;

    return {
      timestamp: new Date().toISOString(),
      knowledgeBrain: {
        baseUrl: ctx.config.kbApiBaseUrl,
        reachable: kbHealth.reachable,
        healthy: kbHealth.healthy,
        serviceStatus: kbServiceStatus,
        databaseStatus: kbHealth.details?.database ?? "unavailable",
        inventoryStatus: kbInventoryStatus,
        articleCount,
        chunkCount,
        lastSyncAt: kbHealth.details?.last_sync_at ?? null,
      },
      inboxAgent: {
        serviceStatus: "Running",
        aiMode: ctx.config.anthropicApiKey ? "Live AI Ready" : "API key missing",
        anthropicConfigured: Boolean(ctx.config.anthropicApiKey),
        anthropicKeySource: ctx.config.anthropicKeySource,
        claudeModel: ctx.config.claudeModel,
        kbConnectivity: kbHealth.healthy
          ? "Connected"
          : kbHealth.reachable
            ? "Degraded"
            : "Disconnected",
        inboxMode: "Mock mode (MockInboxAdapter — no real sends)",
        totalEmails: emailCount,
        globalKillSwitch: globals.globalKillSwitch,
        autoSendEnabled: globals.autoSendEnabled,
      },
      meetingToScope: {
        available: m2sAvailable,
        serviceStatus: m2sAvailable ? "CLI Ready" : "CLI Unavailable",
        anthropicConfigured: Boolean(ctx.config.anthropicApiKey),
        availablePdfs,
        dbInitialized: m2sDbInitialized,
        exportedOutputsCount,
        approvalGateStatus: "DRAFT -> Human Approval -> CLIENT_READY",
      },
    };
  });

  // HTTP-only proxy from Command Center Knowledge Brain page -> Task 1 POST /ask
  app.post("/api/portal/knowledge-brain/ask", async (request, reply) => {
    const parsed = PortalAskBodySchema.safeParse(request.body ?? {});
    if (!parsed.success) {
      return reply.code(400).send({
        error: parsed.error.issues[0]?.message ?? "Invalid question payload",
      });
    }

    const url = `${ctx.config.kbApiBaseUrl}/ask`;
    try {
      const res = await fetch(url, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
        },
        body: JSON.stringify(parsed.data),
        signal: AbortSignal.timeout(Math.max(ctx.config.kbApiTimeoutMs, 20_000)),
      });
      const text = await res.text();
      let payload: unknown = null;
      try {
        payload = JSON.parse(text);
      } catch {
        payload = { detail: redactString(text, extraSecrets) };
      }
      return reply.code(res.status).send({
        reachable: true,
        httpStatus: res.status,
        ok: res.ok,
        data: payload,
      });
    } catch (err) {
      const msg = redactString(
        err instanceof Error ? err.message : String(err),
        extraSecrets,
      );
      return reply.code(503).send({
        reachable: false,
        httpStatus: 503,
        ok: false,
        error: `Task 1 Knowledge Brain unavailable at ${ctx.config.kbApiBaseUrl}: ${msg}`,
      });
    }
  });

  // Safe allowlisted bridge invoking Task 3 Python CLI (python -m meeting_to_scope)
  app.post("/api/portal/meeting-to-scope/run", async (request, reply) => {
    const parsed = Task3RunBodySchema.safeParse(request.body ?? {});
    if (!parsed.success) {
      return reply.code(400).send({
        error: parsed.error.issues[0]?.message ?? "Invalid Task 3 CLI action request",
      });
    }

    const body = parsed.data;
    let args: string[] = [];
    if (body.action === "list_docs") {
      args = ["list-docs"];
    } else if (body.action === "ingest_pdf") {
      args = ["ingest", path.join(TASK3_DIR, body.meetingFile)];
    } else if (body.action === "generate_docs") {
      args = ["generate-docs"];
      if (body.includeExtraOpen) {
        args.push("--include-extra-open");
      }
    } else if (body.action === "review_doc") {
      args = ["review", body.docId];
      if (body.showMarkdown) {
        args.push("--show-markdown");
      }
    } else if (body.action === "approve_doc") {
      args = [
        "approve",
        body.docId,
        "--reviewer",
        body.reviewer,
        "--role",
        body.role,
        "--decision",
        body.decision,
      ];
      if (body.notes) {
        args.push("--notes", body.notes);
      }
    } else if (body.action === "export_doc") {
      args = [
        "export",
        body.docId,
        "--actor",
        body.actor,
        "--role",
        body.role,
      ];
    } else if (body.action === "run_eval") {
      args = ["run-eval"];
    }

    const result = await runTask3Cli(args, ctx.config.kbApiBaseUrl, extraSecrets);
    return reply.code(result.httpStatus).send(result);
  });
}
