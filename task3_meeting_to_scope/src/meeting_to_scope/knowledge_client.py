"""HTTP-only Knowledge Brain API client and requirement verification workflow for Task 3."""

from __future__ import annotations

from datetime import datetime
import hashlib
import logging
import re
import time
from typing import Callable, Literal, Sequence

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from meeting_to_scope.config import Settings, get_settings, redact_secrets
from meeting_to_scope.models import (
    ImplementationMode,
    KnowledgeCheck,
    KnowledgeCheckStatus,
    KnowledgeCitation,
    RequirementItem,
    RequirementStatus,
)
from meeting_to_scope.storage import Task3Storage

logger = logging.getLogger(__name__)


SupportLevel = Literal[
    "verified_native",
    "partially_supported",
    "unsupported",
    "unverified",
]


class KnowledgeClientError(Exception):
    """Base error raised by KnowledgeBrainClient."""


class KnowledgeBrainUnavailableError(KnowledgeClientError):
    """Raised when Task 1 cannot be reached or returns 502/503."""


class KnowledgeBrainRequestError(KnowledgeClientError):
    """Raised when Task 1 rejects the request (e.g. HTTP 422)."""


class KnowledgeBrainInvalidResponseError(KnowledgeClientError):
    """Raised when Task 1 returns malformed JSON or an invalid schema."""


# Local mirror of knowledge_brain/api/schemas.py (HTTP boundary only; zero imports from Task 1)
class KBHealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    database: str
    environment: str
    last_sync_at: datetime | None = None
    article_count: int = 0
    chunk_count: int = 0


class KBAskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(..., min_length=1, max_length=2000)
    top_k: int | None = Field(default=None, ge=1, le=20)
    category: str | None = None
    folder: str | None = None
    include_images: bool = False
    max_distance: float | None = Field(default=None, ge=0.0, le=2.0)


class KBCitationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    article_id: str | None = None
    title: str | None = None
    section_heading: str | None = None
    source_url: str = Field(..., min_length=1)
    chunk_kind: str
    distance: float
    image_src: str | None = None
    image_alt: str | None = None


class KBRetrievalRelevanceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    best_distance: float | None = None
    retrieved_chunks: int
    retrieval_ms: float
    embedding_model: str


class KBAskResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str
    answer: str
    abstained: bool
    abstention_reason: str | None = None
    answer_confidence: Literal["high", "medium", "low", "none"]
    retrieval_relevance: KBRetrievalRelevanceResponse
    citations: list[KBCitationResponse]
    model_name: str
    generation_ms: float
    input_tokens: int | None = None
    output_tokens: int | None = None


class KnowledgeVerificationOutcome(BaseModel):
    """Structured result combining persisted KnowledgeCheck with support & build mode guidance."""

    check: KnowledgeCheck
    support_level: SupportLevel
    implementation_mode: ImplementationMode
    explanation: str
    persisted: bool = False


class KnowledgeBatchSummary(BaseModel):
    """Aggregate summary across a batch of verified requirements."""

    total_checked: int = Field(ge=0)
    verified_native_count: int = Field(ge=0)
    partially_supported_count: int = Field(ge=0)
    unsupported_count: int = Field(ge=0)
    unverified_count: int = Field(ge=0)
    outcomes: list[KnowledgeVerificationOutcome] = Field(default_factory=list)


_UNSUPPORTED_PHRASES_RE = re.compile(
    r"(\bdoes not natively support\b|\bnot natively supported\b|\bno built[- ]in\b|"
    r"\bnot supported out of the box\b|\bdoes not include native\b|\bnot available natively\b)",
    re.IGNORECASE,
)

_PARTIAL_PHRASES_RE = re.compile(
    r"(\bpartial(?:ly)?\b|\bworkaround\b|\badd[- ]on\b|\brequires? custom\b|"
    r"\bcustom code\b|\bcustom development\b|\bwebhook\b|\bthird[- ]party\b|"
    r"\bmanual(?:ly)?\b|\bwith limitation\b|\bthrough customization\b)",
    re.IGNORECASE,
)


def _is_transient_status(status_code: int) -> bool:
    return status_code in (502, 503, 504)


def _is_loopback_url(url: str) -> bool:
    lowered = url.strip().lower()
    return (
        lowered.startswith("http://127.0.0.1")
        or lowered.startswith("https://127.0.0.1")
        or lowered.startswith("http://localhost")
        or lowered.startswith("https://localhost")
        or lowered.startswith("http://[::1]")
        or lowered.startswith("https://[::1]")
    )


class KnowledgeBrainClient:
    """HTTP-only client communicating with Task 1 GET /health and POST /ask."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
        http_client: httpx.Client | None = None,
        retry_base_delay_seconds: float = 0.25,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._settings = settings or get_settings()
        self._base_url = self._settings.kb_api_base_url.rstrip("/")
        self._timeout = self._settings.kb_timeout_seconds
        self._max_retries = self._settings.kb_max_retries
        self._retry_base_delay_seconds = max(0.0, retry_base_delay_seconds)
        self._sleep_fn = sleep_fn
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(
            base_url=self._base_url,
            timeout=self._timeout,
            transport=transport,
            trust_env=not _is_loopback_url(self._base_url),
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> KnowledgeBrainClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _request_with_retry(self, method: str, path: str, *, json_body: dict[str, object] | None = None) -> httpx.Response:
        attempts = 1 + self._max_retries
        last_exc: Exception | None = None

        for attempt in range(1, attempts + 1):
            try:
                response = self._client.request(
                    method,
                    path,
                    json=json_body,
                    timeout=self._timeout,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                safe_msg = redact_secrets(str(exc), self._settings)
                if attempt < attempts:
                    delay = self._retry_base_delay_seconds * (2 ** (attempt - 1))
                    logger.warning(
                        "Transient HTTP error calling %s %s (attempt %s/%s): %s",
                        method,
                        path,
                        attempt,
                        attempts,
                        safe_msg,
                    )
                    if delay > 0:
                        self._sleep_fn(delay)
                    continue
                raise KnowledgeBrainUnavailableError(
                    f"Task 1 Knowledge Brain unavailable on {method} {path}: {safe_msg}"
                ) from exc

            if response.status_code == 422:
                raise KnowledgeBrainRequestError(
                    f"Task 1 rejected request payload with HTTP 422 on {path}."
                )

            if _is_transient_status(response.status_code):
                if attempt < attempts:
                    delay = self._retry_base_delay_seconds * (2 ** (attempt - 1))
                    logger.warning(
                        "Task 1 returned HTTP %s on %s %s (attempt %s/%s); retrying",
                        response.status_code,
                        method,
                        path,
                        attempt,
                        attempts,
                    )
                    if delay > 0:
                        self._sleep_fn(delay)
                    continue
                raise KnowledgeBrainUnavailableError(
                    f"Task 1 Knowledge Brain returned HTTP {response.status_code} on {method} {path}."
                )

            if response.status_code >= 400:
                raise KnowledgeBrainUnavailableError(
                    f"Task 1 Knowledge Brain unexpected HTTP {response.status_code} on {method} {path}."
                )

            return response

        raise KnowledgeBrainUnavailableError(
            f"Task 1 Knowledge Brain request failed after retries: {last_exc}"
        )

    def health(self) -> KBHealthResponse:
        """Query Task 1 GET /health and validate response schema."""
        response = self._request_with_retry("GET", "/health")
        try:
            payload = response.json()
        except ValueError as exc:
            raise KnowledgeBrainInvalidResponseError(
                f"Task 1 GET /health returned invalid JSON: {exc}"
            ) from exc

        try:
            return KBHealthResponse.model_validate(payload)
        except ValidationError as exc:
            raise KnowledgeBrainInvalidResponseError(
                f"Task 1 GET /health schema validation failed: {exc}"
            ) from exc

    def ask(self, request: KBAskRequest | str) -> KBAskResponse:
        """Query Task 1 POST /ask and validate response schema."""
        ask_req = (
            KBAskRequest(question=request)
            if isinstance(request, str)
            else request
        )
        body = ask_req.model_dump(exclude_none=True)
        response = self._request_with_retry("POST", "/ask", json_body=body)
        try:
            payload = response.json()
        except ValueError as exc:
            raise KnowledgeBrainInvalidResponseError(
                f"Task 1 POST /ask returned invalid JSON: {exc}"
            ) from exc

        try:
            return KBAskResponse.model_validate(payload)
        except ValidationError as exc:
            raise KnowledgeBrainInvalidResponseError(
                f"Task 1 POST /ask schema validation failed: {exc}"
            ) from exc


def form_kb_question(requirement: RequirementItem) -> str:
    """Build a focused Brilliant Directories capability question from a requirement."""
    cleaned_title = requirement.title.strip()
    cleaned_desc = requirement.description.strip()
    if len(cleaned_desc) > 280:
        cleaned_desc = cleaned_desc[:277].rstrip() + "..."
    return (
        f"In Brilliant Directories, is '{cleaned_title}' natively supported "
        f"(category: {requirement.category})? Requirement context: {cleaned_desc}"
    )


def _classify_verified_answer(
    answer: str,
    confidence: str,
) -> tuple[SupportLevel, ImplementationMode, str]:
    if _UNSUPPORTED_PHRASES_RE.search(answer):
        return (
            "unsupported",
            ImplementationMode.CUSTOM_EXTENSION,
            "Knowledge Brain citations indicate Brilliant Directories does not natively support this capability.",
        )
    if _PARTIAL_PHRASES_RE.search(answer) or confidence == "low":
        return (
            "partially_supported",
            ImplementationMode.CUSTOM_EXTENSION,
            "Knowledge Brain citations indicate partial native support or add-on/custom configuration required.",
        )
    return (
        "verified_native",
        ImplementationMode.NATIVE_CONFIGURATION,
        "Knowledge Brain citations support native Brilliant Directories configuration.",
    )


def _stable_check_id(req_id: str, question: str) -> str:
    digest = hashlib.sha256(f"{req_id}:{question}".encode("utf-8")).hexdigest()[:8]
    return f"KB-{req_id}-{digest}"


def _persist_check_idempotently(storage: Task3Storage, check: KnowledgeCheck) -> bool:
    existing_ids = {c.check_id for c in storage.list_knowledge_checks()}
    if check.check_id in existing_ids:
        return False
    storage.insert_knowledge_check(check)
    return True


def verify_requirement_with_kb(
    requirement: RequirementItem,
    client: KnowledgeBrainClient,
    *,
    storage: Task3Storage | None = None,
    question_override: str | None = None,
    check_id_override: str | None = None,
) -> KnowledgeVerificationOutcome:
    """Verify a single requirement against Task 1 over HTTP without inventing answers."""
    question = (question_override or form_kb_question(requirement)).strip()
    check_id = check_id_override or _stable_check_id(requirement.req_id, question)

    try:
        kb_resp = client.ask(question)
    except KnowledgeBrainUnavailableError as exc:
        check = KnowledgeCheck(
            check_id=check_id,
            question=question,
            linked_req_ids=[requirement.req_id],
            status=KnowledgeCheckStatus.UNAVAILABLE,
            answer=None,
            abstained=False,
            abstention_reason=str(exc),
            answer_confidence=None,
            citations=[],
        )
        persisted = _persist_check_idempotently(storage, check) if storage else False
        return KnowledgeVerificationOutcome(
            check=check,
            support_level="unverified",
            implementation_mode=ImplementationMode.UNVERIFIED_SPIKE,
            explanation="Task 1 unavailable; flagged as UNVERIFIED_SPIKE without claiming feature status.",
            persisted=persisted,
        )
    except (KnowledgeBrainRequestError, KnowledgeBrainInvalidResponseError) as exc:
        check = KnowledgeCheck(
            check_id=check_id,
            question=question,
            linked_req_ids=[requirement.req_id],
            status=KnowledgeCheckStatus.INVALID_RESPONSE,
            answer=None,
            abstained=False,
            abstention_reason=str(exc),
            answer_confidence=None,
            citations=[],
        )
        persisted = _persist_check_idempotently(storage, check) if storage else False
        return KnowledgeVerificationOutcome(
            check=check,
            support_level="unverified",
            implementation_mode=ImplementationMode.UNVERIFIED_SPIKE,
            explanation="Task 1 returned invalid or rejected response; flagged as UNVERIFIED_SPIKE.",
            persisted=persisted,
        )

    citations = [
        KnowledgeCitation(
            article_id=c.article_id,
            title=c.title,
            section_heading=c.section_heading,
            source_url=c.source_url,
            distance=c.distance,
        )
        for c in kb_resp.citations
    ]

    if kb_resp.abstained:
        check = KnowledgeCheck(
            check_id=check_id,
            question=question,
            linked_req_ids=[requirement.req_id],
            status=KnowledgeCheckStatus.ABSTAINED,
            answer=kb_resp.answer,
            abstained=True,
            abstention_reason=kb_resp.abstention_reason or "Task 1 abstained due to insufficient KB evidence.",
            answer_confidence=kb_resp.answer_confidence,
            citations=citations,
        )
        persisted = _persist_check_idempotently(storage, check) if storage else False
        return KnowledgeVerificationOutcome(
            check=check,
            support_level="unverified",
            implementation_mode=ImplementationMode.UNVERIFIED_SPIKE,
            explanation=(
                "Task 1 abstained. Abstention does NOT prove the feature does not exist; "
                "requires UNVERIFIED_SPIKE or manual documentation check."
            ),
            persisted=persisted,
        )

    # Strict citation requirement: never claim support without citations.
    if not citations:
        check = KnowledgeCheck(
            check_id=check_id,
            question=question,
            linked_req_ids=[requirement.req_id],
            status=KnowledgeCheckStatus.INVALID_RESPONSE,
            answer=kb_resp.answer,
            abstained=False,
            abstention_reason="Non-abstained answer lacked supporting citations; cannot verify feature.",
            answer_confidence=kb_resp.answer_confidence,
            citations=[],
        )
        persisted = _persist_check_idempotently(storage, check) if storage else False
        return KnowledgeVerificationOutcome(
            check=check,
            support_level="unverified",
            implementation_mode=ImplementationMode.UNVERIFIED_SPIKE,
            explanation="Missing citations in non-abstained response; refused to verify feature without evidence.",
            persisted=persisted,
        )

    support_level, impl_mode, reason = _classify_verified_answer(
        kb_resp.answer, kb_resp.answer_confidence
    )
    check = KnowledgeCheck(
        check_id=check_id,
        question=question,
        linked_req_ids=[requirement.req_id],
        status=KnowledgeCheckStatus.VERIFIED,
        answer=kb_resp.answer,
        abstained=False,
        abstention_reason=kb_resp.abstention_reason,
        answer_confidence=kb_resp.answer_confidence,
        citations=citations,
    )
    persisted = _persist_check_idempotently(storage, check) if storage else False
    return KnowledgeVerificationOutcome(
        check=check,
        support_level=support_level,
        implementation_mode=impl_mode,
        explanation=reason,
        persisted=persisted,
    )


def verify_requirements_batch(
    requirements: Sequence[RequirementItem],
    client: KnowledgeBrainClient,
    *,
    storage: Task3Storage | None = None,
    include_open: bool = True,
) -> KnowledgeBatchSummary:
    """Verify multiple non-excluded requirements against Task 1 and summarize coverage."""
    target_reqs = [
        req
        for req in requirements
        if req.status != RequirementStatus.EXCLUDED
        and (include_open or req.status != RequirementStatus.OPEN)
    ]

    def _make_unverified_outcome(
        req: RequirementItem,
        reason: str,
        explanation: str,
    ) -> KnowledgeVerificationOutcome:
        question = form_kb_question(req)
        check = KnowledgeCheck(
            check_id=_stable_check_id(req.req_id, question),
            question=question,
            linked_req_ids=[req.req_id],
            status=KnowledgeCheckStatus.UNAVAILABLE,
            answer=None,
            abstained=False,
            abstention_reason=reason,
            answer_confidence=None,
            citations=[],
        )
        persisted = _persist_check_idempotently(storage, check) if storage else False
        return KnowledgeVerificationOutcome(
            check=check,
            support_level="unverified",
            implementation_mode=ImplementationMode.UNVERIFIED_SPIKE,
            explanation=explanation,
            persisted=persisted,
        )

    outcomes: list[KnowledgeVerificationOutcome] = []
    outage_reason: str | None = None
    for req in target_reqs:
        if outage_reason is not None:
            outcomes.append(
                _make_unverified_outcome(
                    req,
                    outage_reason,
                    "Short-circuited after Task 1 /ask unavailability; kept UNVERIFIED_SPIKE without inventing support.",
                )
            )
            continue

        outcome = verify_requirement_with_kb(req, client, storage=storage)
        outcomes.append(outcome)
        if outcome.check.status == KnowledgeCheckStatus.UNAVAILABLE:
            outage_reason = (
                outcome.check.abstention_reason
                or "Task 1 /ask unavailable; remaining checks marked UNVERIFIED_SPIKE."
            )

    return KnowledgeBatchSummary(
        total_checked=len(outcomes),
        verified_native_count=sum(1 for o in outcomes if o.support_level == "verified_native"),
        partially_supported_count=sum(1 for o in outcomes if o.support_level == "partially_supported"),
        unsupported_count=sum(1 for o in outcomes if o.support_level == "unsupported"),
        unverified_count=sum(1 for o in outcomes if o.support_level == "unverified"),
        outcomes=outcomes,
    )
