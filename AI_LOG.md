# AI Development Log (`AI_LOG.md`)

**AI Coding Assistant:** Antigravity (sole AI coding assistant across Tasks 1, 2, 3, and the Command Center integration)  
**Development Discipline:** Gated staged delivery, strict HTTP/CLI service separation, offline verification without fabricated AI outputs, and permanent human approval / kill-switch safety defaults.

---

## Development Milestones & Outcomes

1. **Task 1 — Knowledge Brain (`knowledge_brain/`):** Built FastAPI RAG endpoints (`GET /health`, `POST /ask`), crawler, Vision processor, Chroma indexer, and later added `knowledge_brain/sync/` (`run_knowledge_sync`, CLI `__main__.py`) plus live `article_count`, `chunk_count`, and `last_sync_at` telemetry on `/health` (`63 pytest` offline tests passing).
2. **Task 2 — Inbox Agent (`task2_inbox_agent/`):** Built TypeScript/Fastify backend and 3-tab UI with 52 fixtures + 16 unseen holdouts, Zod-validated Task 1 HTTP client, Claude classification/drafting, deterministic safety gates, PII-scrubbed in-context learning, 20-streak auto-send controls with `MockInboxAdapter` and global kill switch active (`38 Vitest` tests + `37/37` offline evals).
3. **Task 3 — Meeting-to-Scope (`task3_meeting_to_scope/`):** Analysed Meeting 1–3 PDFs (`requirements_analysis.md`, `scope_change_analysis.md`, `final_scope_baseline.md`, `architecture_design.md`) and implemented Python Stages 1–6: Pydantic v2 models, `pypdf` ingestion, chronological scope diff (`CHG-01`–`CHG-05`), HTTP-only Task 1 verification, preliminary Phase 1/2 task planner, SHA-256 approval gate (`DRAFT` → `APPROVED` → `CLIENT_READY`), and CLI `__main__.py` (`39 pytest` tests passing).
4. **Final Integration & Command Center UI:**
   - Unified root `.env` detection so Task 2 and Task 3 inherit `KB_ANTHROPIC_API_KEY` automatically without key duplication.
   - Fixed Task 2 fallback `modelName` (`none:*`), holding-template citation warnings, learning KPI fallback exclusion, sample seed messaging, filter explanations, and loading states.
   - Built **AI Tech Consultant Command Center** (`/`, `/knowledge-brain`, `/inbox`, `/meeting-to-scope`) with dark navy/purple styling, real status aggregation, and browser verification across desktop and mobile viewports.

---

## Key Review Findings & Honest Constraints

- **Billing Constraint Verification:** Validated root `.env` keys directly rather than assuming readiness: sitemap fetch succeeded (`HTTP 200`), while OpenAI returned `429 credit_balance_exhausted` and Anthropic returned `400 credit balance is too low`. Live sync was halted rather than faking embeddings or AI outputs.
- **Cross-Service Contract Fix:** Adding inventory fields to Task 1 `/health` surfaced `ValidationError (extra_forbidden)` in Task 3's strict `KBHealthResponse`; resolved by mirroring `article_count` and `chunk_count` in Task 3's HTTP schema (`test_pipeline_and_cli.py` + loopback suite verified).
- **UI Audit Fixes During Browser Testing:** Caught low contrast on the Inbox `← Command Center` link and legacy DB fallback rows still showing `Claude AI Draft`; patched both before final regression tests.
