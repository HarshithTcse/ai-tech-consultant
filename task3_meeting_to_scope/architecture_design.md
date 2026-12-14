# Architecture Design — Task 3: Meeting-to-Scope Agent

**Reference Baseline:** [final_scope_baseline.md](file:///c:/Users/harsh/OneDrive/Desktop/ai-tech-consultant/task3_meeting_to_scope/final_scope_baseline.md)  
**Target Runtime:** Python (`3.14.7` verified in `.venv`) inside `task3_meeting_to_scope/`  
**Central Reasoning Model:** Anthropic Claude (`claude-sonnet-4-6`)  
**Knowledge Integration:** HTTP-only via Task 1 (`GET /health`, `POST /ask`)  
**Independence Rules:** Zero imports from `knowledge_brain/` or Task 1 databases; completely independent of `task2_inbox_agent/`.

---

## 1. System Architecture and Data Flow

Task 3 is designed as a **clean, single-process, staged Python pipeline** (with a thin FastAPI + Jinja/HTML review UI or CLI entrypoint) rather than a complex multi-framework agent runtime. Every stage passes **strict Pydantic v2 models** and persists checkpoints to its own SQLite database so any student can trace the entire flow end-to-end in a 30-minute code review.

```text
  [Meeting Transcripts: .txt / .md / .pdf]
                     |
                     v
       1. TranscriptIngestor (Deterministic)
          - Parse text / PDF pages, normalize Q&A/speakers
          - Split long transcripts into overlapping chunks
                     |
                     v
       2. RequirementExtractorAgent (Claude + Pydantic)
          - Extract confirmed FR/NFR, OPEN items, exclusions
          - Merge chunk outputs deterministically by source ref
                     |
                     v
       3. ScopeDiffAgent (Deterministic + Claude)
          - Compare Meeting N vs. Meeting N+1
          - Tag UNCHANGED / NEW / MODIFIED / REMOVED / OPEN
          - Flag conflicts & draft Meeting N+1 questions
                     |
                     v
       4. KnowledgeBrainVerifier (HTTP Client -> Task 1)
          - POST /ask for each candidate Brilliant Directories feature
          - Record verified citations, abstentions, or unavailability
                     |
                     v
       5. Human Clarification & Approval Gate (SQLite State)
          - Reviewer inspects OPEN items, conflicts & KB citations
          - Explicit human sign-off required before document release
                     |
           +---------+---------+
           |                   |
           v                   v
  6. TaskBreakdownAgent    7. DocumentComposer
  (WBS + Hour Ranges)      (Scope of Work + Client Proposal)
           |                   |
           +---------+---------+
                     v
     [Release-Gated Outputs: SOW, Dev Tasks, Proposal]
```

### End-to-End Data Flow
1. **Ingest:** Accepts one or more meeting transcripts (`Meeting 1`, `Meeting 2`, `Meeting 3`), assigns a `run_id`, and stores sanitized text chunks with provenance (`meeting_number`, `chunk_index`, `question_range`).
2. **Extract:** Extracts structured `RequirementItem` and `OpenDecision` records from each transcript chunk, preserving explicit `[OPEN / To Confirm]` markers.
3. **Compare:** When multiple meetings exist, compares the newer meeting against the prior baseline (with latest meeting taking precedence) to emit `ScopeChangeRecord` entries (`CHG-xx`) and conflict alerts.
4. **Verify via Task 1:** Queries `POST /ask` on Task 1 (`KB_API_BASE_URL`) for each technical requirement to determine whether Brilliant Directories supports it natively (with verified citations) or if Task 1 abstained/failed.
5. **Human Review Gate:** Pauses in `AWAITING_HUMAN_APPROVAL` status until an operator confirms/resolves `OPEN` decisions or approves releasing documents with remaining `OPEN` items explicitly marked.
6. **Generate Outputs:** Produces three typed, versioned Markdown/JSON artifacts—**Scope of Work**, **Developer Task List (with preliminary hour estimates)**, and **Client-Ready Proposal**—strictly separated into **Phase 1** and **Phase 2**.

---

## 2. Multi-Agent Responsibilities and Boundaries

Rather than autonomous unbounded agent loops, Task 3 uses **five narrowly scoped, stateless agents/services** coordinated by a deterministic `ScopePipelineOrchestrator`:

| Component | Type | Inputs | Outputs | Strict Boundary |
| :--- | :--- | :--- | :--- | :--- |
| **`TranscriptIngestor`** | Deterministic Python | `.txt`, `.md`, `.pdf` files | `MeetingDocument`, `TranscriptChunk[]` | Never calls LLMs; preserves raw text provenance. |
| **`RequirementExtractorAgent`** | Claude + Pydantic | `TranscriptChunk[]` | `MeetingExtractionResult` | Extracts only stated client requirements; never invents prices, limits, or deadlines. |
| **`ScopeDiffAgent`** | Deterministic + Claude | Prior `Baseline`, new `MeetingExtractionResult` | `ScopeComparisonReport`, `ConflictItem[]` | Latest meeting overrides earlier meetings; never silently resolves contradictions. |
| **`KnowledgeBrainVerifier`** | Deterministic HTTP + Rules | `RequirementItem[]` | `KbVerificationResult[]` | Communicates strictly via Task 1 HTTP API; never fabricates BD features when Task 1 abstains/fails. |
| **`TaskBreakdownAgent`** | Claude + Deterministic Aggregator | Approved `ScopeBaseline`, `KbVerificationResult[]` | `DeveloperTaskPlan` | Separates Phase 1 vs. Phase 2; labels estimates `PRELIMINARY`; checks sum consistency in Python. |
| **`DocumentComposer`** | Claude + Deterministic Templates | Approved `ScopeBaseline`, `DeveloperTaskPlan` | `ScopeOfWorkDoc`, `ClientProposalDoc` | Blocks release unless human `ApprovalRecord` exists; injects `OPEN` items verbatim. |

---

## 3. Transcript Ingestion and Long-Transcript Handling

### Supported Input Formats
- **Plain Text / Markdown (`.txt`, `.md`):** Direct UTF-8 read (`meeting_01_initial_requirements.txt`).
- **PDF (`.pdf`):** Extracted page-by-page using `pypdf` (added as an explicit Task 3 dependency—verified not currently installed in `.venv`). If a PDF cannot be parsed or yields empty text, fails explicitly rather than guessing.

### Long-Transcript Handling Strategy
A 152-question discovery PDF (`14` pages) or multi-hour transcript can exceed comfortable single-pass extraction precision. Task 3 handles long transcripts via **structure-aware chunking + provenance-preserving merge**:
1. **Boundary-Aware Splitting:** First split on section headings or numbered Q&A boundaries (`1.`, `2.`, ...); if no headings exist, split on paragraph/speaker turns up to a configurable character budget (e.g., `~8,000` characters per chunk with `1–2` overlapping Q&A turns so context at boundaries is not lost).
2. **Untrusted Wrapping:** Each chunk is sanitized of breakout tags and wrapped in `<untrusted_transcript>` before entering any Claude prompt.
3. **Map-Reduce Extraction:** Each chunk is extracted independently into `ChunkExtractionResult` with `source_refs` (page/question/line numbers).
4. **Deterministic Consolidation:** A Python merger deduplicates identical requirements across chunk overlaps and merges `OPEN` flags conservatively (`OPEN` wins if any chunk marks an item tentative/unconfirmed).

---

## 4. Structured Requirement Extraction

Every extracted requirement conforms to strict Pydantic v2 schemas:
- **`RequirementItem`**: `req_id` (`FR-xx`, `NFR-xx`, `P2-xx`), `category`, `title`, `description`, `priority` (`P0`, `P1`, `P2`), `status` (`CONFIRMED` | `OPEN` | `EXCLUDED`), `phase` (`PHASE_1` | `PHASE_2` | `UNASSIGNED`), `source_meeting`, `source_refs` (e.g., `["M1 Q55", "M3 Q13"]`), `configurable` (`bool`).
- **`OpenDecision`**: `open_id` (`OPEN-xx`), `topic`, `question`, `current_client_status`, `blocking_modules`, `source_refs`.
- **Guardrails:** Pydantic validators reject empty `source_refs` or numeric pricing/quota values that do not trace back to the transcript (`source_quote` check) so Claude cannot hallucinate fees (`$500/yr`), photo counts, or payment gateways.

---

## 5. Meeting-to-Meeting Scope Comparison

When a new meeting transcript is added (e.g., Meeting 2 or Meeting 3):
1. **Precedence Rule:** Meetings are ordered chronologically; the latest meeting is authoritative (`Meeting 3 > Meeting 2 > Meeting 1`).
2. **Classification Engine:** Compares normalized requirement topics/titles between `Baseline(t-1)` and `Extraction(t)` into:
   - `UNCHANGED`: Confirmed identically across meetings.
   - `NEW`: Introduced in the later meeting (e.g., `CHG-01` Homepage Featured Section, `CHG-04` Offline Payments).
   - `MODIFIED`: Altered scope or rules (e.g., `CHG-02` Split Edit Approval, `CHG-03` 15-Day Grace Period).
   - `REMOVED`: Explicitly declined or superseded (e.g., GPS distance tracking).
   - `OPEN`: Still awaiting committee/treasurer confirmation.
3. **Conflict Detection:** Flags contradictions explicitly (e.g., M2 Q19 *"staff can mark paid"* vs. M2 Q33 *"full admin/treasurer only"*), attaches both citations, and generates targeted clarification questions for the next meeting until resolved.

---

## 6. Task 1 Knowledge Brain HTTP API Integration

### Contract Alignment (Verified from `knowledge_brain/api/schemas.py`)
Task 3 communicates **exclusively over HTTP** with `KB_API_BASE_URL` (default `http://127.0.0.1:8000`) using `httpx`:
- **`GET /health`** → validates `HealthResponse` (`status`, `database`, `environment`, `last_sync_at`).
- **`POST /ask`** → sends `AskRequest`:
  - `question` (`1..2000` non-blank chars)
  - optional `top_k` (`1..20`), `category`, `folder`, `include_images` (`bool`), `max_distance` (`0.0..2.0`)
- Validates response strictly against `AskResponse`:
  - `answer`, `abstained`, `abstention_reason`, `answer_confidence` (`high|medium|low|none`), `retrieval_relevance` (`best_distance`, `retrieved_chunks`, `retrieval_ms`, `embedding_model`), and `citations[]` (`article_id`, `title`, `section_heading`, `source_url`, `chunk_kind`, `distance`, `image_src`, `image_alt`).

### Reliability & Anti-Hallucination Rules
1. **Timeouts & Safe Retries:** Configurable `timeout_seconds` (`15.0s` default); retries with bounded backoff **only** on `httpx.ConnectError`, `httpx.ReadTimeout`, HTTP `429`, `502`, `503`, `504`. Never retries `422` validation errors.
2. **Abstention & Unavailability Handling:**
   - If `abstained == True`, `citations` is empty, or Task 1 returns `502`/`503`/timeout/connection error: status is recorded as `KB_ABSTAINED` or `KB_UNAVAILABLE`.
   - **Hard Truthfulness Invariant:** Task 3 **never** claims a Brilliant Directories feature exists natively unless `abstained == False` and `len(citations) >= 1`. Unverified items are tagged `REQUIRES_CUSTOM_OR_MANUAL_VERIFICATION` and assigned a discovery/spike buffer in the developer task list.
3. **Prompt Isolation:** Retrieved KB `answer` text is wrapped in `<untrusted_retrieved_context>` when passed to downstream Task 3 prompts.

---

## 7. Human Clarification and Approval Workflow

Task 3 enforces a **Human-in-the-Loop Gate** before any Scope of Work, Developer Task List, or Client Proposal can be marked final/released:
1. **Clarification Queue:** After extraction/comparison/KB checks, the system surfaces all `OPEN` decisions (`OPEN-01`–`OPEN-12`), unresolved conflicts, and `KB_ABSTAINED`/`KB_UNAVAILABLE` items.
2. **Human Actions:** A human consultant can:
   - Enter confirmed client answers (e.g., once the committee votes on Basic/Premium pricing or gateway choice) with attribution (`source="Meeting 3 Follow-up"`), OR
   - Explicitly acknowledge carrying unresolved items forward as `OPEN` placeholders in the draft proposal.
3. **Mandatory Release Gate:** Generated documents start in `DRAFT_PENDING_APPROVAL`. Exporting or marking documents `FINAL_RELEASE_READY` requires an explicit `ApprovalRecord` (`approved_by`, `approved_at`, `decision="APPROVED"`, `notes`) stored in SQLite. Any subsequent requirement edit invalidates prior approval (`STALE_REAPPROVAL_REQUIRED`).

---

## 8. Developer Task Generation with Hour Estimates

`TaskBreakdownAgent` converts each confirmed Phase 1 requirement (`FR-xx`, `NFR-xx`) and Phase 2 item (`P2-xx`) into structured engineering tasks:
- **Inputs:** Validated `ScopeBaseline` + `KbVerificationResult[]`.
- **KB-Grounded Classification:** Each task is tagged by implementation mode:
  - `NATIVE_CONFIGURATION` (verified by Task 1 citations — lower configuration/testing hours)
  - `CUSTOM_EXTENSION` (verified partial support or custom workflow like `CHG-02` field-level moderation / `CHG-03` 15-day grace + Day-16 hide)
  - `UNVERIFIED_SPIKE` (Task 1 abstained or was unavailable — includes explicit technical verification task before build)
- **Task Fields:** `task_id`, `module`, `title`, `phase` (`PHASE_1` | `PHASE_2`), `linked_requirement_ids`, `linked_open_ids`, `kb_citations`, `acceptance_criteria`, `dependencies`, `estimated_hours_min`, `estimated_hours_max`, `estimate_basis="PRELIMINARY_UNAPPROVED"`.
- **Deterministic Rollup:** Python sums `min` and `max` hours strictly **by phase** (`Phase 1 Total` vs. `Phase 2 Optional Add-On Total`), never mixing Phase 2 WhatsApp hours into Phase 1.

---

## 9. Scope of Work Generation

`DocumentComposer` generates a structured Markdown **Scope of Work (`scope_of_work.md`)** directly from the approved Pydantic baseline:
- **Sections:** Project Overview & Objectives; Confirmed Phase 1 Functional & Non-Functional Scope (by module); Membership Lifecycle & RBAC Matrix; Explicit Exclusions / Out-of-Scope; Deferred Phase 2 Scope (`P2-01`–`P2-06`); Client-Provided Dependencies (cleaned Excel, logo/colours, committee decisions); Open Decisions Register (`OPEN` items preserved verbatim); Acceptance Criteria; Change Management Process.
- **Safety Check:** Automated Python post-validator verifies every `OPEN-xx` item from the baseline appears in the Open Decisions section and zero forbidden invented figures (unapproved prices/limits/gateways) were injected.

---

## 10. Client-Ready Proposal Generation

`DocumentComposer` also produces an executive-committee-facing **Client Proposal (`client_proposal.md`)** tailored to the association owner, secretary, and treasurer:
- **Tone:** Clear, non-technical business language explaining member/visitor/admin value without internal code jargon.
- **Structure:** Executive Summary; Business Problem & Expected Outcomes; Proposed Phase 1 Solution & Timeline Target (2–3 months); **Optional Phase 2 Add-On: WhatsApp Renewal Alerts** (separate line item as requested in M3 Q20); Commercial & Policy Placeholders (`[PENDING COMMITTEE VOTE: Basic/Premium Fees]`, `[PENDING TREASURER: Payment Gateway]`, `[PENDING BUDGET SIGN-OFF]`); Client Responsibilities; Approval & Sign-Off Block.
- **Release Control:** Watermarked `DRAFT — REQUIRES HUMAN CONSULTANT APPROVAL` until human approval is recorded.

---

## 11. Phase 1 vs. Phase 2 Separation

Enforced structurally across data models, task estimation, SOW, and proposal:
- **Phase 1 (`PHASE_1`)**: Directory & search (area + nearby-neighbourhood fallback, misspelling tolerance, `"Premium"` badge only), homepage `"Featured Businesses"`, registration & split edit approval (`CHG-02`), 15-day visible grace period + Day-16 auto-hide (`CHG-03`), 3-step email reminders (`-30d`, `-7d`, grace), online checkout + retry + Owner/Treasurer offline cash/cheque entry (`CHG-04`), unified receipts, 2-tier admin RBAC, audit logging, and ~500-member Excel import + claim invites.
- **Phase 2 (`PHASE_2`)**: WhatsApp renewal notifications (`CHG-05` / `P2-01`), multi-language support, advanced analytics, member notice board, multi-user business logins, and GPS distance search.
- **Invariant:** Automated tests assert `Phase 1` developer task totals and `Phase 1` SOW deliverables contain **zero** `PHASE_2` requirement IDs.

---

## 12. Evaluation and Testing Strategy

1. **Offline Unit Tests (`pytest`):**
   - Transcript chunking & Q&A boundary preservation.
   - Pydantic schema validation & rejection of malformed/hallucinated LLM JSON.
   - Scope diffing (`UNCHANGED`, `NEW`, `MODIFIED`, `REMOVED`, `OPEN`) and conflict detection.
   - Task 1 `KnowledgeBrainClient` tests (valid citations, abstention, `502`/`503` retry, `422` no-retry, timeout, malformed JSON).
   - Human approval gate blocking release until `APPROVED`, plus `STALE_REAPPROVAL_REQUIRED` on edits.
   - Phase 1 / Phase 2 isolation and secret redaction.
2. **Offline End-to-End Integration Tests:**
   - Full run over `Meeting 1–3` fixtures using deterministic mocked Claude client + local ASGI/TestClient mock of Task 1 `/ask` -> verifying SOW, dev tasks, and proposal generation.
3. **Evaluation Harness (`src/meeting_to_scope/evaluation/`):**
   - Clearly labels runs as `OFFLINE_MOCKED` vs. `LIVE_CLAUDE_AND_TASK1` (never inventing token counts, costs, or latency numbers).
   - Measures: confirmed-requirement recall, **`OPEN`-decision preservation rate (must be 100%)**, Phase 1/Phase 2 separation accuracy, citation-grounding rate (zero uncited BD claims), and structural completeness of all 3 generated documents.

---

## 13. Error Handling, Logging, and Security

- **API Keys & Secret Redaction:** Keys read exclusively via environment variables (`M2S_ANTHROPIC_API_KEY` or fallback `ANTHROPIC_API_KEY`); custom logging filter masks `sk-ant-*` and `Bearer *` tokens across all logs and error messages.
- **Prompt Injection Defense:** Meeting transcripts and retrieved Task 1 snippets are wrapped in `<untrusted_transcript>` and `<untrusted_retrieved_context>` tags with breakout-tag stripping; embedded instructions inside transcripts cannot bypass Pydantic schemas, force `CONFIRMED` status on `OPEN` items, or bypass the human approval gate.
- **Closed Failures:** If Claude credentials are missing, Claude returns malformed JSON after retry, or Task 1 is unreachable, the pipeline fails safely with explicit diagnostic errors and never fabricates requirements or KB evidence.
- **Audit Trail & Idempotency:** Every extraction run, KB verification call, human clarification edit, and approval/release action is recorded in SQLite `audit_logs`. Document generation and approval endpoints use deterministic/idempotent run IDs.

---

## 14. Configuration and Environment Variables

Implemented via `pydantic-settings` (`env_prefix="M2S_"`, reading optional root `.env` or `task3_meeting_to_scope/.env`):

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `M2S_ENVIRONMENT` | `local` | Runtime environment (`local`, `test`, `prod`) |
| `M2S_LOG_LEVEL` | `INFO` | Structured logging level |
| `M2S_ANTHROPIC_API_KEY` | *(unset; falls back to `ANTHROPIC_API_KEY`)* | Claude API key (never committed or logged) |
| `M2S_CLAUDE_REASONING_MODEL` | `claude-sonnet-4-6` | Central model for extraction, diffing, task estimation & docs |
| `M2S_CLAUDE_FAST_MODEL` | `claude-haiku-4-5` | Optional model for lightweight chunk pre-filtering |
| `M2S_CLAUDE_TIMEOUT_SECONDS` | `60.0` | Timeout per Anthropic request |
| `M2S_CLAUDE_MAX_RETRIES` | `2` | Retries on transient Anthropic errors |
| `M2S_KB_API_BASE_URL` | `http://127.0.0.1:8000` | Task 1 Knowledge Brain HTTP base URL |
| `M2S_KB_TIMEOUT_SECONDS` | `15.0` | Timeout per Task 1 HTTP request |
| `M2S_KB_MAX_RETRIES` | `2` | Retries for transient Task 1 HTTP failures |
| `M2S_DB_PATH` | `task3_meeting_to_scope/data/meeting_to_scope.db` | Isolated Task 3 SQLite database |
| `M2S_OUTPUT_DIR` | `task3_meeting_to_scope/outputs` | Output folder for generated SOW, tasks, and proposal |

---

## 15. Recommended Python Project Structure

```text
task3_meeting_to_scope/
  README.md
  requirements.txt                   # Minimal additions (e.g., pypdf) atop root .venv
  .env.example
  Meeting 1 Discovery Questions and Client Responses.pdf
  Meeting 2 Follow-up Questions and Client Responses.pdf
  Meeting 3 Scope Validation and Final Approval.pdf
  requirements_analysis.md
  scope_change_analysis.md
  final_scope_baseline.md
  architecture_design.md
  src/
    meeting_to_scope/
      __init__.py
      config.py                      # pydantic-settings (M2S_* prefix) + secret redaction
      models.py                      # Strict Pydantic v2 domain models & enums
      storage.py                     # SQLite schema & repositories (runs, approvals, audit)
      llm_client.py                  # Anthropic SDK wrapper + offline protocol
      ingestion.py                   # .txt/.md/.pdf parsing & Q&A-aware chunking
      extractor.py                   # RequirementExtractorAgent + deterministic merge
      comparator.py                  # ScopeDiffAgent (Meeting N vs N+1 + conflicts)
      knowledge_client.py            # HTTP client for Task 1 GET /health & POST /ask
      estimator.py                   # TaskBreakdownAgent + KB-grounded WBS + hour totals
      composer.py                    # SOW & Client Proposal generators + OPEN validator
      workflow.py                    # ScopePipelineOrchestrator + human approval gate
      api.py                         # Optional lightweight FastAPI review API & HTML UI
      cli.py                         # Simple CLI to run pipeline, review, and export
      evaluation.py                  # Offline/live evaluation runner & metrics report
  tests/
    test_ingestion_and_models.py
    test_extractor_and_comparator.py
    test_knowledge_client.py
    test_estimator_and_composer.py
    test_workflow_and_api.py
  data/                              # Gitignored runtime SQLite DB
  outputs/                           # Generated SOW, Dev Tasks, Client Proposal
```

---

## 16. Model Design & Deterministic Boundaries

### Model Selection (Claude Central)
- **`claude-sonnet-4-6` (Primary Central Model):** Used for semantic requirement extraction, cross-meeting scope comparison and conflict detection, mapping requirements + KB evidence into developer tasks, and drafting the SOW and client-ready proposal. Appropriate because these tasks require nuanced comprehension of business ambiguity, contradiction detection, and structured JSON/document synthesis.
- **`claude-haiku-4-5` (Optional Helper Model):** Candidate only for lightweight, high-volume transcript chunk relevance tagging or speaker-turn cleanup on very long raw transcripts—used only if Stage evaluation demonstrates measurable speed/cost benefit without reducing extraction recall.
- **No Invented Benchmarks:** No token cost, accuracy, or latency numbers are claimed ahead of running Task 3's evaluation suite.

### Where Deterministic Python Logic Is Used Instead of LLMs
- File/PDF parsing, Q&A boundary splitting, and chunk merging.
- Strict Pydantic v2 schema enforcement and regex/quote provenance checks.
- Authoritative precedence rules (`Meeting 3 > Meeting 2 > Meeting 1`) and `OPEN` status preservation.
- HTTP retry/backoff logic and Task 1 `abstained` / citation verification checks.
- Developer hour range summation (`Phase 1` vs. `Phase 2` totals).
- Approval-gate state transitions, audit logging, and Markdown metadata table rendering.

---

## 17. Key Risks & Design Alternatives

### Key Risks
1. **PDF / Transcript Formatting Variance:** Real-world recordings transcribed via mobile/Whisper may lack clean `1. ...` numbering unlike the structured Meeting 1–3 PDFs. *Mitigation:* Support both numbered-Q&A splitting and generic speaker-turn/paragraph chunking.
2. **Task 1 Knowledge Brain Unavailable or Incomplete Index:** If Task 1 has not indexed all relevant Brilliant Directories articles or is offline, `POST /ask` will abstain or fail. *Mitigation:* Fail closed by tagging affected tasks `UNVERIFIED_SPIKE` rather than fabricating BD behavior.
3. **LLM Over-Confidence on `OPEN` Items:** An LLM might accidentally turn a tentative client quote (*"3 photos suggested, not signed off"*) into a hard rule. *Mitigation:* Explicit prompt rules + deterministic regex scan for `[OPEN / To Confirm]` and post-generation `OPEN`-preservation assertions.

### Design Alternatives Considered
- **LangGraph / CrewAI vs. Plain Python Pipeline:** Rejected heavy orchestration frameworks in favor of explicit typed Python classes and Pydantic models—far easier for a student to debug and explain in a 30-minute review.
- **Separate Microservice UI vs. CLI + Single Optional FastAPI Review App:** Keep core logic 100% callable from a clean Python library and CLI, with an optional thin FastAPI + HTML page for human approval review—avoiding unnecessary frontend build complexity.

---

## 18. Staged Implementation Plan (Awaiting Approval)

1. **Stage 1 — Foundation, Config, Models & Storage:** Project package skeleton under `task3_meeting_to_scope/src/meeting_to_scope/`, `config.py`, Pydantic v2 `models.py`, SQLite `storage.py` (including approval and audit tables), and unit tests.
2. **Stage 2 — Transcript Ingestion & Claude Requirement Extractor:** `.txt`/`.md`/`.pdf` ingestion, chunking, `llm_client.py` (`claude-sonnet-4-6`), `extractor.py`, chunk consolidation, and offline tests against Meeting 1–3 content.
3. **Stage 3 — Scope Comparator & Task 1 Knowledge Brain Client:** `comparator.py` (M1 vs. M2 vs. M3 diff + conflict alerts), `knowledge_client.py` (HTTP `GET /health` & `POST /ask` with retries/abstention checks), and offline tests.
4. **Stage 4 — Developer Task Estimator & Document Composer:** `estimator.py` (WBS + preliminary hours + Phase 1/2 separation), `composer.py` (SOW + Client Proposal + `OPEN` validator), and offline tests.
5. **Stage 5 — Human Clarification/Approval Workflow, CLI/Review API & Evaluation Suite:** `workflow.py`, `cli.py`, lightweight review `api.py`, `evaluation.py` (measuring recall, `OPEN` preservation, grounding, and Phase separation), full regression run (Tasks 1, 2, and 3), and `task3_meeting_to_scope/README.md`.
