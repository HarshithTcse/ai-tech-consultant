import { z } from "zod";
import {
  EmailCategorySchema,
  type OutboundSendRecord,
  SubtypeKeySchema,
  type SubtypeAutomationState,
} from "../models/index.js";

export const QUALITY_SIGNAL_TYPES = [
  "POST_AUTO_SEND_CORRECTION",
  "CUSTOMER_COMPLAINT_ON_AUTO_REPLY",
  "KB_ABSTENTION_OR_UNAVAILABLE",
  "INVALID_OR_MISSING_CITATIONS",
  "SAFETY_VIOLATION",
  "HUMAN_EDIT_FEEDBACK",
] as const;

export const QualitySignalTypeSchema = z.enum(QUALITY_SIGNAL_TYPES);
export type QualitySignalType = z.infer<typeof QualitySignalTypeSchema>;

export const QualitySignalSchema = z.object({
  signalId: z.string().min(1),
  category: EmailCategorySchema,
  subtype: SubtypeKeySchema,
  emailId: z.string().nullable(),
  draftId: z.string().nullable(),
  signalType: QualitySignalTypeSchema,
  severity: z.enum(["WARNING", "CRITICAL"]),
  hardRevoke: z.boolean(),
  details: z.string().min(1),
  actor: z.string().min(1),
  createdAt: z.string().datetime(),
});
export type QualitySignal = z.infer<typeof QualitySignalSchema>;

export interface QualityAssessment {
  category: z.infer<typeof EmailCategorySchema>;
  subtype: string;
  windowSize: number;
  evaluatedCount: number;
  negativeCount: number;
  hardRevokeTriggered: boolean;
  qualityScore: number;
  minQualityScore: number;
  degraded: boolean;
  reasons: string[];
}

export interface SubtypeEligibilityEvaluation {
  category: z.infer<typeof EmailCategorySchema>;
  subtype: string;
  subtypeKey: string;
  eligible: boolean;
  consecutiveCleanStreak: number;
  requiredStreak: number;
  blockedByCategoryOrSubtype: boolean;
  qualityAssessment: QualityAssessment;
  reasons: string[];
  state: SubtypeAutomationState;
}

export interface EnableSubtypeInput {
  category: z.infer<typeof EmailCategorySchema>;
  subtype: string;
  actor: string;
  reason: string;
  confirmed: boolean;
}

export interface RevokeSubtypeInput {
  category: z.infer<typeof EmailCategorySchema>;
  subtype: string;
  actor: string;
  reason: string;
}

export interface AutoSendAttemptResult {
  sent: boolean;
  deduplicated: boolean;
  blockedReasons: string[];
  sendRecord: OutboundSendRecord | null;
  eligibility: SubtypeEligibilityEvaluation;
}
