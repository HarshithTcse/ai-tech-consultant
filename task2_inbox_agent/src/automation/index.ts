export {
  HARD_REVOKE_SIGNAL_TYPES,
  MIN_EVALUATIONS_FOR_RATIO,
  MIN_QUALITY_SCORE,
  QUALITY_WINDOW_SIZE,
  assessSubtypeQuality,
} from "./quality.js";
export {
  type AutoSendAttemptResult,
  type EnableSubtypeInput,
  QUALITY_SIGNAL_TYPES,
  type QualityAssessment,
  type QualitySignal,
  QualitySignalSchema,
  type QualitySignalType,
  QualitySignalTypeSchema,
  type RevokeSubtypeInput,
  type SubtypeEligibilityEvaluation,
} from "./schemas.js";
export {
  AutomationService,
  type AutomationServiceOptions,
  isBlockedEmailKind,
  normalizeSubtype,
} from "./service.js";
