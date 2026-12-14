import { z } from "zod";
import {
  type DraftRecord,
  type EmailCategory,
  type KnowledgeLookupResult,
  ReplyTypeSchema,
} from "../models/index.js";
import type { SafetyEvaluationResult } from "../safety/policyGate.js";

export const ClaudeDraftOutputSchema = z.object({
  suggestedSubject: z.string().trim().min(1).max(200),
  replyBody: z.string().trim().min(1).max(8000),
  replyType: ReplyTypeSchema,
  reasoningSummary: z.string().trim().min(1).max(600),
  missingInformationQuestions: z.array(z.string().trim().min(1)).max(5).default([]),
  usedCitationIndices: z.array(z.number().int().positive()).default([]),
});
export type ClaudeDraftOutput = z.infer<typeof ClaudeDraftOutputSchema>;

export interface LearningContextData {
  examples: string[];
  preferences: string[];
}

export interface LearningContextProvider {
  getDraftingContext(
    category: EmailCategory,
    subtype: string,
  ): LearningContextData;
}

export interface DraftingOutcome {
  ok: boolean;
  draft: DraftRecord;
  kbLookups: KnowledgeLookupResult[];
  safety: SafetyEvaluationResult;
  fallbackUsed: boolean;
  errorMessage: string | null;
  /** Drafting never sends emails. */
  sendTriggered: false;
}
