import crypto from "node:crypto";
import type { DatabaseSync } from "node:sqlite";
import {
  AttachmentMetadataSchema,
  type AuditLogEntry,
  type ClassificationResult,
  ClassificationResultSchema,
  type CustomerEmail,
  CustomerEmailSchema,
  type DraftRecord,
  DraftRecordSchema,
  type DraftStatus,
  type EmailCategory,
  type EmailProcessingStatus,
  KnowledgeCitationSchema,
  type KnowledgeLookupResult,
  KnowledgeLookupResultSchema,
  type LearningEvent,
  LearningEventSchema,
  type LearningPreference,
  LearningPreferenceSchema,
  type OutboundSendRecord,
  OutboundSendRecordSchema,
  type SubtypeAutomationState,
  SubtypeAutomationStateSchema,
  ThreadMessageSchema,
} from "../models/index.js";

function asString(value: unknown, field: string): string {
  if (typeof value !== "string") {
    throw new Error(`Expected string for ${field}`);
  }
  return value;
}

function asNullableString(value: unknown): string | null {
  if (value === null || value === undefined) {
    return null;
  }
  return typeof value === "string" ? value : String(value);
}

function asNumber(value: unknown, field: string): number {
  if (typeof value !== "number") {
    throw new Error(`Expected number for ${field}`);
  }
  return value;
}

function asBool(value: unknown): boolean {
  return value === 1 || value === true;
}

export interface EmailFilter {
  status?: EmailProcessingStatus;
  category?: EmailCategory;
  search?: string;
}

export class EmailRepository {
  constructor(private readonly db: DatabaseSync) {}

  upsert(email: CustomerEmail): CustomerEmail {
    const validated = CustomerEmailSchema.parse(email);
    const now = new Date().toISOString();
    this.db
      .prepare(
        `INSERT INTO emails (
          email_id, sender_name, sender_email, recipient, subject, body,
          received_at, thread_id, previous_messages_json, attachments_json,
          processing_status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(email_id) DO UPDATE SET
          sender_name = excluded.sender_name,
          sender_email = excluded.sender_email,
          recipient = excluded.recipient,
          subject = excluded.subject,
          body = excluded.body,
          received_at = excluded.received_at,
          thread_id = excluded.thread_id,
          previous_messages_json = excluded.previous_messages_json,
          attachments_json = excluded.attachments_json,
          processing_status = excluded.processing_status,
          updated_at = excluded.updated_at`,
      )
      .run(
        validated.emailId,
        validated.senderName,
        validated.senderEmail,
        validated.recipient,
        validated.subject,
        validated.body,
        validated.receivedAt,
        validated.threadId,
        JSON.stringify(validated.previousMessages),
        JSON.stringify(validated.attachments),
        validated.processingStatus,
        now,
        now,
      );
    return validated;
  }

  getById(emailId: string): CustomerEmail | null {
    const row = this.db
      .prepare("SELECT * FROM emails WHERE email_id = ?")
      .get(emailId) as Record<string, unknown> | undefined;
    return row ? this.mapRow(row) : null;
  }

  list(filter: EmailFilter = {}): CustomerEmail[] {
    const conditions: string[] = [];
    const params: Array<string> = [];

    let sql = `
      SELECT e.* FROM emails e
      LEFT JOIN classifications c ON c.email_id = e.email_id
    `;

    if (filter.status) {
      conditions.push("e.processing_status = ?");
      params.push(filter.status);
    }
    if (filter.category) {
      conditions.push("c.category = ?");
      params.push(filter.category);
    }
    if (filter.search && filter.search.trim().length > 0) {
      const term = `%${filter.search.trim().toLowerCase()}%`;
      conditions.push(
        "(LOWER(e.subject) LIKE ? OR LOWER(e.sender_name) LIKE ? OR LOWER(e.sender_email) LIKE ? OR LOWER(e.body) LIKE ?)",
      );
      params.push(term, term, term, term);
    }

    if (conditions.length > 0) {
      sql += ` WHERE ${conditions.join(" AND ")}`;
    }
    sql += " ORDER BY e.received_at DESC";

    const rows = this.db.prepare(sql).all(...params) as Array<Record<string, unknown>>;
    return rows.map((r) => this.mapRow(r));
  }

  updateStatus(emailId: string, status: EmailProcessingStatus): void {
    this.db
      .prepare(
        "UPDATE emails SET processing_status = ?, updated_at = ? WHERE email_id = ?",
      )
      .run(status, new Date().toISOString(), emailId);
  }

  private mapRow(row: Record<string, unknown>): CustomerEmail {
    return CustomerEmailSchema.parse({
      emailId: asString(row["email_id"], "email_id"),
      senderName: asString(row["sender_name"], "sender_name"),
      senderEmail: asString(row["sender_email"], "sender_email"),
      recipient: asString(row["recipient"], "recipient"),
      subject: asString(row["subject"], "subject"),
      body: asString(row["body"], "body"),
      receivedAt: asString(row["received_at"], "received_at"),
      threadId: asString(row["thread_id"], "thread_id"),
      previousMessages: ThreadMessageSchema.array().parse(
        JSON.parse(asString(row["previous_messages_json"], "previous_messages_json")),
      ),
      attachments: AttachmentMetadataSchema.array().parse(
        JSON.parse(asString(row["attachments_json"], "attachments_json")),
      ),
      processingStatus: asString(row["processing_status"], "processing_status"),
    });
  }
}

export class ClassificationRepository {
  constructor(private readonly db: DatabaseSync) {}

  save(classification: ClassificationResult): ClassificationResult {
    const validated = ClassificationResultSchema.parse(classification);
    this.db
      .prepare(
        `INSERT INTO classifications (
          email_id, category, subtype, short_summary, customer_intent,
          urgency, sentiment, important_details_json, requires_previous_context,
          requires_human_review, confidence, knowledge_questions_json,
          prompt_injection_detected, model_name, classified_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(email_id) DO UPDATE SET
          category = excluded.category,
          subtype = excluded.subtype,
          short_summary = excluded.short_summary,
          customer_intent = excluded.customer_intent,
          urgency = excluded.urgency,
          sentiment = excluded.sentiment,
          important_details_json = excluded.important_details_json,
          requires_previous_context = excluded.requires_previous_context,
          requires_human_review = excluded.requires_human_review,
          confidence = excluded.confidence,
          knowledge_questions_json = excluded.knowledge_questions_json,
          prompt_injection_detected = excluded.prompt_injection_detected,
          model_name = excluded.model_name,
          classified_at = excluded.classified_at`,
      )
      .run(
        validated.emailId,
        validated.category,
        validated.subtype,
        validated.shortSummary,
        validated.customerIntent,
        validated.urgency,
        validated.sentiment,
        JSON.stringify(validated.importantExtractedDetails),
        validated.requiresPreviousContext ? 1 : 0,
        validated.requiresHumanReview ? 1 : 0,
        validated.confidence,
        JSON.stringify(validated.knowledgeQuestions),
        validated.promptInjectionDetected ? 1 : 0,
        validated.modelName,
        validated.classifiedAt,
      );
    return validated;
  }

  getByEmailId(emailId: string): ClassificationResult | null {
    const row = this.db
      .prepare("SELECT * FROM classifications WHERE email_id = ?")
      .get(emailId) as Record<string, unknown> | undefined;
    if (!row) {
      return null;
    }
    return ClassificationResultSchema.parse({
      emailId: asString(row["email_id"], "email_id"),
      category: asString(row["category"], "category"),
      subtype: asString(row["subtype"], "subtype"),
      shortSummary: asString(row["short_summary"], "short_summary"),
      customerIntent: asString(row["customer_intent"], "customer_intent"),
      urgency: asString(row["urgency"], "urgency"),
      sentiment: asString(row["sentiment"], "sentiment"),
      importantExtractedDetails: JSON.parse(
        asString(row["important_details_json"], "important_details_json"),
      ),
      requiresPreviousContext: asBool(row["requires_previous_context"]),
      requiresHumanReview: asBool(row["requires_human_review"]),
      confidence: asNumber(row["confidence"], "confidence"),
      knowledgeQuestions: JSON.parse(
        asString(row["knowledge_questions_json"], "knowledge_questions_json"),
      ),
      promptInjectionDetected: asBool(row["prompt_injection_detected"]),
      modelName: asString(row["model_name"], "model_name"),
      classifiedAt: asString(row["classified_at"], "classified_at"),
    });
  }
}

export class KnowledgeLookupRepository {
  constructor(private readonly db: DatabaseSync) {}

  save(lookup: KnowledgeLookupResult): KnowledgeLookupResult {
    const validated = KnowledgeLookupResultSchema.parse(lookup);
    this.db
      .prepare(
        `INSERT INTO kb_lookups (
          lookup_id, email_id, question, status, answer, abstained,
          abstention_reason, answer_confidence, best_distance, retrieved_chunks,
          citations_json, error_message, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      )
      .run(
        validated.lookupId,
        validated.emailId,
        validated.question,
        validated.status,
        validated.answer,
        validated.abstained ? 1 : 0,
        validated.abstentionReason,
        validated.answerConfidence,
        validated.bestDistance,
        validated.retrievedChunks,
        JSON.stringify(validated.citations),
        validated.errorMessage ?? null,
        validated.createdAt,
      );
    return validated;
  }

  listByEmailId(emailId: string): KnowledgeLookupResult[] {
    const rows = this.db
      .prepare("SELECT * FROM kb_lookups WHERE email_id = ? ORDER BY created_at DESC")
      .all(emailId) as Array<Record<string, unknown>>;
    return rows.map((row) =>
      KnowledgeLookupResultSchema.parse({
        lookupId: asString(row["lookup_id"], "lookup_id"),
        emailId: asString(row["email_id"], "email_id"),
        question: asString(row["question"], "question"),
        status: asString(row["status"], "status"),
        answer: asNullableString(row["answer"]),
        abstained: asBool(row["abstained"]),
        abstentionReason: asNullableString(row["abstention_reason"]),
        answerConfidence: asNullableString(row["answer_confidence"]),
        bestDistance:
          row["best_distance"] === null || row["best_distance"] === undefined
            ? null
            : asNumber(row["best_distance"], "best_distance"),
        retrievedChunks: asNumber(row["retrieved_chunks"], "retrieved_chunks"),
        citations: KnowledgeCitationSchema.array().parse(
          JSON.parse(asString(row["citations_json"], "citations_json")),
        ),
        errorMessage: asNullableString(row["error_message"]),
        createdAt: asString(row["created_at"], "created_at"),
      }),
    );
  }
}

export class DraftRepository {
  constructor(private readonly db: DatabaseSync) {}

  save(draft: DraftRecord): DraftRecord {
    const validated = DraftRecordSchema.parse(draft);
    this.db
      .prepare(
        `INSERT INTO drafts (
          draft_id, email_id, category, subtype, reply_type, suggested_subject,
          reply_body, citations_json, reasoning_summary, requires_human_review,
          human_review_reasons_json, safety_passed, model_name, created_at, status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      )
      .run(
        validated.draftId,
        validated.emailId,
        validated.category,
        validated.subtype,
        validated.replyType,
        validated.suggestedSubject,
        validated.replyBody,
        JSON.stringify(validated.citations),
        validated.reasoningSummary,
        validated.requiresHumanReview ? 1 : 0,
        JSON.stringify(validated.humanReviewReasons),
        validated.safetyPassed ? 1 : 0,
        validated.modelName,
        validated.createdAt,
        validated.status,
      );
    return validated;
  }

  getById(draftId: string): DraftRecord | null {
    const row = this.db
      .prepare("SELECT * FROM drafts WHERE draft_id = ?")
      .get(draftId) as Record<string, unknown> | undefined;
    return row ? this.mapRow(row) : null;
  }

  getLatestForEmail(emailId: string): DraftRecord | null {
    const row = this.db
      .prepare(
        "SELECT * FROM drafts WHERE email_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
      )
      .get(emailId) as Record<string, unknown> | undefined;
    return row ? this.mapRow(row) : null;
  }

  listForEmail(emailId: string): DraftRecord[] {
    const rows = this.db
      .prepare("SELECT * FROM drafts WHERE email_id = ? ORDER BY created_at DESC, rowid DESC")
      .all(emailId) as Array<Record<string, unknown>>;
    return rows.map((r) => this.mapRow(r));
  }

  updateStatus(draftId: string, status: DraftStatus): void {
    this.db
      .prepare("UPDATE drafts SET status = ? WHERE draft_id = ?")
      .run(status, draftId);
  }

  private mapRow(row: Record<string, unknown>): DraftRecord {
    return DraftRecordSchema.parse({
      draftId: asString(row["draft_id"], "draft_id"),
      emailId: asString(row["email_id"], "email_id"),
      category: asString(row["category"], "category"),
      subtype: asString(row["subtype"], "subtype"),
      replyType: asString(row["reply_type"], "reply_type"),
      suggestedSubject: asString(row["suggested_subject"], "suggested_subject"),
      replyBody: asString(row["reply_body"], "reply_body"),
      citations: KnowledgeCitationSchema.array().parse(
        JSON.parse(asString(row["citations_json"], "citations_json")),
      ),
      reasoningSummary: asString(row["reasoning_summary"], "reasoning_summary"),
      requiresHumanReview: asBool(row["requires_human_review"]),
      humanReviewReasons: JSON.parse(
        asString(row["human_review_reasons_json"], "human_review_reasons_json"),
      ),
      safetyPassed: asBool(row["safety_passed"]),
      modelName: asString(row["model_name"], "model_name"),
      createdAt: asString(row["created_at"], "created_at"),
      status: asString(row["status"], "status"),
    });
  }
}

export class LearningRepository {
  constructor(private readonly db: DatabaseSync) {}

  saveEvent(event: LearningEvent): LearningEvent {
    const validated = LearningEventSchema.parse(event);
    this.db
      .prepare(
        `INSERT INTO learning_events (
          event_id, email_id, draft_id, category, subtype, action_type,
          unchanged, original_draft_body, final_sent_body, sanitized_original_body,
          sanitized_final_body, diff_summary, extracted_corrections_json,
          extracted_preferences_json, safety_passed, kb_abstained, actor, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      )
      .run(
        validated.eventId,
        validated.emailId,
        validated.draftId,
        validated.category,
        validated.subtype,
        validated.actionType,
        validated.unchanged ? 1 : 0,
        validated.originalDraftBody,
        validated.finalSentBody,
        validated.sanitizedOriginalBody,
        validated.sanitizedFinalBody,
        validated.diffSummary,
        JSON.stringify(validated.extractedCorrections),
        JSON.stringify(validated.extractedPreferences),
        validated.safetyPassed ? 1 : 0,
        validated.kbAbstained ? 1 : 0,
        validated.actor,
        validated.createdAt,
      );
    return validated;
  }

  savePreferences(preferences: readonly LearningPreference[]): void {
    const stmt = this.db.prepare(
      `INSERT INTO learning_preferences (
        preference_id, category, subtype, preference_text, source_event_id, created_at
      ) VALUES (?, ?, ?, ?, ?, ?)`,
    );
    for (const pref of preferences) {
      const validated = LearningPreferenceSchema.parse(pref);
      stmt.run(
        validated.preferenceId,
        validated.category,
        validated.subtype,
        validated.preferenceText,
        validated.sourceEventId,
        validated.createdAt,
      );
    }
  }

  listEventsBySubtype(
    category: EmailCategory,
    subtype: string,
    limit = 20,
  ): LearningEvent[] {
    const rows = this.db
      .prepare(
        `SELECT * FROM learning_events
         WHERE category = ? AND subtype = ?
         ORDER BY created_at DESC, rowid DESC
         LIMIT ?`,
      )
      .all(category, subtype, limit) as Array<Record<string, unknown>>;
    return rows.map((r) => this.mapEventRow(r));
  }

  listAllEvents(): LearningEvent[] {
    const rows = this.db
      .prepare("SELECT * FROM learning_events ORDER BY created_at DESC, rowid DESC")
      .all() as Array<Record<string, unknown>>;
    return rows.map((r) => this.mapEventRow(r));
  }

  listPreferencesBySubtype(
    category: EmailCategory,
    subtype: string,
    limit = 15,
  ): LearningPreference[] {
    const rows = this.db
      .prepare(
        `SELECT * FROM learning_preferences
         WHERE category = ? AND subtype = ?
         ORDER BY created_at DESC
         LIMIT ?`,
      )
      .all(category, subtype, limit) as Array<Record<string, unknown>>;
    return rows.map((row) =>
      LearningPreferenceSchema.parse({
        preferenceId: asString(row["preference_id"], "preference_id"),
        category: asString(row["category"], "category"),
        subtype: asString(row["subtype"], "subtype"),
        preferenceText: asString(row["preference_text"], "preference_text"),
        sourceEventId: asString(row["source_event_id"], "source_event_id"),
        createdAt: asString(row["created_at"], "created_at"),
      }),
    );
  }

  private mapEventRow(row: Record<string, unknown>): LearningEvent {
    return LearningEventSchema.parse({
      eventId: asString(row["event_id"], "event_id"),
      emailId: asString(row["email_id"], "email_id"),
      draftId: asNullableString(row["draft_id"]),
      category: asString(row["category"], "category"),
      subtype: asString(row["subtype"], "subtype"),
      actionType: asString(row["action_type"], "action_type"),
      unchanged: asBool(row["unchanged"]),
      originalDraftBody: asNullableString(row["original_draft_body"]),
      finalSentBody: asString(row["final_sent_body"], "final_sent_body"),
      sanitizedOriginalBody: asNullableString(row["sanitized_original_body"]),
      sanitizedFinalBody: asString(
        row["sanitized_final_body"],
        "sanitized_final_body",
      ),
      diffSummary: asNullableString(row["diff_summary"]),
      extractedCorrections: JSON.parse(
        asString(row["extracted_corrections_json"], "extracted_corrections_json"),
      ),
      extractedPreferences: JSON.parse(
        asString(row["extracted_preferences_json"], "extracted_preferences_json"),
      ),
      safetyPassed: asBool(row["safety_passed"]),
      kbAbstained: asBool(row["kb_abstained"]),
      actor: asString(row["actor"], "actor"),
      createdAt: asString(row["created_at"], "created_at"),
    });
  }
}

export interface GlobalAutomationSettings {
  autoSendEnabled: boolean;
  globalKillSwitch: boolean;
  updatedAt: string;
  updatedBy: string;
  reason: string;
}

export class AutomationRepository {
  constructor(private readonly db: DatabaseSync) {}

  getGlobalSettings(): GlobalAutomationSettings {
    const row = this.db
      .prepare("SELECT * FROM global_automation_settings WHERE id = 1")
      .get() as Record<string, unknown> | undefined;
    if (!row) {
      throw new Error("Global automation settings row missing");
    }
    return {
      autoSendEnabled: asBool(row["auto_send_enabled"]),
      globalKillSwitch: asBool(row["global_kill_switch"]),
      updatedAt: asString(row["updated_at"], "updated_at"),
      updatedBy: asString(row["updated_by"], "updated_by"),
      reason: asString(row["reason"], "reason"),
    };
  }

  updateGlobalSettings(settings: {
    autoSendEnabled: boolean;
    globalKillSwitch: boolean;
    updatedBy: string;
    reason: string;
  }): GlobalAutomationSettings {
    const now = new Date().toISOString();
    this.db
      .prepare(
        `UPDATE global_automation_settings
         SET auto_send_enabled = ?, global_kill_switch = ?, updated_at = ?, updated_by = ?, reason = ?
         WHERE id = 1`,
      )
      .run(
        settings.autoSendEnabled ? 1 : 0,
        settings.globalKillSwitch ? 1 : 0,
        now,
        settings.updatedBy,
        settings.reason,
      );
    return this.getGlobalSettings();
  }

  getSubtypeState(
    category: EmailCategory,
    subtype: string,
  ): SubtypeAutomationState | null {
    const row = this.db
      .prepare(
        "SELECT * FROM subtype_automation_state WHERE category = ? AND subtype = ?",
      )
      .get(category, subtype) as Record<string, unknown> | undefined;
    return row ? this.mapSubtypeRow(row) : null;
  }

  upsertSubtypeState(state: SubtypeAutomationState): SubtypeAutomationState {
    const validated = SubtypeAutomationStateSchema.parse(state);
    this.db
      .prepare(
        `INSERT INTO subtype_automation_state (
          category, subtype, consecutive_unchanged_count, eligible_for_auto_send,
          auto_send_enabled, revoked_by_human, last_status_reason, last_updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(category, subtype) DO UPDATE SET
          consecutive_unchanged_count = excluded.consecutive_unchanged_count,
          eligible_for_auto_send = excluded.eligible_for_auto_send,
          auto_send_enabled = excluded.auto_send_enabled,
          revoked_by_human = excluded.revoked_by_human,
          last_status_reason = excluded.last_status_reason,
          last_updated_at = excluded.last_updated_at`,
      )
      .run(
        validated.category,
        validated.subtype,
        validated.consecutiveUnchangedCount,
        validated.eligibleForAutoSend ? 1 : 0,
        validated.autoSendEnabled ? 1 : 0,
        validated.revokedByHuman ? 1 : 0,
        validated.lastStatusReason,
        validated.lastUpdatedAt,
      );
    return validated;
  }

  listAllSubtypeStates(): SubtypeAutomationState[] {
    const rows = this.db
      .prepare(
        "SELECT * FROM subtype_automation_state ORDER BY category ASC, subtype ASC",
      )
      .all() as Array<Record<string, unknown>>;
    return rows.map((r) => this.mapSubtypeRow(r));
  }

  private mapSubtypeRow(row: Record<string, unknown>): SubtypeAutomationState {
    return SubtypeAutomationStateSchema.parse({
      category: asString(row["category"], "category"),
      subtype: asString(row["subtype"], "subtype"),
      consecutiveUnchangedCount: asNumber(
        row["consecutive_unchanged_count"],
        "consecutive_unchanged_count",
      ),
      eligibleForAutoSend: asBool(row["eligible_for_auto_send"]),
      autoSendEnabled: asBool(row["auto_send_enabled"]),
      revokedByHuman: asBool(row["revoked_by_human"]),
      lastStatusReason: asString(row["last_status_reason"], "last_status_reason"),
      lastUpdatedAt: asString(row["last_updated_at"], "last_updated_at"),
    });
  }
}

export class DuplicateSendError extends Error {
  constructor(idempotencyKey: string) {
    super(`Duplicate outbound send blocked for idempotencyKey="${idempotencyKey}"`);
    this.name = "DuplicateSendError";
  }
}

export class OutboundSendRepository {
  constructor(private readonly db: DatabaseSync) {}

  getByIdempotencyKey(idempotencyKey: string): OutboundSendRecord | null {
    const row = this.db
      .prepare("SELECT * FROM outbound_sends WHERE idempotency_key = ?")
      .get(idempotencyKey) as Record<string, unknown> | undefined;
    return row ? this.mapRow(row) : null;
  }

  recordSend(record: OutboundSendRecord): OutboundSendRecord {
    const validated = OutboundSendRecordSchema.parse(record);
    try {
      this.db
        .prepare(
          `INSERT INTO outbound_sends (
            send_id, idempotency_key, email_id, draft_id, recipient,
            subject, body, send_mode, simulated_only, sent_at
          ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
        )
        .run(
          validated.sendId,
          validated.idempotencyKey,
          validated.emailId,
          validated.draftId,
          validated.recipient,
          validated.subject,
          validated.body,
          validated.sendMode,
          validated.simulatedOnly ? 1 : 0,
          validated.sentAt,
        );
    } catch (err) {
      if (
        err instanceof Error &&
        err.message.toLowerCase().includes("unique constraint failed")
      ) {
        throw new DuplicateSendError(validated.idempotencyKey);
      }
      throw err;
    }
    return validated;
  }

  listByEmailId(emailId: string): OutboundSendRecord[] {
    const rows = this.db
      .prepare("SELECT * FROM outbound_sends WHERE email_id = ? ORDER BY sent_at DESC")
      .all(emailId) as Array<Record<string, unknown>>;
    return rows.map((r) => this.mapRow(r));
  }

  private mapRow(row: Record<string, unknown>): OutboundSendRecord {
    return OutboundSendRecordSchema.parse({
      sendId: asString(row["send_id"], "send_id"),
      idempotencyKey: asString(row["idempotency_key"], "idempotency_key"),
      emailId: asString(row["email_id"], "email_id"),
      draftId: asNullableString(row["draft_id"]),
      recipient: asString(row["recipient"], "recipient"),
      subject: asString(row["subject"], "subject"),
      body: asString(row["body"], "body"),
      sendMode: asString(row["send_mode"], "send_mode"),
      simulatedOnly: true,
      sentAt: asString(row["sent_at"], "sent_at"),
    });
  }
}

export class AuditLogRepository {
  constructor(private readonly db: DatabaseSync) {}

  record(input: {
    action: string;
    actor: string;
    emailId?: string | null;
    subtypeKey?: string | null;
    details?: Record<string, unknown>;
  }): AuditLogEntry {
    const entry: AuditLogEntry = {
      auditId: crypto.randomUUID(),
      action: input.action,
      actor: input.actor,
      emailId: input.emailId ?? null,
      subtypeKey: input.subtypeKey ?? null,
      details: input.details ?? {},
      createdAt: new Date().toISOString(),
    };
    this.db
      .prepare(
        `INSERT INTO audit_logs (
          audit_id, action, actor, email_id, subtype_key, details_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)`,
      )
      .run(
        entry.auditId,
        entry.action,
        entry.actor,
        entry.emailId,
        entry.subtypeKey,
        JSON.stringify(entry.details),
        entry.createdAt,
      );
    return entry;
  }

  listRecent(limit = 50): AuditLogEntry[] {
    const rows = this.db
      .prepare("SELECT * FROM audit_logs ORDER BY created_at DESC, rowid DESC LIMIT ?")
      .all(limit) as Array<Record<string, unknown>>;
    return rows.map((row) => ({
      auditId: asString(row["audit_id"], "audit_id"),
      action: asString(row["action"], "action"),
      actor: asString(row["actor"], "actor"),
      emailId: asNullableString(row["email_id"]),
      subtypeKey: asNullableString(row["subtype_key"]),
      details: JSON.parse(asString(row["details_json"], "details_json")) as Record<
        string,
        unknown
      >,
      createdAt: asString(row["created_at"], "created_at"),
    }));
  }
}

export interface QualitySignalRow {
  signalId: string;
  category: EmailCategory;
  subtype: string;
  emailId: string | null;
  draftId: string | null;
  signalType:
    | "POST_AUTO_SEND_CORRECTION"
    | "CUSTOMER_COMPLAINT_ON_AUTO_REPLY"
    | "KB_ABSTENTION_OR_UNAVAILABLE"
    | "INVALID_OR_MISSING_CITATIONS"
    | "SAFETY_VIOLATION"
    | "HUMAN_EDIT_FEEDBACK";
  severity: "WARNING" | "CRITICAL";
  hardRevoke: boolean;
  details: string;
  actor: string;
  createdAt: string;
}

export class QualitySignalRepository {
  constructor(private readonly db: DatabaseSync) {}

  save(signal: QualitySignalRow): QualitySignalRow {
    this.db
      .prepare(
        `INSERT INTO quality_signals (
          signal_id, category, subtype, email_id, draft_id, signal_type,
          severity, hard_revoke, details, actor, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      )
      .run(
        signal.signalId,
        signal.category,
        signal.subtype,
        signal.emailId,
        signal.draftId,
        signal.signalType,
        signal.severity,
        signal.hardRevoke ? 1 : 0,
        signal.details,
        signal.actor,
        signal.createdAt,
      );
    return signal;
  }

  listBySubtype(
    category: EmailCategory,
    subtype: string,
    limit = 30,
  ): QualitySignalRow[] {
    const rows = this.db
      .prepare(
        `SELECT * FROM quality_signals
         WHERE category = ? AND subtype = ?
         ORDER BY created_at DESC, rowid DESC
         LIMIT ?`,
      )
      .all(category, subtype, limit) as Array<Record<string, unknown>>;
    return rows.map((row) => ({
      signalId: asString(row["signal_id"], "signal_id"),
      category: asString(row["category"], "category") as EmailCategory,
      subtype: asString(row["subtype"], "subtype"),
      emailId: asNullableString(row["email_id"]),
      draftId: asNullableString(row["draft_id"]),
      signalType: asString(
        row["signal_type"],
        "signal_type",
      ) as QualitySignalRow["signalType"],
      severity: asString(row["severity"], "severity") as "WARNING" | "CRITICAL",
      hardRevoke: asBool(row["hard_revoke"]),
      details: asString(row["details"], "details"),
      actor: asString(row["actor"], "actor"),
      createdAt: asString(row["created_at"], "created_at"),
    }));
  }
}
