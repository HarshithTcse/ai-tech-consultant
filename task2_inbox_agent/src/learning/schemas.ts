import { z } from "zod";
import type {
  DraftRecord,
  LearningActionType,
  LearningEvent,
  LearningPreference,
  OutboundSendRecord,
} from "../models/index.js";

export const ExtractedFeedbackSchema = z.object({
  corrections: z.array(z.string().trim().min(1)).max(6).default([]),
  preferences: z.array(z.string().trim().min(1)).max(6).default([]),
});
export type ExtractedFeedback = z.infer<typeof ExtractedFeedbackSchema>;

export interface ApproveUnchangedInput {
  emailId: string;
  draftId: string;
  actor: string;
  idempotencyKey?: string;
}

export interface EditAndSendInput {
  emailId: string;
  draftId: string;
  editedSubject?: string;
  editedBody: string;
  actor: string;
  idempotencyKey?: string;
}

export interface WriteOwnReplyInput {
  emailId: string;
  subject?: string;
  replyBody: string;
  actor: string;
  idempotencyKey?: string;
}

export interface LearningActionResult {
  actionType: LearningActionType;
  event: LearningEvent;
  preferencesAdded: LearningPreference[];
  updatedDraft: DraftRecord | null;
  sendRecord: OutboundSendRecord;
  deduplicatedSend: boolean;
  subtypeStreak: number;
  /** Clearly states this system uses inspectable in-context retrieval, not weight fine-tuning. */
  learningMechanism: "IN_CONTEXT_RETRIEVAL";
}

export interface LearningMetricsSummary {
  totalLearningEvents: number;
  unchangedApprovals: number;
  unsafeOrFallbackApprovals: number;
  editedDrafts: number;
  humanWrittenReplies: number;
  storedPreferencesCount: number;
  acceptanceRate: number;
  learningMechanism: "IN_CONTEXT_RETRIEVAL";
  subtypeStreaks: Array<{
    category: string;
    subtype: string;
    consecutiveUnchangedCount: number;
  }>;
}
