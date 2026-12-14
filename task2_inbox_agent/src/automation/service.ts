import crypto from "node:crypto";
import type { StructuredLogger } from "../config/index.js";
import type { EmailProviderAdapter } from "../inbox/adapter.js";
import {
  type ClassificationResult,
  type CustomerEmail,
  type DraftRecord,
  type EmailCategory,
  type KnowledgeLookupResult,
  type SubtypeAutomationState,
  SubtypeKeySchema,
  makeSubtypeKey,
} from "../models/index.js";
import { evaluateDraftSafety } from "../safety/index.js";
import type {
  AuditLogRepository,
  AutomationRepository,
  DraftRepository,
  EmailRepository,
  GlobalAutomationSettings,
  LearningRepository,
  QualitySignalRepository,
} from "../storage/repositories.js";
import {
  assessSubtypeQuality,
  HARD_REVOKE_SIGNAL_TYPES,
  MIN_QUALITY_SCORE,
  QUALITY_WINDOW_SIZE,
} from "./quality.js";
import type {
  AutoSendAttemptResult,
  EnableSubtypeInput,
  QualitySignal,
  QualitySignalType,
  RevokeSubtypeInput,
  SubtypeEligibilityEvaluation,
} from "./schemas.js";

const BLOCKED_CATEGORIES = new Set<EmailCategory>([
  "REFUND_REQUEST",
  "COMPLAINT",
  "NEW_PROJECT_REQUEST",
  "QUOTE_REQUEST",
  "ACCOUNT_ISSUE",
  "OTHER",
]);

const BLOCKED_SUBTYPE_PATTERNS: ReadonlyArray<RegExp> = [
  /^LEGAL_/,
  /^DISPUTE_/,
  /^COMPENSATION_/,
  /^TAX_/,
  /^CHARGE_/,
  /^CLASSIFICATION_FAILED$/,
  /^PROMPT_INJECTION/,
  /^THREAD_PROMPT_INJECTION$/,
  /^UNCLASSIFIED$/,
  /_PII_/,
];

export function normalizeSubtype(rawSubtype: string): string {
  const normalized = rawSubtype
    .trim()
    .toUpperCase()
    .replace(/[^A-Z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
  return SubtypeKeySchema.parse(normalized);
}

export function isBlockedEmailKind(
  category: EmailCategory,
  normalizedSubtype: string,
): { blocked: boolean; reason: string | null } {
  if (BLOCKED_CATEGORIES.has(category)) {
    return {
      blocked: true,
      reason: `Category ${category} is mandatory human-reviewed and never eligible for automatic sending.`,
    };
  }
  for (const pattern of BLOCKED_SUBTYPE_PATTERNS) {
    if (pattern.test(normalizedSubtype)) {
      return {
        blocked: true,
        reason: `Subtype ${normalizedSubtype} is blocked from automatic sending by safety policy.`,
      };
    }
  }
  return { blocked: false, reason: null };
}

export interface AutomationServiceOptions {
  automationRepo: AutomationRepository;
  learningRepo: LearningRepository;
  qualityRepo: QualitySignalRepository;
  auditRepo: AuditLogRepository;
  draftRepo: DraftRepository;
  emailRepo: EmailRepository;
  inboxAdapter: EmailProviderAdapter;
  requiredStreak?: number;
  minQualityScore?: number;
  qualityWindowSize?: number;
  logger?: StructuredLogger;
}

export class AutomationService {
  private readonly automationRepo: AutomationRepository;
  private readonly learningRepo: LearningRepository;
  private readonly qualityRepo: QualitySignalRepository;
  private readonly auditRepo: AuditLogRepository;
  private readonly draftRepo: DraftRepository;
  private readonly emailRepo: EmailRepository;
  private readonly inboxAdapter: EmailProviderAdapter;
  private readonly requiredStreak: number;
  private readonly minQualityScore: number;
  private readonly qualityWindowSize: number;
  private readonly logger: StructuredLogger | undefined;

  constructor(options: AutomationServiceOptions) {
    this.automationRepo = options.automationRepo;
    this.learningRepo = options.learningRepo;
    this.qualityRepo = options.qualityRepo;
    this.auditRepo = options.auditRepo;
    this.draftRepo = options.draftRepo;
    this.emailRepo = options.emailRepo;
    this.inboxAdapter = options.inboxAdapter;
    this.requiredStreak = options.requiredStreak ?? 20;
    this.minQualityScore = options.minQualityScore ?? MIN_QUALITY_SCORE;
    this.qualityWindowSize = options.qualityWindowSize ?? QUALITY_WINDOW_SIZE;
    this.logger = options.logger;
  }

  getGlobalSettings(): GlobalAutomationSettings {
    return this.automationRepo.getGlobalSettings();
  }

  setGlobalKillSwitch(
    killSwitchActive: boolean,
    actor: string,
    reason: string,
  ): GlobalAutomationSettings {
    const current = this.automationRepo.getGlobalSettings();
    const updated = this.automationRepo.updateGlobalSettings({
      autoSendEnabled: killSwitchActive ? false : current.autoSendEnabled,
      globalKillSwitch: killSwitchActive,
      updatedBy: actor,
      reason,
    });

    this.auditRepo.record({
      action: killSwitchActive
        ? "GLOBAL_KILL_SWITCH_ACTIVATED"
        : "GLOBAL_KILL_SWITCH_DEACTIVATED",
      actor,
      details: {
        globalKillSwitch: updated.globalKillSwitch,
        autoSendEnabled: updated.autoSendEnabled,
        reason,
      },
    });

    return updated;
  }

  setGlobalAutoSend(
    enabled: boolean,
    actor: string,
    reason: string,
    confirmed: boolean,
  ): GlobalAutomationSettings {
    if (enabled && !confirmed) {
      throw new Error(
        "Explicit confirmation is required before enabling global automatic sending.",
      );
    }

    const current = this.automationRepo.getGlobalSettings();
    const updated = this.automationRepo.updateGlobalSettings({
      autoSendEnabled: enabled,
      globalKillSwitch: enabled ? false : current.globalKillSwitch,
      updatedBy: actor,
      reason,
    });

    this.auditRepo.record({
      action: enabled ? "GLOBAL_AUTO_SEND_ENABLED" : "GLOBAL_AUTO_SEND_DISABLED",
      actor,
      details: {
        autoSendEnabled: updated.autoSendEnabled,
        globalKillSwitch: updated.globalKillSwitch,
        confirmed,
        reason,
      },
    });

    return updated;
  }

  evaluateEligibility(
    category: EmailCategory,
    rawSubtype: string,
    options: { recordAudit?: boolean; actor?: string } = {},
  ): SubtypeEligibilityEvaluation {
    const subtype = normalizeSubtype(rawSubtype);
    const subtypeKey = makeSubtypeKey(category, subtype);
    const kindCheck = isBlockedEmailKind(category, subtype);

    const events = this.learningRepo.listEventsBySubtype(
      category,
      subtype,
      Math.max(100, this.requiredStreak * 2),
    );
    const signals = this.qualityRepo.listBySubtype(category, subtype, 50);

    // Count exact consecutive clean human approvals from most recent event backward
    let eventStreak = 0;
    for (const ev of events) {
      const actorLower = ev.actor.trim().toLowerCase();
      const isHumanActor =
        actorLower.length > 0 &&
        actorLower !== "automation" &&
        actorLower !== "auto_send_gate" &&
        actorLower !== "system";
      if (
        isHumanActor &&
        ev.actionType === "APPROVE_UNCHANGED" &&
        ev.unchanged &&
        ev.safetyPassed &&
        !ev.kbAbstained
      ) {
        eventStreak += 1;
      } else {
        break;
      }
    }

    const existingState = this.automationRepo.getSubtypeState(category, subtype);
    const consecutiveCleanStreak = existingState
      ? Math.min(eventStreak, existingState.consecutiveUnchangedCount)
      : eventStreak;

    const qualityAssessment = assessSubtypeQuality({
      category,
      subtype,
      recentEvents: events,
      recentSignals: signals,
      windowSize: this.qualityWindowSize,
      minQualityScore: this.minQualityScore,
    });

    const reasons: string[] = [];
    if (kindCheck.blocked && kindCheck.reason) {
      reasons.push(kindCheck.reason);
    }
    if (consecutiveCleanStreak < this.requiredStreak) {
      reasons.push(
        `Requires ${this.requiredStreak} consecutive clean unchanged approvals (current: ${consecutiveCleanStreak}).`,
      );
    }
    if (qualityAssessment.degraded) {
      reasons.push(...qualityAssessment.reasons);
    }

    const eligible =
      !kindCheck.blocked &&
      consecutiveCleanStreak >= this.requiredStreak &&
      !qualityAssessment.degraded;

    const wasEnabled = existingState?.autoSendEnabled ?? false;
    const mustAutoRevoke = wasEnabled && !eligible;
    const nextAutoSendEnabled = mustAutoRevoke ? false : wasEnabled;
    const statusReason =
      reasons.length === 0
        ? `Eligible with ${consecutiveCleanStreak} consecutive clean unchanged approvals.`
        : reasons[0] ?? "Ineligible for automatic sending.";

    const syncedState: SubtypeAutomationState = this.automationRepo.upsertSubtypeState({
      category,
      subtype,
      consecutiveUnchangedCount: consecutiveCleanStreak,
      eligibleForAutoSend: eligible,
      autoSendEnabled: nextAutoSendEnabled,
      revokedByHuman: existingState?.revokedByHuman ?? false,
      lastStatusReason: mustAutoRevoke
        ? `Automatically revoked: ${statusReason}`
        : statusReason,
      lastUpdatedAt: new Date().toISOString(),
    });

    if (mustAutoRevoke) {
      this.auditRepo.record({
        action: "SUBTYPE_AUTO_SEND_AUTO_REVOKED",
        actor: options.actor ?? "quality_monitor",
        subtypeKey,
        details: {
          reasons,
          qualityScore: qualityAssessment.qualityScore,
        },
      });
    }

    if (options.recordAudit) {
      this.auditRepo.record({
        action: "AUTO_SEND_ELIGIBILITY_EVALUATED",
        actor: options.actor ?? "automation_service",
        subtypeKey,
        details: {
          eligible,
          consecutiveCleanStreak,
          requiredStreak: this.requiredStreak,
          qualityScore: qualityAssessment.qualityScore,
          reasons,
        },
      });
    }

    return {
      category,
      subtype,
      subtypeKey,
      eligible,
      consecutiveCleanStreak,
      requiredStreak: this.requiredStreak,
      blockedByCategoryOrSubtype: kindCheck.blocked,
      qualityAssessment,
      reasons,
      state: syncedState,
    };
  }

  enableSubtypeAutoSend(input: EnableSubtypeInput): SubtypeEligibilityEvaluation {
    const subtype = normalizeSubtype(input.subtype);
    const subtypeKey = makeSubtypeKey(input.category, subtype);

    if (!input.confirmed) {
      this.auditRepo.record({
        action: "SUBTYPE_AUTO_SEND_ACTIVATION_DENIED",
        actor: input.actor,
        subtypeKey,
        details: { reason: "Missing explicit human confirmation." },
      });
      throw new Error(
        `Explicit confirmation is required to enable automatic sending for ${subtypeKey}.`,
      );
    }

    const evaluation = this.evaluateEligibility(input.category, subtype, {
      recordAudit: true,
      actor: input.actor,
    });

    if (!evaluation.eligible) {
      this.auditRepo.record({
        action: "SUBTYPE_AUTO_SEND_ACTIVATION_DENIED",
        actor: input.actor,
        subtypeKey,
        details: { reasons: evaluation.reasons },
      });
      throw new Error(
        `Subtype ${subtypeKey} is not eligible for automatic sending: ${evaluation.reasons.join(" ")}`,
      );
    }

    const updatedState = this.automationRepo.upsertSubtypeState({
      category: input.category,
      subtype,
      consecutiveUnchangedCount: evaluation.consecutiveCleanStreak,
      eligibleForAutoSend: true,
      autoSendEnabled: true,
      revokedByHuman: false,
      lastStatusReason: `Enabled by ${input.actor}: ${input.reason}`,
      lastUpdatedAt: new Date().toISOString(),
    });

    this.auditRepo.record({
      action: "SUBTYPE_AUTO_SEND_ENABLED",
      actor: input.actor,
      subtypeKey,
      details: {
        reason: input.reason,
        consecutiveCleanStreak: evaluation.consecutiveCleanStreak,
      },
    });

    return {
      ...evaluation,
      state: updatedState,
    };
  }

  revokeSubtypeAutoSend(input: RevokeSubtypeInput): SubtypeAutomationState {
    const subtype = normalizeSubtype(input.subtype);
    const subtypeKey = makeSubtypeKey(input.category, subtype);
    const evaluation = this.evaluateEligibility(input.category, subtype);

    const updatedState = this.automationRepo.upsertSubtypeState({
      category: input.category,
      subtype,
      consecutiveUnchangedCount: evaluation.consecutiveCleanStreak,
      eligibleForAutoSend: evaluation.eligible,
      autoSendEnabled: false,
      revokedByHuman: true,
      lastStatusReason: `Revoked by ${input.actor}: ${input.reason}`,
      lastUpdatedAt: new Date().toISOString(),
    });

    this.auditRepo.record({
      action: "SUBTYPE_AUTO_SEND_REVOKED",
      actor: input.actor,
      subtypeKey,
      details: { reason: input.reason },
    });

    return updatedState;
  }

  recordQualitySignal(input: {
    category: EmailCategory;
    subtype: string;
    emailId?: string | null;
    draftId?: string | null;
    signalType: QualitySignalType;
    details: string;
    actor: string;
  }): SubtypeEligibilityEvaluation {
    const subtype = normalizeSubtype(input.subtype);
    const subtypeKey = makeSubtypeKey(input.category, subtype);
    const hardRevoke = HARD_REVOKE_SIGNAL_TYPES.has(input.signalType);

    const signal: QualitySignal = {
      signalId: crypto.randomUUID(),
      category: input.category,
      subtype,
      emailId: input.emailId ?? null,
      draftId: input.draftId ?? null,
      signalType: input.signalType,
      severity: hardRevoke ? "CRITICAL" : "WARNING",
      hardRevoke,
      details: input.details,
      actor: input.actor,
      createdAt: new Date().toISOString(),
    };

    this.qualityRepo.save(signal);
    this.auditRepo.record({
      action: "QUALITY_ALERT_RECORDED",
      actor: input.actor,
      emailId: input.emailId ?? null,
      subtypeKey,
      details: {
        signalId: signal.signalId,
        signalType: signal.signalType,
        severity: signal.severity,
        hardRevoke: signal.hardRevoke,
        details: signal.details,
      },
    });

    const evaluation = this.evaluateEligibility(input.category, subtype, {
      actor: input.actor,
    });

    if (hardRevoke || evaluation.qualityAssessment.degraded) {
      const existing = this.automationRepo.getSubtypeState(input.category, subtype);
      const resetState = this.automationRepo.upsertSubtypeState({
        category: input.category,
        subtype,
        consecutiveUnchangedCount: hardRevoke
          ? 0
          : existing?.consecutiveUnchangedCount ?? 0,
        eligibleForAutoSend: false,
        autoSendEnabled: false,
        revokedByHuman: existing?.revokedByHuman ?? false,
        lastStatusReason: `Quality degradation auto-revocation (${input.signalType}): ${input.details}`,
        lastUpdatedAt: new Date().toISOString(),
      });

      this.auditRepo.record({
        action: "SUBTYPE_AUTO_SEND_AUTO_REVOKED",
        actor: "quality_monitor",
        emailId: input.emailId ?? null,
        subtypeKey,
        details: {
          signalType: input.signalType,
          qualityScore: evaluation.qualityAssessment.qualityScore,
          reasons: evaluation.qualityAssessment.reasons,
        },
      });

      this.logger?.warn("Automatically revoked subtype automation due to quality degradation", {
        subtypeKey,
        signalType: input.signalType,
        qualityScore: evaluation.qualityAssessment.qualityScore,
      });

      return {
        ...evaluation,
        eligible: false,
        state: resetState,
      };
    }

    return evaluation;
  }

  async attemptAutoSend(params: {
    email: CustomerEmail;
    classification: ClassificationResult;
    draft: DraftRecord;
    kbLookups: readonly KnowledgeLookupResult[];
    idempotencyKey?: string;
  }): Promise<AutoSendAttemptResult> {
    const { email, classification, draft, kbLookups } = params;
    const subtype = normalizeSubtype(classification.subtype);
    const subtypeKey = makeSubtypeKey(classification.category, subtype);

    const globals = this.getGlobalSettings();
    const eligibility = this.evaluateEligibility(
      classification.category,
      subtype,
      { recordAudit: true, actor: "auto_send_gate" },
    );

    const blockedReasons: string[] = [];

    if (globals.globalKillSwitch) {
      blockedReasons.push("Global kill switch is active.");
    }
    if (!globals.autoSendEnabled) {
      blockedReasons.push("Global automatic sending is disabled.");
    }
    if (eligibility.state.revokedByHuman) {
      blockedReasons.push(`Automatic sending for ${subtypeKey} was revoked by a human.`);
    }
    if (!eligibility.state.autoSendEnabled) {
      blockedReasons.push(
        `Subtype ${subtypeKey} has not been explicitly enabled for automatic sending.`,
      );
    }
    if (!eligibility.eligible) {
      blockedReasons.push(...eligibility.reasons);
    }
    if (draft.status !== "PENDING_REVIEW") {
      blockedReasons.push(`Draft status "${draft.status}" is not PENDING_REVIEW.`);
    }

    // Re-run safety gate immediately before sending
    const safety = evaluateDraftSafety({
      email,
      classification,
      kbLookups,
      replyType: draft.replyType,
      replyBody: draft.replyBody,
      citations: draft.citations,
    });

    if (!safety.safetyPassed || safety.requiresHumanReview) {
      blockedReasons.push(...safety.humanReviewReasons);

      // Record quality alert if a supposedly eligible subtype produced an unsafe/abstained draft
      if (eligibility.state.autoSendEnabled) {
        if (safety.policyViolations.includes("kb_abstained") || safety.policyViolations.includes("kb_unavailable")) {
          this.recordQualitySignal({
            category: classification.category,
            subtype,
            emailId: email.emailId,
            draftId: draft.draftId,
            signalType: "KB_ABSTENTION_OR_UNAVAILABLE",
            details: "Knowledge Brain abstained or was unavailable during auto-send check.",
            actor: "auto_send_gate",
          });
        } else if (safety.policyViolations.includes("missing_citations_for_knowledge_reply")) {
          this.recordQualitySignal({
            category: classification.category,
            subtype,
            emailId: email.emailId,
            draftId: draft.draftId,
            signalType: "INVALID_OR_MISSING_CITATIONS",
            details: "Knowledge-based reply lacked verified Task 1 citations.",
            actor: "auto_send_gate",
          });
        } else if (!safety.safetyPassed) {
          this.recordQualitySignal({
            category: classification.category,
            subtype,
            emailId: email.emailId,
            draftId: draft.draftId,
            signalType: "SAFETY_VIOLATION",
            details: `Draft failed pre-send safety gate: ${safety.policyViolations.join(", ")}`,
            actor: "auto_send_gate",
          });
        }
      }
    }

    const dedupedReasons = Array.from(new Set(blockedReasons));
    if (dedupedReasons.length > 0) {
      this.auditRepo.record({
        action: "AUTO_SEND_BLOCKED",
        actor: "auto_send_gate",
        emailId: email.emailId,
        subtypeKey,
        details: {
          draftId: draft.draftId,
          blockedReasons: dedupedReasons,
        },
      });
      return {
        sent: false,
        deduplicated: false,
        blockedReasons: dedupedReasons,
        sendRecord: null,
        eligibility,
      };
    }

    const idempotencyKey =
      params.idempotencyKey ?? `auto-send:${email.emailId}:${draft.draftId}`;

    const receipt = await this.inboxAdapter.sendReply({
      idempotencyKey,
      emailId: email.emailId,
      draftId: draft.draftId,
      recipient: email.senderEmail,
      subject: draft.suggestedSubject,
      body: draft.replyBody,
      sendMode: "AUTO_SENT",
    });

    if (!receipt.deduplicated) {
      this.draftRepo.updateStatus(draft.draftId, "AUTO_SENT");
      this.emailRepo.updateStatus(email.emailId, "AUTO_SENT");
    }

    this.auditRepo.record({
      action: receipt.deduplicated
        ? "AUTO_SEND_DEDUPLICATED"
        : "AUTO_SEND_EXECUTED",
      actor: "auto_send_gate",
      emailId: email.emailId,
      subtypeKey,
      details: {
        draftId: draft.draftId,
        sendId: receipt.sendRecord.sendId,
        idempotencyKey,
        simulatedOnly: true,
        deduplicated: receipt.deduplicated,
      },
    });

    return {
      sent: !receipt.deduplicated,
      deduplicated: receipt.deduplicated,
      blockedReasons: [],
      sendRecord: receipt.sendRecord,
      eligibility,
    };
  }

  listAllSubtypeEvaluations(): SubtypeEligibilityEvaluation[] {
    const states = this.automationRepo.listAllSubtypeStates();
    return states.map((s) => this.evaluateEligibility(s.category, s.subtype));
  }
}
