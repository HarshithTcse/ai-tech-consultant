# AI Tech Consultant — Brilliant Directories Suite

End-to-end multi-agent consulting system across three HTTP/CLI-separated tasks unified under one **Command Center Portal**:

1. **Task 1 — Knowledge Brain (`knowledge_brain/`):** Python FastAPI RAG service (`GET /health`, `POST /ask`) + sync runner (`python -m knowledge_brain.sync`) storing articles and vector chunks in SQLite + ChromaDB.
2. **Task 2 — Inbox Agent (`task2_inbox_agent/`):** Strict TypeScript Fastify server serving the central **AI Tech Consultant Command Center** (`/`, `/knowledge-brain`, `/inbox`, `/meeting-to-scope`) plus classification, grounded drafting, PII-scrubbed learning, and a 20-streak auto-send safety gate over `MockInboxAdapter`.
3. **Task 3 — Meeting-to-Scope (`task3_meeting_to_scope/`):** Python CLI (`python -m meeting_to_scope`) for PDF/TXT/MD transcript ingestion, chronological diff (Meetings 1–3), Task 1 HTTP checks, Phase 1/2 task estimation, and SOW/Task List/Proposal generation behind an immutable SHA-256 human approval gate.

---

## Startup Commands & Local URLs

> Root `.env` (`KB_ANTHROPIC_API_KEY`, `KB_OPENAI_API_KEY`) is shared automatically across Tasks 1, 2, and 3. Never commit `.env` or `.db` files (excluded by `.gitignore`).

1. **Start Task 1 — Knowledge Brain API (Terminal 1, Repo Root):**
   ```powershell
   .venv\Scripts\python.exe -m uvicorn knowledge_brain.main:create_app --factory --host 127.0.0.1 --port 8000
   ```
   *(Optional once OpenAI & Anthropic billing credits are active: `.venv\Scripts\python.exe -m knowledge_brain.sync --max-articles 25`)*

2. **Start Task 2 & Command Center Portal (Terminal 2, `task2_inbox_agent/`):**
   ```powershell
   cd task2_inbox_agent
   $env:INBOX_PORT = "8010"
   npm.cmd start
   ```

3. **Local Portal URLs:**
   - **Command Center:** `http://127.0.0.1:8010/`
   - **Knowledge Brain Q&A:** `http://127.0.0.1:8010/knowledge-brain`
   - **Inbox Agent Console:** `http://127.0.0.1:8010/inbox`
   - **Meeting-to-Scope Portal:** `http://127.0.0.1:8010/meeting-to-scope`
   - **Task 1 Raw API Docs:** `http://127.0.0.1:8000/docs`

4. **Verification Suites:**
   - Task 1: `.venv\Scripts\python.exe -m pytest tests -q`
   - Task 2: `cd task2_inbox_agent; npm.cmd run typecheck; npm.cmd test; npm.cmd run eval`
   - Task 3: `.venv\Scripts\python.exe -m pytest task3_meeting_to_scope\tests -q` and `.venv\Scripts\python.exe -m meeting_to_scope run-eval` (`PYTHONPATH=task3_meeting_to_scope/src`)

---

## Safety & Current Live Status

- **Safety Defaults Active:** `INBOX_AUTO_SEND_ENABLED=false`, `INBOX_GLOBAL_KILL_SWITCH=true`, `MockInboxAdapter` only (zero real customer emails), and Task 3 `ReleaseGateError` blocks unapproved exports.
- **Live API Credit Constraint:** Live sitemap reachability succeeded (`HTTP 200`, `425,763` bytes), but configured keys in `.env` currently return OpenAI `429 credit_balance_exhausted` and Anthropic `400 credit balance is too low`. Consequently `data/knowledge_brain.db` has `0` articles/`0` chunks and the portal accurately reports `"Knowledge base empty"` and explicit fallback states without fabricating live AI answers or citations. See [DESIGN.md](DESIGN.md), [EVALS.md](EVALS.md), and [AI_LOG.md](AI_LOG.md).
