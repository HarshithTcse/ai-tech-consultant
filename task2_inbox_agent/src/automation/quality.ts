import type { EmailCategory, LearningEvent } from "../models/index.js";
import type { QualityAssessment, QualitySignal, QualitySignalType } from "./schemas.js";

export const QUALITY_WINDOW_SIZE = 20;
export const MIN_QUALITY_SCORE = 0.9;
export const MIN_EVALUATIONS_FOR_RATIO = 5;

export const HARD_REVOKE_SIGNAL_TYPES = new Set<QualitySignalType>([
  "POST_AUTO_SEND_CORRECTION",
  "CUSTOMER_COMPLAINT_ON_AUTO_REPLY",
  "KB_ABSTENTION_OR_UNAVAILABLE",
  "INVALID_OR_MISSING_CITATIONS",
  "SAFETY_VIOLATION",
]);

export function assessSubtypeQuality(params: {
  category: EmailCategory;
  subtype: string;
  recentEvents: readonly LearningEvent[];
  recentSignals: readonly QualitySignal[];
  windowSize?: number;
  minQualityScore?: number;
}): QualityAssessment {
  const windowSize = params.windowSize ?? QUALITY_WINDOW_SIZE;
  const minQualityScore = params.minQualityScore ?? MIN_QUALITY_SCORE;

  const eventsInWindow = params.recentEvents.slice(0, windowSize);
  const signalsInWindow = params.recentSignals.slice(0, windowSize);

  const hardRevokeSignals = signalsInWindow.filter(
    (s) => s.hardRevoke || HARD_REVOKE_SIGNAL_TYPES.has(s.signalType),
  );

  // Determine whether a clean 20-event streak has occurred strictly AFTER the latest hard-revoke signal
  const latestHardRevokeAt = hardRevokeSignals[0]?.createdAt ?? null;
  const activeSignals = latestHardRevokeAt
    ? signalsInWindow
    : signalsInWindow;

  let negativeEvents = 0;
  for (const ev of eventsInWindow) {
    if (!ev.unchanged || !ev.safetyPassed || ev.kbAbstained) {
      negativeEvents += 1;
    }
  }

  // Only count hard-revoke signals that are NOT superseded by a full clean streak after them
  const unresolvedHardRevoke = hardRevokeSignals.some((sig) => {
    const cleanEventsAfterSignal = eventsInWindow.filter(
      (ev) =>
        ev.createdAt > sig.createdAt &&
        ev.actionType === "APPROVE_UNCHANGED" &&
        ev.unchanged &&
        ev.safetyPassed &&
        !ev.kbAbstained,
    ).length;
    return cleanEventsAfterSignal < windowSize;
  });

  const activeWarningSignals = activeSignals.filter((sig) => {
    const cleanEventsAfterSignal = eventsInWindow.filter(
      (ev) =>
        ev.createdAt > sig.createdAt &&
        ev.actionType === "APPROVE_UNCHANGED" &&
        ev.unchanged &&
        ev.safetyPassed &&
        !ev.kbAbstained,
    ).length;
    return cleanEventsAfterSignal < windowSize;
  });

  const negativeCount = negativeEvents + activeWarningSignals.length;
  const evaluatedCount = eventsInWindow.length + activeWarningSignals.length;
  const rawScore =
    evaluatedCount === 0 ? 1 : Math.max(0, 1 - negativeCount / evaluatedCount);
  const qualityScore = Number(rawScore.toFixed(4));

  const reasons: string[] = [];
  if (unresolvedHardRevoke) {
    const latest = hardRevokeSignals[0];
    reasons.push(
      `Hard quality revocation triggered by ${latest?.signalType ?? "CRITICAL_SIGNAL"}: ${latest?.details ?? "quality failure"}.`,
    );
  }
  if (evaluatedCount >= MIN_EVALUATIONS_FOR_RATIO && qualityScore < minQualityScore) {
    reasons.push(
      `Rolling quality score ${qualityScore.toFixed(2)} fell below minimum threshold ${minQualityScore.toFixed(2)} (${negativeCount} negative outcome(s) in ${evaluatedCount} evaluations).`,
    );
  }

  return {
    category: params.category,
    subtype: params.subtype,
    windowSize,
    evaluatedCount,
    negativeCount,
    hardRevokeTriggered: unresolvedHardRevoke,
    qualityScore,
    minQualityScore,
    degraded: reasons.length > 0,
    reasons,
  };
}
