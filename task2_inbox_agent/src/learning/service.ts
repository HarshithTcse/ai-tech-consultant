import crypto from "node:crypto";
import type { LlmTextClient } from "../classification/index.js";
import type { StructuredLogger } from "../config/index.js";
import type {
  LearningContextData,
  LearningContextProvider,
} from "../drafting/index.js";
import type { EmailProviderAdapter } from "../inbox/adapter.js";
import {
  type CustomerEmail,
  type DraftRecord,
  type EmailCategory,
  type LearningEvent,
  type LearningPreference,
  type SubtypeAutomationState,
  makeSubtypeKey,
} from "../models/index.js";
import { type PiiScrubContext, scrubCustomerPii } from "../safety/index.js";
import type {
  AuditLogRepository,
  AutomationRepository,
  ClassificationRepository,
  DraftRepository,
  EmailRepository,
  KnowledgeLookupRepository,
  LearningRepository,
} from "../storage/repositories.js";
import { analyzeReplyDiff, extractPreferencesFromCustomReply } from "./diff.js";
import {
  type ApproveUnchangedInput,
  type EditAndSendInput,
  ExtractedFeedbackSchema,
  type LearningActionResult,
  type LearningMetricsSummary,
  type WriteOwnReplyInput,
} from "./schemas.js";

export interface LearningServiceOptions {
  emailRepo: EmailRepository;
  classificationRepo: ClassificationRepository;
  draftRepo: DraftRepository;
  lookupRepo: KnowledgeLookupRepository;
  learningRepo: LearningRepository;
  automationRepo: AutomationRepository;
  auditRepo: AuditLogRepository;
  inboxAdapter: EmailProviderAdapter;
  llmClient?: LlmTextClient;
  logger?: StructuredLogger;
}

function buildPiiContext(email: CustomerEmail): PiiScrubContext {
  const extraNames: string[] = [];
  for (const prev of email.previousMessages) {
    if (prev.direction === "INBOUND" && prev.senderName !== email.senderName) {
      extraNames.push(prev.senderName);
    }
  }
  return {
    customerName: email.senderName,
    customerEmail: email.senderEmail,
    extraNames,
  };
}

export class LearningService implements LearningContextProvider {
  private readonly emailRepo: EmailRepository;
  private readonly classificationRepo: ClassificationRepository;
  private readonly draftRepo: DraftRepository;
  private readonly lookupRepo: KnowledgeLookupRepository;
  private readonly learningRepo: LearningRepository;
  private readonly automationRepo: AutomationRepository;
  private readonly auditRepo: AuditLogRepository;
  private readonly inboxAdapter: EmailProviderAdapter;
  private readonly llmClient: LlmTextClient | undefined;
  private readonly logger: StructuredLogger | undefined;

  constructor(options: LearningServiceOptions) {
    this.emailRepo = options.emailRepo;
    this.classificationRepo = options.classificationRepo;
    this.draftRepo = options.draftRepo;
    this.lookupRepo = options.lookupRepo;
    this.learningRepo = options.learningRepo;
    this.automationRepo = options.automationRepo;
    this.auditRepo = options.auditRepo;
    this.inboxAdapter = options.inboxAdapter;
    this.llmClient = options.llmClient;
    this.logger = options.logger;
  }

  /**
   * Retrieves sanitized, subtype-isolated approved examples and writing preferences
   * for in-context drafting guidance (never weight fine-tuning).
   */
  getDraftingContext(
    category: EmailCategory,
    subtype: string,
  ): LearningContextData {
    const events = this.learningRepo.listEventsBySubtype(category, subtype, 10);
    const prefs = this.learningRepo.listPreferencesBySubtype(category, subtype, 10);

    const examples: string[] = [];
    for (const ev of events) {
      if (ev.safetyPassed && !ev.kbAbstained) {
        examples.push(ev.sanitizedFinalBody);
      }
      if (examples.length >= 3) {
        break;
      }
    }

    const uniquePrefs = Array.from(
      new Set(prefs.map((p) => p.preferenceText)),
    ).slice(0, 6);

    return {
      examples,
      preferences: uniquePrefs,
    };
  }

  async approveUnchanged(
    input: ApproveUnchangedInput,
  ): Promise<LearningActionResult> {
    const normalizedActor = input.actor.trim().toLowerCase();
    if (
      !normalizedActor ||
      normalizedActor === "automation" ||
      normalizedActor === "auto_send_gate" ||
      normalizedActor === "system"
    ) {
      throw new Error(
        `Only genuine human reviewers may approve drafts unchanged (invalid actor="${input.actor}").`,
      );
    }
    const email = this.requireEmail(input.emailId);
    const draft = this.requireDraftForEmail(input.draftId, input.emailId);
    if (draft.status !== "PENDING_REVIEW") {
      throw new Error(
        `Draft "${draft.draftId}" is not pending review (status="${draft.status}")`,
      );
    }

    const kbAbstained = this.didKnowledgeAbstain(email.emailId);
    const idempotencyKey =
      input.idempotencyKey ?? `human-approve:${email.emailId}:${draft.draftId}`;

    const sendReceipt = await this.inboxAdapter.sendReply({
      idempotencyKey,
      emailId: email.emailId,
      draftId: draft.draftId,
      recipient: email.senderEmail,
      subject: draft.suggestedSubject,
      body: draft.replyBody,
      sendMode: "HUMAN_APPROVED",
    });

    this.draftRepo.updateStatus(draft.draftId, "APPROVED_SENT");
    this.emailRepo.updateStatus(email.emailId, "APPROVED_SENT");

    const piiContext = buildPiiContext(email);
    const scrubbedBody = scrubCustomerPii(draft.replyBody, piiContext);

    const event: LearningEvent = {
      eventId: crypto.randomUUID(),
      emailId: email.emailId,
      draftId: draft.draftId,
      category: draft.category,
      subtype: draft.subtype,
      actionType: "APPROVE_UNCHANGED",
      unchanged: true,
      originalDraftBody: draft.replyBody,
      finalSentBody: draft.replyBody,
      sanitizedOriginalBody: scrubbedBody,
      sanitizedFinalBody: scrubbedBody,
      diffSummary: "Approved unchanged.",
      extractedCorrections: [],
      extractedPreferences: [],
      safetyPassed: draft.safetyPassed,
      kbAbstained,
      actor: input.actor,
      createdAt: new Date().toISOString(),
    };
    this.learningRepo.saveEvent(event);

    const updatedState = this.updateSubtypeStreakOnApproval({
      category: draft.category,
      subtype: draft.subtype,
      safetyPassed: draft.safetyPassed,
      kbAbstained,
      deduplicatedSend: sendReceipt.deduplicated,
    });

    this.auditRepo.record({
      action: "HUMAN_APPROVED_UNCHANGED",
      actor: input.actor,
      emailId: email.emailId,
      subtypeKey: makeSubtypeKey(draft.category, draft.subtype),
      details: {
        draftId: draft.draftId,
        eventId: event.eventId,
        consecutiveUnchangedCount: updatedState.consecutiveUnchangedCount,
        safetyPassed: draft.safetyPassed,
        kbAbstained,
        deduplicatedSend: sendReceipt.deduplicated,
      },
    });

    const updatedDraft = this.draftRepo.getById(draft.draftId);
    return {
      actionType: "APPROVE_UNCHANGED",
      event,
      preferencesAdded: [],
      updatedDraft,
      sendRecord: sendReceipt.sendRecord,
      deduplicatedSend: sendReceipt.deduplicated,
      subtypeStreak: updatedState.consecutiveUnchangedCount,
      learningMechanism: "IN_CONTEXT_RETRIEVAL",
    };
  }

  async editAndSend(input: EditAndSendInput): Promise<LearningActionResult> {
    const email = this.requireEmail(input.emailId);
    const draft = this.requireDraftForEmail(input.draftId, input.emailId);
    if (draft.status !== "PENDING_REVIEW") {
      throw new Error(
        `Draft "${draft.draftId}" is not pending review (status="${draft.status}")`,
      );
    }

    const editedBody = input.editedBody.trim();
    if (!editedBody) {
      throw new Error("Edited reply body must not be empty.");
    }
    if (editedBody === draft.replyBody.trim()) {
      throw new Error(
        "Edited reply body matches original draft unchanged; use approveUnchanged instead.",
      );
    }

    const piiContext = buildPiiContext(email);
    const diff = analyzeReplyDiff(draft.replyBody, editedBody, piiContext);
    const llmExtracted = await this.tryExtractFeedbackWithLlm(
      draft.category,
      draft.subtype,
      scrubCustomerPii(draft.replyBody, piiContext),
      scrubCustomerPii(editedBody, piiContext),
      piiContext,
    );

    const corrections = Array.from(
      new Set([...diff.inferredCorrections, ...llmExtracted.corrections]),
    );
    const preferences = Array.from(
      new Set([...diff.inferredPreferences, ...llmExtracted.preferences]),
    );

    const finalSubject = input.editedSubject?.trim() || draft.suggestedSubject;
    const idempotencyKey =
      input.idempotencyKey ?? `human-edit:${email.emailId}:${draft.draftId}`;

    const sendReceipt = await this.inboxAdapter.sendReply({
      idempotencyKey,
      emailId: email.emailId,
      draftId: draft.draftId,
      recipient: email.senderEmail,
      subject: finalSubject,
      body: editedBody,
      sendMode: "HUMAN_EDITED",
    });

    // Preserve original draft body in drafts table; only update status
    this.draftRepo.updateStatus(draft.draftId, "EDITED_SENT");
    this.emailRepo.updateStatus(email.emailId, "EDITED_SENT");

    const now = new Date().toISOString();
    const kbAbstained = this.didKnowledgeAbstain(email.emailId);
    const event: LearningEvent = {
      eventId: crypto.randomUUID(),
      emailId: email.emailId,
      draftId: draft.draftId,
      category: draft.category,
      subtype: draft.subtype,
      actionType: "EDIT_AND_SEND",
      unchanged: false,
      originalDraftBody: draft.replyBody,
      finalSentBody: editedBody,
      sanitizedOriginalBody: scrubCustomerPii(draft.replyBody, piiContext),
      sanitizedFinalBody: scrubCustomerPii(editedBody, piiContext),
      diffSummary: diff.summary,
      extractedCorrections: corrections,
      extractedPreferences: preferences,
      safetyPassed: draft.safetyPassed,
      kbAbstained,
      actor: input.actor,
      createdAt: now,
    };
    this.learningRepo.saveEvent(event);

    const prefRows: LearningPreference[] = preferences.map((text) => ({
      preferenceId: crypto.randomUUID(),
      category: draft.category,
      subtype: draft.subtype,
      preferenceText: scrubCustomerPii(text, piiContext),
      sourceEventId: event.eventId,
      createdAt: now,
    }));
    this.learningRepo.savePreferences(prefRows);

    const updatedState = this.resetSubtypeStreak({
      category: draft.category,
      subtype: draft.subtype,
      reason: "Streak reset to 0 after human edited generated draft.",
    });

    this.auditRepo.record({
      action: "HUMAN_EDITED_AND_SENT",
      actor: input.actor,
      emailId: email.emailId,
      subtypeKey: makeSubtypeKey(draft.category, draft.subtype),
      details: {
        draftId: draft.draftId,
        eventId: event.eventId,
        diffSummary: diff.summary,
        preferencesCount: prefRows.length,
        consecutiveUnchangedCount: updatedState.consecutiveUnchangedCount,
      },
    });

    const updatedDraft = this.draftRepo.getById(draft.draftId);
    return {
      actionType: "EDIT_AND_SEND",
      event,
      preferencesAdded: prefRows,
      updatedDraft,
      sendRecord: sendReceipt.sendRecord,
      deduplicatedSend: sendReceipt.deduplicated,
      subtypeStreak: updatedState.consecutiveUnchangedCount,
      learningMechanism: "IN_CONTEXT_RETRIEVAL",
    };
  }

  async writeOwnReply(
    input: WriteOwnReplyInput,
  ): Promise<LearningActionResult> {
    const email = this.requireEmail(input.emailId);
    const replyBody = input.replyBody.trim();
    if (!replyBody) {
      throw new Error("Custom reply body must not be empty.");
    }

    const classification = this.classificationRepo.getByEmailId(email.emailId);
    const latestDraft = this.draftRepo.getLatestForEmail(email.emailId);
    const category: EmailCategory =
      classification?.category ?? latestDraft?.category ?? "OTHER";
    const subtype =
      classification?.subtype ?? latestDraft?.subtype ?? "UNCLASSIFIED";

    const piiContext = buildPiiContext(email);
    const deterministic = extractPreferencesFromCustomReply(replyBody, piiContext);
    const llmExtracted = latestDraft
      ? await this.tryExtractFeedbackWithLlm(
          category,
          subtype,
          scrubCustomerPii(latestDraft.replyBody, piiContext),
          scrubCustomerPii(replyBody, piiContext),
          piiContext,
        )
      : { corrections: [], preferences: [] };

    const corrections = Array.from(
      new Set([...deterministic.corrections, ...llmExtracted.corrections]),
    );
    const preferences = Array.from(
      new Set([...deterministic.preferences, ...llmExtracted.preferences]),
    );

    const subject =
      input.subject?.trim() ||
      latestDraft?.suggestedSubject ||
      (/^re:/i.test(email.subject) ? email.subject : `Re: ${email.subject}`);

    const idempotencyKey =
      input.idempotencyKey ??
      `human-custom:${email.emailId}:${latestDraft?.draftId ?? "none"}`;

    const sendReceipt = await this.inboxAdapter.sendReply({
      idempotencyKey,
      emailId: email.emailId,
      draftId: latestDraft?.draftId ?? null,
      recipient: email.senderEmail,
      subject,
      body: replyBody,
      sendMode: "HUMAN_CUSTOM",
    });

    if (latestDraft && latestDraft.status === "PENDING_REVIEW") {
      this.draftRepo.updateStatus(latestDraft.draftId, "SUPERSEDED_BY_CUSTOM");
    }
    this.emailRepo.updateStatus(email.emailId, "CUSTOM_SENT");

    const now = new Date().toISOString();
    const kbAbstained = this.didKnowledgeAbstain(email.emailId);
    const diffSummary = latestDraft
      ? analyzeReplyDiff(latestDraft.replyBody, replyBody, piiContext).summary
      : "Human wrote a custom reply directly without using an AI draft.";

    const event: LearningEvent = {
      eventId: crypto.randomUUID(),
      emailId: email.emailId,
      draftId: latestDraft?.draftId ?? null,
      category,
      subtype,
      actionType: "WRITE_OWN_REPLY",
      unchanged: false,
      originalDraftBody: latestDraft?.replyBody ?? null,
      finalSentBody: replyBody,
      sanitizedOriginalBody: latestDraft
        ? scrubCustomerPii(latestDraft.replyBody, piiContext)
        : null,
      sanitizedFinalBody: scrubCustomerPii(replyBody, piiContext),
      diffSummary,
      extractedCorrections: corrections,
      extractedPreferences: preferences,
      safetyPassed: latestDraft?.safetyPassed ?? true,
      kbAbstained,
      actor: input.actor,
      createdAt: now,
    };
    this.learningRepo.saveEvent(event);

    const prefRows: LearningPreference[] = preferences.map((text) => ({
      preferenceId: crypto.randomUUID(),
      category,
      subtype,
      preferenceText: scrubCustomerPii(text, piiContext),
      sourceEventId: event.eventId,
      createdAt: now,
    }));
    this.learningRepo.savePreferences(prefRows);

    const updatedState = this.resetSubtypeStreak({
      category,
      subtype,
      reason: "Streak reset to 0 after human wrote an independent reply.",
    });

    this.auditRepo.record({
      action: "HUMAN_WROTE_CUSTOM_REPLY",
      actor: input.actor,
      emailId: email.emailId,
      subtypeKey: makeSubtypeKey(category, subtype),
      details: {
        supersededDraftId: latestDraft?.draftId ?? null,
        eventId: event.eventId,
        preferencesCount: prefRows.length,
        consecutiveUnchangedCount: updatedState.consecutiveUnchangedCount,
      },
    });

    const updatedDraft = latestDraft
      ? this.draftRepo.getById(latestDraft.draftId)
      : null;

    return {
      actionType: "WRITE_OWN_REPLY",
      event,
      preferencesAdded: prefRows,
      updatedDraft,
      sendRecord: sendReceipt.sendRecord,
      deduplicatedSend: sendReceipt.deduplicated,
      subtypeStreak: updatedState.consecutiveUnchangedCount,
      learningMechanism: "IN_CONTEXT_RETRIEVAL",
    };
  }

  getMetrics(): LearningMetricsSummary {
    const events = this.learningRepo.listAllEvents();
    const states = this.automationRepo.listAllSubtypeStates();

    let unchangedApprovals = 0;
    let unsafeOrFallbackApprovals = 0;
    let editedDrafts = 0;
    let humanWrittenReplies = 0;
    const uniquePrefs = new Set<string>();

    for (const ev of events) {
      if (ev.actionType === "APPROVE_UNCHANGED") {
        const draft = ev.draftId ? this.draftRepo.getById(ev.draftId) : null;
        const isFallback =
          ev.subtype === "CLASSIFICATION_FAILED" ||
          Boolean(draft?.modelName.startsWith("none:"));
        if (ev.safetyPassed && !isFallback) {
          unchangedApprovals += 1;
        } else {
          unsafeOrFallbackApprovals += 1;
        }
      } else if (ev.actionType === "EDIT_AND_SEND") {
        editedDrafts += 1;
      } else {
        humanWrittenReplies += 1;
      }
      for (const pref of ev.extractedPreferences) {
        uniquePrefs.add(`${ev.category}/${ev.subtype}:${pref}`);
      }
    }

    const total = events.length;
    const aiRateDenominator =
      unchangedApprovals + editedDrafts + humanWrittenReplies;
    return {
      totalLearningEvents: total,
      unchangedApprovals,
      unsafeOrFallbackApprovals,
      editedDrafts,
      humanWrittenReplies,
      storedPreferencesCount: uniquePrefs.size,
      acceptanceRate:
        aiRateDenominator === 0
          ? 0
          : Number((unchangedApprovals / aiRateDenominator).toFixed(4)),
      learningMechanism: "IN_CONTEXT_RETRIEVAL",
      subtypeStreaks: states.map((s) => ({
        category: s.category,
        subtype: s.subtype,
        consecutiveUnchangedCount: s.consecutiveUnchangedCount,
      })),
    };
  }

  private requireEmail(emailId: string): CustomerEmail {
    const email = this.emailRepo.getById(emailId);
    if (!email) {
      throw new Error(`Email "${emailId}" not found.`);
    }
    return email;
  }

  private requireDraftForEmail(draftId: string, emailId: string): DraftRecord {
    const draft = this.draftRepo.getById(draftId);
    if (!draft || draft.emailId !== emailId) {
      throw new Error(`Draft "${draftId}" not found for email "${emailId}".`);
    }
    return draft;
  }

  private didKnowledgeAbstain(emailId: string): boolean {
    const lookups = this.lookupRepo.listByEmailId(emailId);
    return lookups.some(
      (l) =>
        l.status !== "SKIPPED" &&
        (l.abstained ||
          l.status === "ABSTAINED" ||
          l.status === "UNAVAILABLE" ||
          l.status === "INVALID_RESPONSE"),
    );
  }

  private updateSubtypeStreakOnApproval(params: {
    category: EmailCategory;
    subtype: string;
    safetyPassed: boolean;
    kbAbstained: boolean;
    deduplicatedSend: boolean;
  }): SubtypeAutomationState {
    const existing = this.automationRepo.getSubtypeState(
      params.category,
      params.subtype,
    );
    const currentCount = existing?.consecutiveUnchangedCount ?? 0;

    if (params.deduplicatedSend && existing) {
      return existing;
    }

    // Unsafe or KB-abstained drafts never advance an unchanged streak
    const nextCount =
      params.safetyPassed && !params.kbAbstained ? currentCount + 1 : currentCount;
    const reason =
      params.safetyPassed && !params.kbAbstained
        ? `Incremented unchanged streak to ${nextCount} (auto-send disabled in Stage 5).`
        : "Unchanged approval recorded, but streak did not increment due to safety check or KB abstention.";

    return this.automationRepo.upsertSubtypeState({
      category: params.category,
      subtype: params.subtype,
      consecutiveUnchangedCount: nextCount,
      eligibleForAutoSend: false,
      autoSendEnabled: false,
      revokedByHuman: existing?.revokedByHuman ?? false,
      lastStatusReason: reason,
      lastUpdatedAt: new Date().toISOString(),
    });
  }

  private resetSubtypeStreak(params: {
    category: EmailCategory;
    subtype: string;
    reason: string;
  }): SubtypeAutomationState {
    const existing = this.automationRepo.getSubtypeState(
      params.category,
      params.subtype,
    );
    return this.automationRepo.upsertSubtypeState({
      category: params.category,
      subtype: params.subtype,
      consecutiveUnchangedCount: 0,
      eligibleForAutoSend: false,
      autoSendEnabled: false,
      revokedByHuman: existing?.revokedByHuman ?? false,
      lastStatusReason: params.reason,
      lastUpdatedAt: new Date().toISOString(),
    });
  }

  private async tryExtractFeedbackWithLlm(
    category: EmailCategory,
    subtype: string,
    scrubbedOriginal: string,
    scrubbedFinal: string,
    piiContext: PiiScrubContext,
  ): Promise<{ corrections: string[]; preferences: string[] }> {
    if (!this.llmClient) {
      return { corrections: [], preferences: [] };
    }

    try {
      const response = await this.llmClient.generateText({
        systemPrompt: [
          "Extract concise, reusable, PII-free writing corrections and company-tone preferences from a human edit.",
          "Do NOT include customer names, emails, invoice numbers, or personal details.",
          'Respond ONLY with JSON: { "corrections": string[], "preferences": string[] }',
        ].join("\n"),
        userPrompt: [
          `Category/Subtype: ${category}/${subtype}`,
          `Original Draft:\n${scrubbedOriginal}`,
          `Final Human Reply:\n${scrubbedFinal}`,
        ].join("\n\n"),
        maxTokens: 400,
        temperature: 0,
      });

      const cleaned = response.text
        .trim()
        .replace(/^```(?:json)?\s*|\s*```$/gi, "");
      const parsed = ExtractedFeedbackSchema.safeParse(JSON.parse(cleaned));
      if (!parsed.success) {
        return { corrections: [], preferences: [] };
      }

      return {
        corrections: parsed.data.corrections.map((c) =>
          scrubCustomerPii(c, piiContext),
        ),
        preferences: parsed.data.preferences.map((p) =>
          scrubCustomerPii(p, piiContext),
        ),
      };
    } catch (err) {
      this.logger?.warn("LLM feedback extraction failed; using deterministic diff", {
        error: err instanceof Error ? err.message : String(err),
      });
      return { corrections: [], preferences: [] };
    }
  }
}
