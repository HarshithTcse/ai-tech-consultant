# Task 2 — The Inbox Agent

TypeScript (strict mode) customer inbox assistant for Brilliant Directories Support. It ingests customer emails via a provider-neutral mock adapter, classifies intent semantically with Claude (`claude-sonnet-4-6`), retrieves factual answers and citations from Task 1's Knowledge Brain over HTTP (`POST /ask`), drafts grounded replies under a strict safety policy gate, learns from human review actions via in-context retrieval, and enforces a 20-approval subtype streak + global kill switch before any simulated automatic sending.

> **Safety Defaults:** Automatic sending is **disabled by default** (`INBOX_AUTO_SEND_ENABLED=false`), the global kill switch is **active by default** (`INBOX_GLOBAL_KILL_SWITCH=true`), and only `MockInboxAdapter` (`simulatedOnly: true`) is implemented. No real customer emails are sent.

---

## Setup & Configuration

From `task2_inbox_agent/`:

```powershell
npm.cmd install
copy .env.example .env
npm.cmd run typecheck
npm.cmd test
```

### Environment Variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `INBOX_HOST` | `127.0.0.1` | Fastify bind host |
| `INBOX_PORT` | `3001` | Fastify HTTP port |
| `INBOX_LOG_LEVEL` | `info` | `debug` \| `info` \| `warn` \| `error` |
| `KB_API_BASE_URL` | `http://127.0.0.1:8000` | Task 1 Knowledge Brain HTTP base URL |
| `KB_API_TIMEOUT_MS` | `10000` | Timeout per Task 1 HTTP request |
| `KB_API_MAX_RETRIES` | `2` | Retries for transient Task 1 failures (`429`, `502`, `503`, `504`, timeouts) |
| `ANTHROPIC_API_KEY` | *(unset)* | Claude API key (never hardcoded or logged) |
| `INBOX_CLAUDE_MODEL` | `claude-sonnet-4-6` | Central model for classification and drafting |
| `INBOX_DB_PATH` | `./data/inbox_agent.db` | SQLite database file (`node:sqlite`) |
| `INBOX_AUTO_SEND_ENABLED` | `false` | Global automatic sending switch |
| `INBOX_GLOBAL_KILL_SWITCH` | `true` | Emergency kill switch blocking all automatic sends |
| `INBOX_AUTO_SEND_STREAK_THRESHOLD` | `20` | Required consecutive clean unchanged approvals per subtype |

---

## Architecture (`src/`)

- `src/config/` — Zod-validated environment configuration and secret-redacting JSON logger.
- `src/models/` — Strict domain schemas (`CustomerEmail`, `ClassificationResult`, `DraftRecord`, `LearningEvent`, `SubtypeAutomationState`, `AuditLogEntry`).
- `src/storage/` — Node 24 `node:sqlite` (`DatabaseSync`) migrations and repositories (with idempotent `outbound_sends.idempotency_key` constraint).
- `src/inbox/` — Provider-neutral `EmailProviderAdapter` and local `MockInboxAdapter`.
- `src/knowledge_client/` — HTTP client for Task 1 `GET /health` and `POST /ask` with Zod validation, timeouts, and transient retries.
- `src/classification/` — Claude semantic classifier across all 10 categories + normalized subtypes, with untrusted content isolation and closed failure fallbacks.
- `src/safety/` — Prompt-injection scanning/isolation, PII scrubbing (`scrubCustomerPii`), and `evaluateDraftSafety` policy gate.
- `src/drafting/` — Grounded reply drafting with Task 1 citation tracking, abstention escalation, and draft regeneration preserving history.
- `src/learning/` — Captures unchanged approvals, edits (preserving both versions + diff), and custom replies; scrubs PII before storing reusable in-context guidance.
- `src/automation/` — Per-subtype 20-streak eligibility, global kill switch, explicit confirmation activation, revocation, and measurable quality degradation auto-revocation (`src/automation/README.md`).
- `src/api/` — Fastify REST API integrating all modules.
- `src/ui/` — Responsive web dashboard served at `/`.
- `src/evaluation/` — 37-case repeatable evaluation suite (`OFFLINE_MOCKED` and optional `LIVE_CLAUDE_AND_TASK1`).

---

## Running the Server & Dashboard

Start Task 1 (optional for live KB retrieval) in the repository root, then start Task 2:

```powershell
# Terminal 1 (repository root): Task 1 Knowledge Brain
.venv\Scripts\python.exe -m uvicorn knowledge_brain.main:create_app --factory --port 8000

# Terminal 2 (task2_inbox_agent/): Task 2 Inbox Agent
npm.cmd start
```

Open `http://127.0.0.1:3001/` in your browser:
- **Inbox & Review**: Click **Load Sample Emails** to seed the 52 fixtures, filter/search, classify, generate/regenerate grounded drafts, view Task 1 citations, approve/edit/write custom replies, or test the auto-send gate.
- **Learning Dashboard**: Inspect counts, acceptance rate, subtype streaks, and PII-scrubbed learning events/preferences.
- **Automation & Audit**: Monitor per-subtype eligibility (`0/20` to `20/20`), quality scores, enable/revoke with confirmation modal, toggle the **Global Kill Switch** from the topbar, and inspect audit logs.

---

## Key API Endpoints

- `GET /health` — Service health, Task 1 reachability, and safe automation flags (no secrets).
- `GET /api/emails` — List/filter/search emails (`status`, `category`, `search`).
- `POST /api/emails/seed-fixtures` — Seed the 52 main fixtures (never holdout emails).
- `POST /api/emails/ingest` — Ingest typed customer emails.
- `GET /api/emails/:emailId` — Email, thread history, classification, KB lookups, all draft versions, and simulated sends.
- `POST /api/emails/:emailId/classify` — Classify an email.
- `POST /api/emails/:emailId/draft` / `POST /api/emails/:emailId/regenerate` — Generate or regenerate a grounded draft.
- `POST /api/emails/:emailId/approve` / `edit` / `custom-reply` — Execute the 3 human-in-the-loop actions.
- `POST /api/emails/:emailId/auto-send` — Run pre-send gate & simulated automatic send if eligible and authorized.
- `GET /api/learning/metrics` — Learning KPIs, streaks, and sanitized events.
- `GET /api/automation/status`, `POST /api/automation/kill-switch`, `POST /api/automation/global`, `POST /api/automation/subtypes/:category/:subtype/enable|revoke|quality-signal`.

---

## Verification & Evaluation Commands

```powershell
npm.cmd run typecheck   # Strict TypeScript check
npm.cmd test            # Vitest unit, integration & evaluation tests
npm.cmd run build       # Emit dist/ JavaScript & .d.ts declarations
npm.cmd run eval        # Offline mocked 37-case evaluation report (JSON)
# Optional live evaluation (requires ANTHROPIC_API_KEY + running Task 1 server):
# npm.cmd run eval -- --live
```
