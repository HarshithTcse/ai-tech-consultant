import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { FastifyInstance, FastifyReply } from "fastify";
import { ZodError } from "zod";
import type { AutomationService } from "../automation/index.js";
import {
  type EmailClassifier,
  loadEmailFixtures,
} from "../classification/index.js";
import { type AppConfig, redactString } from "../config/index.js";
import type { DraftingService } from "../drafting/index.js";
import type { EmailProviderAdapter } from "../inbox/adapter.js";
import type { KnowledgeBrainClient } from "../knowledge_client/index.js";
import type { LearningService } from "../learning/index.js";
import type {
  AuditLogRepository,
  ClassificationRepository,
  DraftRepository,
  EmailRepository,
  KnowledgeLookupRepository,
  LearningRepository,
  OutboundSendRepository,
} from "../storage/repositories.js";
import {
  ApproveDraftBodySchema,
  AutoSendRequestBodySchema,
  CustomReplyBodySchema,
  DraftActionBodySchema,
  EditDraftBodySchema,
  EnableSubtypeBodySchema,
  GlobalAutoSendBodySchema,
  IngestEmailsBodySchema,
  KillSwitchBodySchema,
  ListEmailsQuerySchema,
  RecordQualitySignalBodySchema,
  RevokeSubtypeBodySchema,
  SubtypeParamsSchema,
} from "./schemas.js";
import { registerPortalRoutes } from "./portalRoutes.js";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const UI_DIR = path.resolve(__dirname, "..", "ui");

export interface ApiContext {
  config: AppConfig;
  inboxAdapter: EmailProviderAdapter;
  kbClient: KnowledgeBrainClient;
  classifier: EmailClassifier;
  drafter: DraftingService;
  learningService: LearningService;
  automationService: AutomationService;
  emailRepo: EmailRepository;
  classificationRepo: ClassificationRepository;
  lookupRepo: KnowledgeLookupRepository;
  draftRepo: DraftRepository;
  learningRepo: LearningRepository;
  outboundRepo: OutboundSendRepository;
  auditRepo: AuditLogRepository;
}

function sendSafeError(
  reply: FastifyReply,
  statusCode: number,
  message: string,
  extraSecrets: readonly string[],
): FastifyReply {
  return reply.code(statusCode).send({
    error: redactString(message, extraSecrets),
  });
}

function handleRouteError(
  err: unknown,
  reply: FastifyReply,
  extraSecrets: readonly string[],
): FastifyReply {
  if (err instanceof ZodError) {
    return reply.code(400).send({
      error: "Validation failed",
      issues: err.issues.map((i) => ({
        path: i.path.join("."),
        message: i.message,
      })),
    });
  }
  const msg = err instanceof Error ? err.message : String(err);
  if (/not found/i.test(msg)) {
    return sendSafeError(reply, 404, msg, extraSecrets);
  }
  if (/not pending review|matches original draft/i.test(msg)) {
    return sendSafeError(reply, 409, msg, extraSecrets);
  }
  if (/confirmation|not eligible|must not be empty|human reviewers/i.test(msg)) {
    return sendSafeError(reply, 400, msg, extraSecrets);
  }
  return sendSafeError(reply, 500, msg, extraSecrets);
}

export function registerRoutes(app: FastifyInstance, ctx: ApiContext): void {
  const secrets = ctx.config.anthropicApiKey ? [ctx.config.anthropicApiKey] : [];

  // Central AI Tech Consultant Command Center & sub-portals
  registerPortalRoutes(app, ctx, UI_DIR, secrets);

  app.get("/ui/styles.css", async (_req, reply) => {
    const css = fs.readFileSync(path.join(UI_DIR, "styles.css"), "utf8");
    return reply.type("text/css; charset=utf-8").send(css);
  });

  app.get("/ui/app.js", async (_req, reply) => {
    const js = fs.readFileSync(path.join(UI_DIR, "app.js"), "utf8");
    return reply.type("application/javascript; charset=utf-8").send(js);
  });

  // Health & safe configuration summary (never expose secrets)
  app.get("/health", async () => {
    const globals = ctx.automationService.getGlobalSettings();
    const kbHealth = await ctx.kbClient.checkHealth();
    return {
      status: "ok",
      service: "task2_inbox_agent",
      provider: ctx.inboxAdapter.providerName,
      mockProviderOnly: true,
      claudeModel: ctx.config.claudeModel,
      anthropicConfigured: Boolean(ctx.config.anthropicApiKey),
      anthropicKeySource: ctx.config.anthropicKeySource,
      kbApiBaseUrl: ctx.config.kbApiBaseUrl,
      kbHealth: {
        reachable: kbHealth.reachable,
        healthy: kbHealth.healthy,
        httpStatus: kbHealth.httpStatus,
        articleCount: kbHealth.details?.article_count ?? 0,
        chunkCount: kbHealth.details?.chunk_count ?? 0,
        lastSyncAt: kbHealth.details?.last_sync_at ?? null,
      },
      automation: {
        autoSendEnabled: globals.autoSendEnabled,
        globalKillSwitch: globals.globalKillSwitch,
        streakThreshold: ctx.config.autoSendStreakThreshold,
      },
    };
  });

  // Inbox endpoints
  app.get("/api/emails", async (request, reply) => {
    try {
      const query = ListEmailsQuerySchema.parse(request.query);
      const filter: Parameters<EmailRepository["list"]>[0] = {};
      if (query.status !== undefined) {
        filter.status = query.status;
      }
      if (query.category !== undefined) {
        filter.category = query.category;
      }
      if (query.search !== undefined) {
        filter.search = query.search;
      }
      const emails = ctx.emailRepo.list(filter);
      const items = emails.map((email) => {
        const classification = ctx.classificationRepo.getByEmailId(email.emailId);
        const latestDraft = ctx.draftRepo.getLatestForEmail(email.emailId);
        return {
          ...email,
          classification,
          latestDraftSummary: latestDraft
            ? {
                draftId: latestDraft.draftId,
                status: latestDraft.status,
                requiresHumanReview: latestDraft.requiresHumanReview,
                safetyPassed: latestDraft.safetyPassed,
                createdAt: latestDraft.createdAt,
              }
            : null,
        };
      });
      return { total: items.length, items };
    } catch (err) {
      return handleRouteError(err, reply, secrets);
    }
  });

  app.post("/api/emails/seed-fixtures", async (_request, reply) => {
    try {
      const fixtures = loadEmailFixtures();
      const existingIds = new Set(ctx.emailRepo.list().map((e) => e.emailId));
      const toIngest = fixtures
        .map((f) => f.email)
        .filter((e) => !existingIds.has(e.emailId));

      const ingested =
        toIngest.length > 0 ? await ctx.inboxAdapter.ingestEmails(toIngest) : [];
      return {
        seededCount: ingested.length,
        totalFixturesAvailable: fixtures.length,
      };
    } catch (err) {
      return handleRouteError(err, reply, secrets);
    }
  });

  app.post("/api/emails/ingest", async (request, reply) => {
    try {
      const body = IngestEmailsBodySchema.parse(request.body);
      const saved = await ctx.inboxAdapter.ingestEmails(body.emails);
      return reply.code(201).send({ ingestedCount: saved.length, emails: saved });
    } catch (err) {
      return handleRouteError(err, reply, secrets);
    }
  });

  app.get("/api/emails/:emailId", async (request, reply) => {
    const { emailId } = request.params as { emailId: string };
    const email = ctx.emailRepo.getById(emailId);
    if (!email) {
      return sendSafeError(reply, 404, `Email "${emailId}" not found.`, secrets);
    }
    const threadMessages = await ctx.inboxAdapter.getThreadMessages(email.threadId);
    const classification = ctx.classificationRepo.getByEmailId(emailId);
    const kbLookups = ctx.lookupRepo.listByEmailId(emailId);
    const drafts = ctx.draftRepo.listForEmail(emailId);
    const outboundSends = ctx.outboundRepo.listByEmailId(emailId);
    const subtypeEligibility = classification
      ? ctx.automationService.evaluateEligibility(
          classification.category,
          classification.subtype,
        )
      : null;

    return {
      email,
      threadMessages,
      classification,
      kbLookups,
      drafts,
      outboundSends,
      subtypeEligibility,
    };
  });

  // Classification & Drafting endpoints
  app.post("/api/emails/:emailId/classify", async (request, reply) => {
    try {
      const { emailId } = request.params as { emailId: string };
      const email = ctx.emailRepo.getById(emailId);
      if (!email) {
        return sendSafeError(reply, 404, `Email "${emailId}" not found.`, secrets);
      }
      const outcome = await ctx.classifier.classify(email);
      return outcome;
    } catch (err) {
      return handleRouteError(err, reply, secrets);
    }
  });

  app.post("/api/emails/:emailId/draft", async (request, reply) => {
    try {
      const { emailId } = request.params as { emailId: string };
      const body = DraftActionBodySchema.parse(request.body ?? {});
      const email = ctx.emailRepo.getById(emailId);
      if (!email) {
        return sendSafeError(reply, 404, `Email "${emailId}" not found.`, secrets);
      }

      let classification = ctx.classificationRepo.getByEmailId(emailId);
      if (!classification) {
        const classOutcome = await ctx.classifier.classify(email);
        classification = classOutcome.classification;
      }

      const draftOutcome = await ctx.drafter.draftReply(email, classification, {
        actor: body.actor,
      });

      let autoSendResult = null;
      if (body.allowAutoSendIfEligible) {
        autoSendResult = await ctx.automationService.attemptAutoSend({
          email,
          classification,
          draft: draftOutcome.draft,
          kbLookups: draftOutcome.kbLookups,
        });
      }

      return {
        ...draftOutcome,
        classification,
        autoSendResult,
      };
    } catch (err) {
      return handleRouteError(err, reply, secrets);
    }
  });

  app.post("/api/emails/:emailId/regenerate", async (request, reply) => {
    try {
      const { emailId } = request.params as { emailId: string };
      const body = DraftActionBodySchema.parse(request.body ?? {});
      const email = ctx.emailRepo.getById(emailId);
      if (!email) {
        return sendSafeError(reply, 404, `Email "${emailId}" not found.`, secrets);
      }
      let classification = ctx.classificationRepo.getByEmailId(emailId);
      if (!classification) {
        const classOutcome = await ctx.classifier.classify(email);
        classification = classOutcome.classification;
      }
      const draftOutcome = await ctx.drafter.regenerateDraft(
        email,
        classification,
        body.actor,
      );
      return { ...draftOutcome, classification };
    } catch (err) {
      return handleRouteError(err, reply, secrets);
    }
  });

  // Human-in-the-loop actions
  app.post("/api/emails/:emailId/approve", async (request, reply) => {
    try {
      const { emailId } = request.params as { emailId: string };
      const body = ApproveDraftBodySchema.parse(request.body);
      const result = await ctx.learningService.approveUnchanged({
        emailId,
        draftId: body.draftId,
        actor: body.actor,
        ...(body.idempotencyKey ? { idempotencyKey: body.idempotencyKey } : {}),
      });
      const eligibility = ctx.automationService.evaluateEligibility(
        result.event.category,
        result.event.subtype,
      );
      return { ...result, eligibility };
    } catch (err) {
      return handleRouteError(err, reply, secrets);
    }
  });

  app.post("/api/emails/:emailId/edit", async (request, reply) => {
    try {
      const { emailId } = request.params as { emailId: string };
      const body = EditDraftBodySchema.parse(request.body);
      const result = await ctx.learningService.editAndSend({
        emailId,
        draftId: body.draftId,
        editedBody: body.editedBody,
        actor: body.actor,
        ...(body.editedSubject ? { editedSubject: body.editedSubject } : {}),
        ...(body.idempotencyKey ? { idempotencyKey: body.idempotencyKey } : {}),
      });
      const eligibility = ctx.automationService.evaluateEligibility(
        result.event.category,
        result.event.subtype,
      );
      return { ...result, eligibility };
    } catch (err) {
      return handleRouteError(err, reply, secrets);
    }
  });

  app.post("/api/emails/:emailId/custom-reply", async (request, reply) => {
    try {
      const { emailId } = request.params as { emailId: string };
      const body = CustomReplyBodySchema.parse(request.body);
      const result = await ctx.learningService.writeOwnReply({
        emailId,
        replyBody: body.replyBody,
        actor: body.actor,
        ...(body.subject ? { subject: body.subject } : {}),
        ...(body.idempotencyKey ? { idempotencyKey: body.idempotencyKey } : {}),
      });
      const eligibility = ctx.automationService.evaluateEligibility(
        result.event.category,
        result.event.subtype,
      );
      return { ...result, eligibility };
    } catch (err) {
      return handleRouteError(err, reply, secrets);
    }
  });

  app.post("/api/emails/:emailId/auto-send", async (request, reply) => {
    try {
      const { emailId } = request.params as { emailId: string };
      const body = AutoSendRequestBodySchema.parse(request.body ?? {});
      const email = ctx.emailRepo.getById(emailId);
      if (!email) {
        return sendSafeError(reply, 404, `Email "${emailId}" not found.`, secrets);
      }
      const classification = ctx.classificationRepo.getByEmailId(emailId);
      if (!classification) {
        return sendSafeError(
          reply,
          400,
          `Email "${emailId}" has not been classified yet.`,
          secrets,
        );
      }
      const draft = body.draftId
        ? ctx.draftRepo.getById(body.draftId)
        : ctx.draftRepo.getLatestForEmail(emailId);
      if (!draft || draft.emailId !== emailId) {
        return sendSafeError(
          reply,
          404,
          `No draft found for email "${emailId}".`,
          secrets,
        );
      }
      const kbLookups = ctx.lookupRepo.listByEmailId(emailId);
      const result = await ctx.automationService.attemptAutoSend({
        email,
        classification,
        draft,
        kbLookups,
        ...(body.idempotencyKey ? { idempotencyKey: body.idempotencyKey } : {}),
      });
      return result;
    } catch (err) {
      return handleRouteError(err, reply, secrets);
    }
  });

  // Learning Dashboard endpoints
  app.get("/api/learning/metrics", async () => {
    const metrics = ctx.learningService.getMetrics();
    const emails = ctx.emailRepo.list();
    const recentEvents = ctx.learningRepo.listAllEvents().slice(0, 25).map((ev) => ({
      eventId: ev.eventId,
      emailId: ev.emailId,
      category: ev.category,
      subtype: ev.subtype,
      actionType: ev.actionType,
      unchanged: ev.unchanged,
      sanitizedFinalBody: ev.sanitizedFinalBody,
      diffSummary: ev.diffSummary,
      extractedPreferences: ev.extractedPreferences,
      createdAt: ev.createdAt,
    }));

    const totalDraftsGenerated = emails.reduce(
      (sum, e) => sum + ctx.draftRepo.listForEmail(e.emailId).length,
      0,
    );

    return {
      totalEmailsInInbox: emails.length,
      totalEmailsProcessed: emails.filter((e) => e.processingStatus !== "RECEIVED")
        .length,
      totalDraftsGenerated,
      ...metrics,
      recentEvents,
    };
  });

  // Automation & Audit endpoints
  app.get("/api/automation/status", async () => {
    const globalSettings = ctx.automationService.getGlobalSettings();
    const subtypes = ctx.automationService.listAllSubtypeEvaluations();
    const auditLogs = ctx.auditRepo.listRecent(50);
    return {
      globalSettings,
      subtypes,
      auditLogs,
    };
  });

  app.post("/api/automation/kill-switch", async (request, reply) => {
    try {
      const body = KillSwitchBodySchema.parse(request.body);
      const updated = ctx.automationService.setGlobalKillSwitch(
        body.enabled,
        body.actor,
        body.reason,
      );
      return { globalSettings: updated };
    } catch (err) {
      return handleRouteError(err, reply, secrets);
    }
  });

  app.post("/api/automation/global", async (request, reply) => {
    try {
      const body = GlobalAutoSendBodySchema.parse(request.body);
      const updated = ctx.automationService.setGlobalAutoSend(
        body.enabled,
        body.actor,
        body.reason,
        body.confirmed,
      );
      return { globalSettings: updated };
    } catch (err) {
      return handleRouteError(err, reply, secrets);
    }
  });

  app.post(
    "/api/automation/subtypes/:category/:subtype/enable",
    async (request, reply) => {
      try {
        const params = SubtypeParamsSchema.parse(request.params);
        const body = EnableSubtypeBodySchema.parse(request.body);
        const evaluation = ctx.automationService.enableSubtypeAutoSend({
          category: params.category,
          subtype: params.subtype,
          actor: body.actor,
          reason: body.reason,
          confirmed: body.confirmed,
        });
        return evaluation;
      } catch (err) {
        return handleRouteError(err, reply, secrets);
      }
    },
  );

  app.post(
    "/api/automation/subtypes/:category/:subtype/revoke",
    async (request, reply) => {
      try {
        const params = SubtypeParamsSchema.parse(request.params);
        const body = RevokeSubtypeBodySchema.parse(request.body);
        const state = ctx.automationService.revokeSubtypeAutoSend({
          category: params.category,
          subtype: params.subtype,
          actor: body.actor,
          reason: body.reason,
        });
        return { state };
      } catch (err) {
        return handleRouteError(err, reply, secrets);
      }
    },
  );

  app.post(
    "/api/automation/subtypes/:category/:subtype/quality-signal",
    async (request, reply) => {
      try {
        const params = SubtypeParamsSchema.parse(request.params);
        const body = RecordQualitySignalBodySchema.parse(request.body);
        const evaluation = ctx.automationService.recordQualitySignal({
          category: params.category,
          subtype: params.subtype,
          signalType: body.signalType,
          details: body.details,
          actor: body.actor,
          emailId: body.emailId ?? null,
          draftId: body.draftId ?? null,
        });
        return evaluation;
      } catch (err) {
        return handleRouteError(err, reply, secrets);
      }
    },
  );
}
