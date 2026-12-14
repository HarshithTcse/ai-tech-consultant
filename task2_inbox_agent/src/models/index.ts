import { z } from "zod";

export const EMAIL_CATEGORIES = [
  "HOW_TO_SUPPORT",
  "NEW_PROJECT_REQUEST",
  "REFUND_REQUEST",
  "COMPLAINT",
  "QUOTE_REQUEST",
  "FOLLOW_UP",
  "BILLING_QUESTION",
  "FEATURE_REQUEST",
  "ACCOUNT_ISSUE",
  "OTHER",
] as const;

export const EmailCategorySchema = z.enum(EMAIL_CATEGORIES);
export type EmailCategory = z.infer<typeof EmailCategorySchema>;

export const EMAIL_URGENCIES = ["LOW", "MEDIUM", "HIGH", "CRITICAL"] as const;
export const EmailUrgencySchema = z.enum(EMAIL_URGENCIES);
export type EmailUrgency = z.infer<typeof EmailUrgencySchema>;

export const EMAIL_SENTIMENTS = [
  "POSITIVE",
  "NEUTRAL",
  "FRUSTRATED",
  "ANGRY",
  "URGENT",
] as const;
export const EmailSentimentSchema = z.enum(EMAIL_SENTIMENTS);
export type EmailSentiment = z.infer<typeof EmailSentimentSchema>;

export const EMAIL_PROCESSING_STATUSES = [
  "RECEIVED",
  "CLASSIFIED",
  "DRAFTED",
  "AWAITING_REVIEW",
  "APPROVED_SENT",
  "EDITED_SENT",
  "CUSTOM_SENT",
  "AUTO_SENT",
  "ESCALATED",
  "FAILED",
] as const;
export const EmailProcessingStatusSchema = z.enum(EMAIL_PROCESSING_STATUSES);
export type EmailProcessingStatus = z.infer<typeof EmailProcessingStatusSchema>;

export const AttachmentMetadataSchema = z.object({
  filename: z.string().min(1),
  mimeType: z.string().min(1),
  sizeBytes: z.number().int().nonnegative(),
});
export type AttachmentMetadata = z.infer<typeof AttachmentMetadataSchema>;

export const ThreadMessageSchema = z.object({
  messageId: z.string().min(1),
  senderName: z.string().min(1),
  senderEmail: z.string().email(),
  direction: z.enum(["INBOUND", "OUTBOUND"]),
  body: z.string(),
  sentAt: z.string().datetime(),
});
export type ThreadMessage = z.infer<typeof ThreadMessageSchema>;

export const CustomerEmailSchema = z.object({
  emailId: z.string().min(1),
  senderName: z.string().min(1),
  senderEmail: z.string().email(),
  recipient: z.string().email(),
  subject: z.string().min(1),
  body: z.string().min(1),
  receivedAt: z.string().datetime(),
  threadId: z.string().min(1),
  previousMessages: z.array(ThreadMessageSchema).default([]),
  attachments: z.array(AttachmentMetadataSchema).default([]),
  processingStatus: EmailProcessingStatusSchema.default("RECEIVED"),
});
export type CustomerEmail = z.infer<typeof CustomerEmailSchema>;

export const SubtypeKeySchema = z
  .string()
  .trim()
  .min(1)
  .max(64)
  .regex(/^[A-Z0-9_]+$/, "Subtype must be UPPER_SNAKE_CASE");

export const ClassificationResultSchema = z.object({
  emailId: z.string().min(1),
  category: EmailCategorySchema,
  subtype: SubtypeKeySchema,
  shortSummary: z.string().min(1),
  customerIntent: z.string().min(1),
  urgency: EmailUrgencySchema,
  sentiment: EmailSentimentSchema,
  importantExtractedDetails: z.record(z.string(), z.string()),
  requiresPreviousContext: z.boolean(),
  requiresHumanReview: z.boolean(),
  confidence: z.number().min(0).max(1),
  knowledgeQuestions: z.array(z.string()).default([]),
  promptInjectionDetected: z.boolean().default(false),
  modelName: z.string().min(1),
  classifiedAt: z.string().datetime(),
});
export type ClassificationResult = z.infer<typeof ClassificationResultSchema>;

export const KnowledgeCitationSchema = z.object({
  articleId: z.string().nullable(),
  title: z.string().nullable(),
  sectionHeading: z.string().nullable(),
  sourceUrl: z.string().min(1),
  chunkKind: z.string().min(1),
  distance: z.number(),
  imageSrc: z.string().nullable().optional(),
  imageAlt: z.string().nullable().optional(),
});
export type KnowledgeCitation = z.infer<typeof KnowledgeCitationSchema>;

export const KnowledgeLookupStatusSchema = z.enum([
  "ANSWERED",
  "ABSTAINED",
  "UNAVAILABLE",
  "INVALID_RESPONSE",
  "SKIPPED",
]);
export type KnowledgeLookupStatus = z.infer<typeof KnowledgeLookupStatusSchema>;

export const KnowledgeLookupResultSchema = z.object({
  lookupId: z.string().min(1),
  emailId: z.string().min(1),
  question: z.string().min(1),
  status: KnowledgeLookupStatusSchema,
  answer: z.string().nullable(),
  abstained: z.boolean(),
  abstentionReason: z.string().nullable(),
  answerConfidence: z.enum(["high", "medium", "low", "none"]).nullable(),
  bestDistance: z.number().nullable(),
  retrievedChunks: z.number().int().nonnegative(),
  citations: z.array(KnowledgeCitationSchema),
  errorMessage: z.string().nullable().optional(),
  createdAt: z.string().datetime(),
});
export type KnowledgeLookupResult = z.infer<typeof KnowledgeLookupResultSchema>;

export const DRAFT_STATUSES = [
  "PENDING_REVIEW",
  "APPROVED_SENT",
  "EDITED_SENT",
  "SUPERSEDED_BY_CUSTOM",
  "AUTO_SENT",
  "REJECTED",
] as const;
export const DraftStatusSchema = z.enum(DRAFT_STATUSES);
export type DraftStatus = z.infer<typeof DraftStatusSchema>;

export const ReplyTypeSchema = z.enum(["KNOWLEDGE_BASED", "BUSINESS_DECISION", "HYBRID"]);
export type ReplyType = z.infer<typeof ReplyTypeSchema>;

export const DraftRecordSchema = z.object({
  draftId: z.string().min(1),
  emailId: z.string().min(1),
  category: EmailCategorySchema,
  subtype: SubtypeKeySchema,
  replyType: ReplyTypeSchema,
  suggestedSubject: z.string().min(1),
  replyBody: z.string().min(1),
  citations: z.array(KnowledgeCitationSchema),
  reasoningSummary: z.string().min(1),
  requiresHumanReview: z.boolean(),
  humanReviewReasons: z.array(z.string()),
  safetyPassed: z.boolean(),
  modelName: z.string().min(1),
  createdAt: z.string().datetime(),
  status: DraftStatusSchema,
});
export type DraftRecord = z.infer<typeof DraftRecordSchema>;

export const LearningActionTypeSchema = z.enum([
  "APPROVE_UNCHANGED",
  "EDIT_AND_SEND",
  "WRITE_OWN_REPLY",
]);
export type LearningActionType = z.infer<typeof LearningActionTypeSchema>;

export const LearningEventSchema = z.object({
  eventId: z.string().min(1),
  emailId: z.string().min(1),
  draftId: z.string().nullable(),
  category: EmailCategorySchema,
  subtype: SubtypeKeySchema,
  actionType: LearningActionTypeSchema,
  unchanged: z.boolean(),
  originalDraftBody: z.string().nullable(),
  finalSentBody: z.string().min(1),
  sanitizedOriginalBody: z.string().nullable(),
  sanitizedFinalBody: z.string().min(1),
  diffSummary: z.string().nullable(),
  extractedCorrections: z.array(z.string()),
  extractedPreferences: z.array(z.string()),
  safetyPassed: z.boolean(),
  kbAbstained: z.boolean(),
  actor: z.string().min(1),
  createdAt: z.string().datetime(),
});
export type LearningEvent = z.infer<typeof LearningEventSchema>;

export const LearningPreferenceSchema = z.object({
  preferenceId: z.string().min(1),
  category: EmailCategorySchema,
  subtype: SubtypeKeySchema,
  preferenceText: z.string().min(1),
  sourceEventId: z.string().min(1),
  createdAt: z.string().datetime(),
});
export type LearningPreference = z.infer<typeof LearningPreferenceSchema>;

export const SubtypeAutomationStateSchema = z.object({
  category: EmailCategorySchema,
  subtype: SubtypeKeySchema,
  consecutiveUnchangedCount: z.number().int().nonnegative(),
  eligibleForAutoSend: z.boolean(),
  autoSendEnabled: z.boolean(),
  revokedByHuman: z.boolean(),
  lastStatusReason: z.string().min(1),
  lastUpdatedAt: z.string().datetime(),
});
export type SubtypeAutomationState = z.infer<typeof SubtypeAutomationStateSchema>;

export const OutboundSendRecordSchema = z.object({
  sendId: z.string().min(1),
  idempotencyKey: z.string().min(1),
  emailId: z.string().min(1),
  draftId: z.string().nullable(),
  recipient: z.string().email(),
  subject: z.string().min(1),
  body: z.string().min(1),
  sendMode: z.enum(["HUMAN_APPROVED", "HUMAN_EDITED", "HUMAN_CUSTOM", "AUTO_SENT"]),
  simulatedOnly: z.literal(true),
  sentAt: z.string().datetime(),
});
export type OutboundSendRecord = z.infer<typeof OutboundSendRecordSchema>;

export const AuditLogEntrySchema = z.object({
  auditId: z.string().min(1),
  action: z.string().min(1),
  actor: z.string().min(1),
  emailId: z.string().nullable(),
  subtypeKey: z.string().nullable(),
  details: z.record(z.string(), z.unknown()),
  createdAt: z.string().datetime(),
});
export type AuditLogEntry = z.infer<typeof AuditLogEntrySchema>;

export function makeSubtypeKey(category: EmailCategory, subtype: string): string {
  return `${category}/${subtype}`;
}
