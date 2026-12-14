import { z } from "zod";
import { QUALITY_SIGNAL_TYPES } from "../automation/index.js";
import {
  CustomerEmailSchema,
  EmailCategorySchema,
  EmailProcessingStatusSchema,
  SubtypeKeySchema,
} from "../models/index.js";

export const ListEmailsQuerySchema = z.object({
  status: EmailProcessingStatusSchema.optional(),
  category: EmailCategorySchema.optional(),
  search: z.string().optional(),
});

export const IngestEmailsBodySchema = z.object({
  emails: z.array(CustomerEmailSchema).min(1).max(100),
});

export const DraftActionBodySchema = z.object({
  actor: z.string().trim().min(1).default("human_reviewer"),
  allowAutoSendIfEligible: z.boolean().optional().default(false),
});

export const ApproveDraftBodySchema = z.object({
  draftId: z.string().min(1),
  actor: z.string().trim().min(1).default("human_reviewer"),
  idempotencyKey: z.string().min(1).optional(),
});

export const EditDraftBodySchema = z.object({
  draftId: z.string().min(1),
  editedSubject: z.string().trim().min(1).optional(),
  editedBody: z.string().trim().min(1),
  actor: z.string().trim().min(1).default("human_reviewer"),
  idempotencyKey: z.string().min(1).optional(),
});

export const CustomReplyBodySchema = z.object({
  subject: z.string().trim().min(1).optional(),
  replyBody: z.string().trim().min(1),
  actor: z.string().trim().min(1).default("human_reviewer"),
  idempotencyKey: z.string().min(1).optional(),
});

export const AutoSendRequestBodySchema = z.object({
  draftId: z.string().min(1).optional(),
  idempotencyKey: z.string().min(1).optional(),
});

export const KillSwitchBodySchema = z.object({
  enabled: z.boolean(),
  actor: z.string().trim().min(1).default("admin_operator"),
  reason: z.string().trim().min(1).default("Dashboard kill switch toggle"),
});

export const GlobalAutoSendBodySchema = z.object({
  enabled: z.boolean(),
  confirmed: z.boolean().default(false),
  actor: z.string().trim().min(1).default("admin_operator"),
  reason: z.string().trim().min(1).default("Dashboard global auto-send toggle"),
});

export const SubtypeParamsSchema = z.object({
  category: EmailCategorySchema,
  subtype: SubtypeKeySchema,
});

export const EnableSubtypeBodySchema = z.object({
  confirmed: z.boolean().default(false),
  actor: z.string().trim().min(1).default("admin_operator"),
  reason: z.string().trim().min(1).default("Explicit operator activation"),
});

export const RevokeSubtypeBodySchema = z.object({
  actor: z.string().trim().min(1).default("admin_operator"),
  reason: z.string().trim().min(1).default("Manual operator revocation"),
});

export const RecordQualitySignalBodySchema = z.object({
  signalType: z.enum(QUALITY_SIGNAL_TYPES),
  details: z.string().trim().min(1),
  actor: z.string().trim().min(1).default("admin_operator"),
  emailId: z.string().min(1).nullable().optional(),
  draftId: z.string().min(1).nullable().optional(),
});
