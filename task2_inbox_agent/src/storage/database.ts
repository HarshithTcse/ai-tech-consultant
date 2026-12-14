import fs from "node:fs";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";

export interface DatabaseHandle {
  db: DatabaseSync;
  close(): void;
}

const MIGRATIONS: ReadonlyArray<{ version: number; sql: string }> = [
  {
    version: 1,
    sql: `
      CREATE TABLE IF NOT EXISTS schema_migrations (
        version INTEGER PRIMARY KEY,
        applied_at TEXT NOT NULL
      );

      CREATE TABLE IF NOT EXISTS emails (
        email_id TEXT PRIMARY KEY,
        sender_name TEXT NOT NULL,
        sender_email TEXT NOT NULL,
        recipient TEXT NOT NULL,
        subject TEXT NOT NULL,
        body TEXT NOT NULL,
        received_at TEXT NOT NULL,
        thread_id TEXT NOT NULL,
        previous_messages_json TEXT NOT NULL,
        attachments_json TEXT NOT NULL,
        processing_status TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
      );
      CREATE INDEX IF NOT EXISTS idx_emails_status ON emails(processing_status);
      CREATE INDEX IF NOT EXISTS idx_emails_thread ON emails(thread_id);
      CREATE INDEX IF NOT EXISTS idx_emails_received ON emails(received_at DESC);

      CREATE TABLE IF NOT EXISTS classifications (
        email_id TEXT PRIMARY KEY REFERENCES emails(email_id) ON DELETE CASCADE,
        category TEXT NOT NULL,
        subtype TEXT NOT NULL,
        short_summary TEXT NOT NULL,
        customer_intent TEXT NOT NULL,
        urgency TEXT NOT NULL,
        sentiment TEXT NOT NULL,
        important_details_json TEXT NOT NULL,
        requires_previous_context INTEGER NOT NULL,
        requires_human_review INTEGER NOT NULL,
        confidence REAL NOT NULL,
        knowledge_questions_json TEXT NOT NULL,
        prompt_injection_detected INTEGER NOT NULL DEFAULT 0,
        model_name TEXT NOT NULL,
        classified_at TEXT NOT NULL
      );
      CREATE INDEX IF NOT EXISTS idx_classifications_category ON classifications(category, subtype);

      CREATE TABLE IF NOT EXISTS kb_lookups (
        lookup_id TEXT PRIMARY KEY,
        email_id TEXT NOT NULL REFERENCES emails(email_id) ON DELETE CASCADE,
        question TEXT NOT NULL,
        status TEXT NOT NULL,
        answer TEXT,
        abstained INTEGER NOT NULL,
        abstention_reason TEXT,
        answer_confidence TEXT,
        best_distance REAL,
        retrieved_chunks INTEGER NOT NULL,
        citations_json TEXT NOT NULL,
        error_message TEXT,
        created_at TEXT NOT NULL
      );
      CREATE INDEX IF NOT EXISTS idx_kb_lookups_email ON kb_lookups(email_id);

      CREATE TABLE IF NOT EXISTS drafts (
        draft_id TEXT PRIMARY KEY,
        email_id TEXT NOT NULL REFERENCES emails(email_id) ON DELETE CASCADE,
        category TEXT NOT NULL,
        subtype TEXT NOT NULL,
        reply_type TEXT NOT NULL,
        suggested_subject TEXT NOT NULL,
        reply_body TEXT NOT NULL,
        citations_json TEXT NOT NULL,
        reasoning_summary TEXT NOT NULL,
        requires_human_review INTEGER NOT NULL,
        human_review_reasons_json TEXT NOT NULL,
        safety_passed INTEGER NOT NULL,
        model_name TEXT NOT NULL,
        created_at TEXT NOT NULL,
        status TEXT NOT NULL
      );
      CREATE INDEX IF NOT EXISTS idx_drafts_email ON drafts(email_id, created_at DESC);

      CREATE TABLE IF NOT EXISTS learning_events (
        event_id TEXT PRIMARY KEY,
        email_id TEXT NOT NULL REFERENCES emails(email_id) ON DELETE CASCADE,
        draft_id TEXT REFERENCES drafts(draft_id) ON DELETE SET NULL,
        category TEXT NOT NULL,
        subtype TEXT NOT NULL,
        action_type TEXT NOT NULL,
        unchanged INTEGER NOT NULL,
        original_draft_body TEXT,
        final_sent_body TEXT NOT NULL,
        sanitized_original_body TEXT,
        sanitized_final_body TEXT NOT NULL,
        diff_summary TEXT,
        extracted_corrections_json TEXT NOT NULL,
        extracted_preferences_json TEXT NOT NULL,
        safety_passed INTEGER NOT NULL,
        kb_abstained INTEGER NOT NULL,
        actor TEXT NOT NULL,
        created_at TEXT NOT NULL
      );
      CREATE INDEX IF NOT EXISTS idx_learning_events_subtype ON learning_events(category, subtype, created_at DESC);

      CREATE TABLE IF NOT EXISTS learning_preferences (
        preference_id TEXT PRIMARY KEY,
        category TEXT NOT NULL,
        subtype TEXT NOT NULL,
        preference_text TEXT NOT NULL,
        source_event_id TEXT NOT NULL REFERENCES learning_events(event_id) ON DELETE CASCADE,
        created_at TEXT NOT NULL
      );
      CREATE INDEX IF NOT EXISTS idx_learning_prefs_subtype ON learning_preferences(category, subtype);

      CREATE TABLE IF NOT EXISTS subtype_automation_state (
        category TEXT NOT NULL,
        subtype TEXT NOT NULL,
        consecutive_unchanged_count INTEGER NOT NULL DEFAULT 0,
        eligible_for_auto_send INTEGER NOT NULL DEFAULT 0,
        auto_send_enabled INTEGER NOT NULL DEFAULT 0,
        revoked_by_human INTEGER NOT NULL DEFAULT 0,
        last_status_reason TEXT NOT NULL,
        last_updated_at TEXT NOT NULL,
        PRIMARY KEY (category, subtype)
      );

      CREATE TABLE IF NOT EXISTS global_automation_settings (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        auto_send_enabled INTEGER NOT NULL DEFAULT 0,
        global_kill_switch INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL,
        updated_by TEXT NOT NULL,
        reason TEXT NOT NULL
      );

      CREATE TABLE IF NOT EXISTS outbound_sends (
        send_id TEXT PRIMARY KEY,
        idempotency_key TEXT NOT NULL UNIQUE,
        email_id TEXT NOT NULL REFERENCES emails(email_id) ON DELETE CASCADE,
        draft_id TEXT REFERENCES drafts(draft_id) ON DELETE SET NULL,
        recipient TEXT NOT NULL,
        subject TEXT NOT NULL,
        body TEXT NOT NULL,
        send_mode TEXT NOT NULL,
        simulated_only INTEGER NOT NULL DEFAULT 1,
        sent_at TEXT NOT NULL
      );
      CREATE INDEX IF NOT EXISTS idx_outbound_sends_email ON outbound_sends(email_id);

      CREATE TABLE IF NOT EXISTS audit_logs (
        audit_id TEXT PRIMARY KEY,
        action TEXT NOT NULL,
        actor TEXT NOT NULL,
        email_id TEXT,
        subtype_key TEXT,
        details_json TEXT NOT NULL,
        created_at TEXT NOT NULL
      );
      CREATE INDEX IF NOT EXISTS idx_audit_logs_created ON audit_logs(created_at DESC);
    `,
  },
  {
    version: 2,
    sql: `
      CREATE TABLE IF NOT EXISTS quality_signals (
        signal_id TEXT PRIMARY KEY,
        category TEXT NOT NULL,
        subtype TEXT NOT NULL,
        email_id TEXT,
        draft_id TEXT,
        signal_type TEXT NOT NULL,
        severity TEXT NOT NULL,
        hard_revoke INTEGER NOT NULL DEFAULT 0,
        details TEXT NOT NULL,
        actor TEXT NOT NULL,
        created_at TEXT NOT NULL
      );
      CREATE INDEX IF NOT EXISTS idx_quality_signals_subtype
        ON quality_signals(category, subtype, created_at DESC);
    `,
  },
];

export function openDatabase(
  dbPath: string,
  defaults: { autoSendEnabled?: boolean; globalKillSwitch?: boolean } = {},
): DatabaseHandle {
  if (dbPath !== ":memory:") {
    const dir = path.dirname(dbPath);
    fs.mkdirSync(dir, { recursive: true });
  }

  const db = new DatabaseSync(dbPath);
  db.exec("PRAGMA foreign_keys = ON;");
  if (dbPath !== ":memory:") {
    db.exec("PRAGMA journal_mode = WAL;");
  }
  db.exec("PRAGMA busy_timeout = 5000;");

  runMigrations(db);
  ensureGlobalAutomationRow(db, defaults);

  return {
    db,
    close() {
      db.close();
    },
  };
}

function runMigrations(db: DatabaseSync): void {
  db.exec(`
    CREATE TABLE IF NOT EXISTS schema_migrations (
      version INTEGER PRIMARY KEY,
      applied_at TEXT NOT NULL
    );
  `);

  const appliedStmt = db.prepare("SELECT version FROM schema_migrations");
  const appliedRows = appliedStmt.all() as Array<{ version: number }>;
  const applied = new Set(appliedRows.map((row) => row.version));

  for (const migration of MIGRATIONS) {
    if (applied.has(migration.version)) {
      continue;
    }
    db.exec("BEGIN;");
    try {
      db.exec(migration.sql);
      db.prepare(
        "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
      ).run(migration.version, new Date().toISOString());
      db.exec("COMMIT;");
    } catch (err) {
      db.exec("ROLLBACK;");
      throw err;
    }
  }
}

function ensureGlobalAutomationRow(
  db: DatabaseSync,
  defaults: { autoSendEnabled?: boolean; globalKillSwitch?: boolean },
): void {
  const existing = db
    .prepare("SELECT id FROM global_automation_settings WHERE id = 1")
    .get() as { id: number } | undefined;
  if (existing) {
    return;
  }
  const autoSendEnabled = defaults.autoSendEnabled ? 1 : 0;
  const globalKillSwitch = defaults.globalKillSwitch === false ? 0 : 1;
  db.prepare(
    `INSERT INTO global_automation_settings
      (id, auto_send_enabled, global_kill_switch, updated_at, updated_by, reason)
     VALUES (1, ?, ?, ?, 'system_init', 'Initial safe automation defaults')`,
  ).run(autoSendEnabled, globalKillSwitch, new Date().toISOString());
}
