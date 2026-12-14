import Fastify, { type FastifyInstance } from "fastify";
import { AutomationService } from "../automation/index.js";
import {
  AnthropicTextClient,
  EmailClassifier,
  type LlmTextClient,
} from "../classification/index.js";
import {
  type AppConfig,
  createLogger,
  loadConfig,
  type StructuredLogger,
} from "../config/index.js";
import { DraftingService } from "../drafting/index.js";
import { MockInboxAdapter } from "../inbox/mockAdapter.js";
import { KnowledgeBrainClient } from "../knowledge_client/index.js";
import { LearningService } from "../learning/index.js";
import { type DatabaseHandle, openDatabase } from "../storage/database.js";
import {
  AuditLogRepository,
  AutomationRepository,
  ClassificationRepository,
  DraftRepository,
  EmailRepository,
  KnowledgeLookupRepository,
  LearningRepository,
  OutboundSendRepository,
  QualitySignalRepository,
} from "../storage/repositories.js";
import { type ApiContext, registerRoutes } from "./routes.js";

export interface BuildServerOptions {
  config?: AppConfig;
  llmClient?: LlmTextClient;
  kbClient?: KnowledgeBrainClient;
  logger?: StructuredLogger;
  fastifyLogger?: boolean;
}

export interface InboxAgentServer {
  app: FastifyInstance;
  context: ApiContext;
  dbHandle: DatabaseHandle;
  close(): Promise<void>;
}

export function buildInboxAgentServer(
  options: BuildServerOptions = {},
): InboxAgentServer {
  const config = options.config ?? loadConfig();
  const extraSecrets = config.anthropicApiKey ? [config.anthropicApiKey] : [];
  const logger =
    options.logger ??
    createLogger(config.logLevel, { extraSecrets });

  const dbHandle = openDatabase(config.dbPath, {
    autoSendEnabled: config.autoSendEnabled,
    globalKillSwitch: config.globalKillSwitch,
  });

  const emailRepo = new EmailRepository(dbHandle.db);
  const classificationRepo = new ClassificationRepository(dbHandle.db);
  const lookupRepo = new KnowledgeLookupRepository(dbHandle.db);
  const draftRepo = new DraftRepository(dbHandle.db);
  const learningRepo = new LearningRepository(dbHandle.db);
  const automationRepo = new AutomationRepository(dbHandle.db);
  const qualityRepo = new QualitySignalRepository(dbHandle.db);
  const outboundRepo = new OutboundSendRepository(dbHandle.db);
  const auditRepo = new AuditLogRepository(dbHandle.db);

  const inboxAdapter = new MockInboxAdapter(
    emailRepo,
    outboundRepo,
    auditRepo,
    logger,
  );

  const kbClient =
    options.kbClient ??
    new KnowledgeBrainClient({
      baseUrl: config.kbApiBaseUrl,
      timeoutMs: config.kbApiTimeoutMs,
      maxRetries: config.kbApiMaxRetries,
      logger,
      lookupRepo,
      auditRepo,
    });

  const llmClient =
    options.llmClient ??
    new AnthropicTextClient({
      apiKey: config.anthropicApiKey,
      modelName: config.claudeModel,
      timeoutMs: config.claudeTimeoutMs,
      maxRetries: config.claudeMaxRetries,
      logger,
    });

  const classifier = new EmailClassifier({
    llmClient,
    classificationRepo,
    emailRepo,
    auditRepo,
    logger,
  });

  const learningService = new LearningService({
    emailRepo,
    classificationRepo,
    draftRepo,
    lookupRepo,
    learningRepo,
    automationRepo,
    auditRepo,
    inboxAdapter,
    llmClient,
    logger,
  });

  const drafter = new DraftingService({
    llmClient,
    kbClient,
    companyName: config.companyName,
    draftRepo,
    emailRepo,
    auditRepo,
    learningContextProvider: learningService,
    logger,
  });

  const automationService = new AutomationService({
    automationRepo,
    learningRepo,
    qualityRepo,
    auditRepo,
    draftRepo,
    emailRepo,
    inboxAdapter,
    requiredStreak: config.autoSendStreakThreshold,
    logger,
  });

  const app = Fastify({
    logger: options.fastifyLogger ?? false,
  });

  const context: ApiContext = {
    config,
    inboxAdapter,
    kbClient,
    classifier,
    drafter,
    learningService,
    automationService,
    emailRepo,
    classificationRepo,
    lookupRepo,
    draftRepo,
    learningRepo,
    outboundRepo,
    auditRepo,
  };

  registerRoutes(app, context);

  return {
    app,
    context,
    dbHandle,
    async close() {
      await app.close();
      dbHandle.close();
    },
  };
}
