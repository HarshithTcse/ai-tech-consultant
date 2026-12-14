# Verification & Evaluation Report (`EVALS.md`)

All metrics below were observed directly from command outputs and browser verification runs. **Offline/mocked results remain strictly separate from real browser checks, local HTTP loopback runs, and live provider API status — no numbers are merged or fabricated.**

---

## 1. Automated Verification Summary Across Tasks 1–3

| Task / Scope | Command | Observed Result | Mode / Scope Notes |
| :--- | :--- | :--- | :--- |
| **Task 1 — Knowledge Brain** | `.venv\Scripts\python.exe -m pytest tests -q` | **63 passed, 1 warning**, exit `0` | Offline unit/API/sync tests (`test_sync.py` added); live DB remains `0` articles / `0` chunks |
| **Task 2 — TypeScript + Vitest** | `npm.cmd run typecheck; npm.cmd test` | `tsc --noEmit` clean; **7 files / 38 tests passed**, exit `0` | Offline mocked Claude & KB HTTP server + Fastify portal route integration |
| **Task 2 — Offline Eval CLI** | `npm.cmd run eval` | **37/37 cases passed** (`avgLatencyMs: 31.76`, tokens `null`) | `OFFLINE_MOCKED` (`claude-sonnet-4-6-offline-mock`): 16 holdout, 5 KB, 6 draft/safety, 4 learning, 6 auto-send |
| **Task 3 — Meeting-to-Scope** | `.venv\Scripts\python.exe -m pytest task3_meeting_to_scope\tests -q` | **39 passed, 1 warning**, exit `0` | Real Meeting 1–3 PDF parsing, fixture comparison, mocked Claude, and live Task 1 HTTP loopback (`KBHealthResponse` synced) |

---

## 2. Live API Connectivity & Billing Status (Directly Observed)

- **Brilliant Directories Sitemap (`https://support.brilliantdirectories.com/support/sitemap.xml`):** Returned **HTTP `200`** (`425,763` bytes).
- **OpenAI API (`KB_OPENAI_API_KEY` in root `.env`):** Returned **HTTP `429` (`credit_balance_exhausted`)** — *"You have no credits remaining."* Prevents running live `OpenAIEmbeddingProvider` indexing during initial `knowledge_brain.sync`.
- **Anthropic API (`KB_ANTHROPIC_API_KEY` shared by Tasks 1, 2, 3):** Returned **HTTP `400` (`invalid_request_error`)** — *"Your credit balance is too low to access the Anthropic API."*
- **Impact:** Live RAG retrieval, live Claude classification/drafting, and live Claude transcript extraction (`LIVE_API` mode) could not pass until billing credits are topped up; all provider failures trigger safe fallbacks rather than fabricating answers.

---

## 3. Live Browser UI Verification (`http://127.0.0.1:8010/` + Task 1 `8001`)

Verified via automated Chromium browser across desktop (`1280×800`) and mobile (`390×844`) with **zero browser console errors** and Global Kill Switch kept active throughout:

1. **Command Center (`/`):** Rendered dark navy/blue/purple theme with honest status pills (`Task 1 KB: Running`, `Knowledge base empty · 0 articles / 0 chunks`, `Task 2 Inbox: Running · MockInboxAdapter · Live AI Ready (claude-sonnet-4-6)`, `Task 3 CLI: CLI Ready · 3 meeting PDFs`, `Kill Switch: ACTIVE`, `Auto-Send: Disabled`). Mobile `390×844` stacked cleanly into 1 column with zero horizontal overflow.
2. **Knowledge Brain (`/knowledge-brain`):** Displayed empty-KB warning banner (`0 articles / 0 chunks`). Submitting a test question returned real Task 1 `HTTP 502` (`"Knowledge retrieval or answer generation failed upstream."`) cleanly without fabricated answers, and navigated back to `/` cleanly.
3. **Inbox Agent (`/inbox`):** Verified `"All 52 sample emails are already loaded in the inbox."` toast, `NEW_PROJECT_REQUEST` empty-filter guidance note, `OTHER / CLASSIFICATION_FAILED` fallback badge, separated Learning KPIs (`Valid Unchanged Approvals: 0`, `Unsafe / Fallback Approvals: 2`, `Valid AI Unchanged Rate: 0.0%`), and `Automation & Audit` safeguards (`Global Kill Switch: ACTIVE`, `Global Auto-Send Enabled: No`).
4. **Meeting-to-Scope (`/meeting-to-scope`):** Verified PDF dropdown (`Meeting 1..3`), ran real CLI `ingest` on `Meeting 1...pdf` (`Exit 0`: `14` pages, `15` headings, `15` chunks), and executed `run-eval` (`Exit 0`: `OFFLINE_DETERMINISTIC 15/15`, `OFFLINE_MOCKED 6/6`, `LOCAL_HTTP_LOOPBACK 0/3 skipped`, `LIVE_API 0/2 skipped`).

---

## 4. Defects Fixed & Remaining Gaps

- **Fixed in Final Sprint:** Cross-task root `.env` key sharing (`Task 2` & `Task 3`), Task 1 sync runner (`knowledge_brain/sync/`) and `/health` inventory counts, Task 3 `KBHealthResponse` `extra="forbid"` failure against Task 1's updated `/health`, `python -m meeting_to_scope` missing `__main__.py`, false `claude-sonnet-4-6` labeling + misleading missing-citation warnings on fallback drafts, and inflated fallback approvals in Learning KPIs.
- **GitHub & Deployment Readiness Checklist:** `.env`, `data/*.db`, and vector stores are ignored by `.gitignore`, and root `.env.example` documents all shared `KB_*` variables plus optional Task 2/Task 3 overrides without secrets. Live deployment requires funding OpenAI + Anthropic keys and running `.venv\Scripts\python.exe -m knowledge_brain.sync`.
