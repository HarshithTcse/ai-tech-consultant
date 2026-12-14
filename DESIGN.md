# System Architecture & Engineering Design — AI Tech Consultant

## 1. System Overview & Integration Boundaries

The capstone separates three consulting capabilities across distinct services integrated **strictly over HTTP JSON or explicit process CLI invocation**—never direct Python cross-imports or shared SQLite files:

```text
+------------------------------------------------------------------------------+
|  AI Tech Consultant Command Center (Fastify @ http://127.0.0.1:8010/)        |
|  - /                  Landing Portal & honest live health aggregation        |
|  - /knowledge-brain   Q&A UI calling Task 1 POST /ask over HTTP              |
|  - /inbox             Inbox Agent Dashboard (review, learning, kill switch)  |
|  - /meeting-to-scope  Guided Task 3 CLI runner (allowlisted execFile bridge) |
+---------------------------+-----------------------------------+--------------+
                            | HTTP JSON (/health, /ask)         | execFile (CLI JSON)
                            v                                   v
+----------------------------------------+      +------------------------------+
| Task 1: Knowledge Brain (FastAPI 8000) |<-----+ Task 3: Meeting-to-Scope     |
| - Crawl -> Vision -> Chunk -> ChromaDB | HTTP | (Python CLI, isolated DB)    |
| - /health exposes article/chunk counts |      | - PDF/TXT/MD -> Tasks -> SOW |
| - /ask enforces citations & abstention |      | - SHA-256 Approval Gate      |
+----------------------------------------+      +------------------------------+
```

**Verified Isolation Rules:**
1. Static AST verification (`test_task3_source_has_no_direct_imports_of_task1_or_task2`) enforces zero `knowledge_brain`, `task2_inbox_agent`, or `chromadb` imports inside `task3_meeting_to_scope/src/`.
2. `Task3Storage` validates against opening `knowledge_brain.db`. Task 2 uses `node:sqlite` (`data/inbox_agent.db`) under TypeScript strict mode (`tsc --noEmit`).
3. Root `.env` supplies `KB_ANTHROPIC_API_KEY` and `KB_OPENAI_API_KEY`. Task 2 (`src/config/index.ts`) and Task 3 (`src/meeting_to_scope/config.py`) load root `.env` and automatically fall back to `KB_ANTHROPIC_API_KEY` when task-specific keys are unset, eliminating key duplication.

---

## 2. Task 1 — Knowledge Brain (`knowledge_brain/`)

- **Synchronization Runner (`knowledge_brain/sync/`):** Connects existing `run_scraping_pipeline` → `run_image_processing_pipeline` → `run_knowledge_indexing_pipeline` via `run_knowledge_sync` and `python -m knowledge_brain.sync`, validating `KB_OPENAI_API_KEY` early and honoring polite crawl delays.
- **Public Contract (`api/schemas.py` & `api/routes/health.py`):**
  - `GET /health` reports `{status, database, environment, last_sync_at, article_count, chunk_count}` (`503` when DB unavailable).
  - `POST /ask` returns grounded `answer`, `abstained`, `abstention_reason`, qualitative `answer_confidence` (`high | medium | low | none`), `retrieval_relevance`, `citations[]`, `model_name`, and `generation_ms`.
- **Anti-Hallucination & Honest Fallbacks:** Missing evidence sets `abstained=True`; upstream API failures raise `502`; unconfigured keys raise `503`.

---

## 3. Task 2 — Inbox Agent & Central Command Center (`task2_inbox_agent/`)

- **Classification & Honest Fallbacks (`src/classification/`, `src/drafting/`, `src/safety/`):**
  - Claude (`claude-sonnet-4-6`) classifies incoming emails into 10 categories + `UPPER_SNAKE_CASE` subtypes across 52 inbox fixtures (plus 16 unseen holdouts).
  - Failed classifications (`OTHER / CLASSIFICATION_FAILED`) record `modelName: "none:classification_failed"`, and safe holding escalation templates record `modelName: "none:fallback_holding_template"` (or `"none:kb_escalation_template"`)—never mislabeled as `claude-sonnet-4-6`.
  - `evaluateDraftSafety` supports `isHoldingTemplate: true` so non-factual escalation holding messages do not emit false `"Knowledge-based reply lacks verified Task 1 citations"` warnings when no KB query ran, while enforcing missing-citation checks on real `KNOWLEDGE_BASED` replies.
- **Learning KPIs & Safety (`src/learning/`, `src/automation/`):**
  - Unchanged approvals for clean non-fallback drafts increment the exact `(category, subtype)` streak; human edits/custom replies scrub customer PII, store in-context examples/preferences, and reset streaks to `0`.
  - `getMetrics()` isolates `unsafeOrFallbackApprovals` from `unchangedApprovals` and `acceptanceRate` so approving fallback templates never inflates AI acceptance metrics.
  - Auto-send stays disabled by default (`INBOX_AUTO_SEND_ENABLED=false`, `INBOX_GLOBAL_KILL_SWITCH=true`), requires 20 clean consecutive approvals for non-mandatory subtypes, and operates only through `MockInboxAdapter`.
- **Command Center Portal (`src/api/portalRoutes.ts`, `src/ui/`):**
  - `/` renders the dark-themed **AI Tech Consultant – Command Center** with honest real-time status cards from `/api/portal/status`.
  - `/knowledge-brain` queries Task 1 `POST /ask` over HTTP; `/inbox` preserves the 3-tab Inbox Console (with credential banners, explicit fallback badges, loading indicators, and helpful empty-category hints); `/meeting-to-scope` bridges allowlisted `python -m meeting_to_scope` subcommands via `execFile` (`shell: false`).

---

## 4. Task 3 — Meeting-to-Scope (`task3_meeting_to_scope/`)

Implemented for the Membership Directory Website (~500 members) across Meetings 1, 2, and 3:
1. **Models & Storage (`models.py`, `storage.py`):** Pydantic v2 `extra="forbid"` schemas and SQLite persistence; validators reject promoting `[OPEN]` items without confirmation.
2. **Ingestion & Extraction (`ingestion.py`, `llm_client.py`, `extractor.py`):** Supports `.pdf` (`pypdf`), `.txt`, and `.md` with heading/Q&A chunking; wraps transcripts in `<untrusted_transcript>` tags and downgrades speculative values to `OPEN`.
3. **Scope Comparison & KB Client (`comparator.py`, `knowledge_client.py`):** Applies `M3 > M2 > M1` precedence across `CHG-01`–`CHG-05` while keeping unresolved pricing/limits/gateway/tax/refund items `OPEN`; mirrors Task 1 `KBHealthResponse` (including `article_count`, `chunk_count`) over `httpx` with `trust_env=False` on loopback hosts and maps abstentions/outages to `UNVERIFIED_SPIKE`.
4. **Task Planning & Approval Gate (`task_planner.py`, `composer.py`, `workflow.py`, `cli.py`, `__main__.py`):** Builds Phase 1 vs. Phase 2 WBS with preliminary ranges and `BLOCKED_BY_OPEN_DECISION` markers, enforces exhaustive `OPEN` coverage and clean client-facing language, and binds immutable `ApprovalRecord`s to `(doc_id, version, sha256(markdown))` before `CLIENT_READY` export.

---

## 5. Model Selection, Limitations & Deployment Readiness

- **Model Strategy:** `claude-sonnet-4-6` powers semantic reasoning/drafting in Tasks 2 & 3 (plus Task 1 answer generation), `claude-haiku-4-5` handles Task 1 vision analysis, and deterministic Python/TypeScript code enforces schemas, PII scrubbing, SHA-256 approvals, and all auto-send/release safety gates.
- **Known Limitations:** Root `.env` API keys currently hit provider quota limits (`OpenAI 429 credit_balance_exhausted`, `Anthropic 400 credit balance is too low`), leaving `data/knowledge_brain.db` empty (`0` articles/`0` chunks).
- **Deployment Readiness:** **Local demo ready** across all offline/UI/CLI workflows; **blocked for production/live RAG** until OpenAI & Anthropic billing credits are topped up and `python -m knowledge_brain.sync` populates `knowledge_brain.db` and `data/chroma`.

---

## 6. 10-Minute Live Demo Script

1. **0:00–1:30 — Architecture & Command Center (`http://127.0.0.1:8010/`):** Show the dark Command Center portal, live status bar (`Kill Switch: ACTIVE`, `Auto-Send: Disabled`), and explain strict HTTP/CLI boundaries across Tasks 1–3.
2. **1:30–3:30 — Knowledge Brain (`/knowledge-brain` & Task 1 Sync Runner):** Explain `knowledge_brain.sync` and empty-KB banner (`0 articles / 0 chunks`); submit a question to show honest `POST /ask` HTTP behavior (and real abstention/HTTP error handling instead of fabricated answers).
3. **3:30–6:30 — Inbox Agent (`/inbox`):** Show the 52 fixtures toast, category filter hint, explicit fallback vs. AI draft badges on `email-001`..`004`, `Learning Dashboard` separating `Unsafe / Fallback Approvals` from `Valid Unchanged Approvals` (`0.0%`), and `Automation & Audit` showing `20`-approval streak + Kill Switch active.
4. **6:30–9:00 — Meeting-to-Scope (`/meeting-to-scope` & CLI):** Select `Meeting 1 ...pdf` -> click **1. Ingest Selected PDF** (`14` pages, `15` chunks) -> **2. Generate DRAFT Deliverables** -> attempt **Export** on `DRAFT` (shows `ReleaseGateError`) -> **Approve** -> **Export** `CLIENT_READY` Markdown.
5. **9:00–10:00 — Test Verification & GitHub Hygiene:** Summarize passing automated suites (`Task 1: 63`, `Task 2: 38 + 37 eval`, `Task 3: 39`) and `.gitignore` secret exclusion.
