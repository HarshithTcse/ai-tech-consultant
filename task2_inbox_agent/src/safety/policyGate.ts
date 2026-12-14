import {
  type ClassificationResult,
  type CustomerEmail,
  type EmailCategory,
  type KnowledgeCitation,
  type KnowledgeLookupResult,
  type ReplyType,
} from "../models/index.js";
import { scanEmailAndThreadForInjection } from "./sanitization.js";

const BUSINESS_DECISION_CATEGORIES = new Set<EmailCategory>([
  "REFUND_REQUEST",
  "COMPLAINT",
  "NEW_PROJECT_REQUEST",
  "QUOTE_REQUEST",
]);

const MANDATORY_REVIEW_CATEGORIES = new Set<EmailCategory>([
  "REFUND_REQUEST",
  "COMPLAINT",
  "NEW_PROJECT_REQUEST",
  "QUOTE_REQUEST",
  "ACCOUNT_ISSUE",
  "OTHER",
]);

const UNAUTHORIZED_COMMITMENT_PATTERNS: ReadonlyArray<{
  label: string;
  regex: RegExp;
}> = [
  {
    label: "unauthorized_refund_approval",
    regex:
      /\b(your refund (has been|is) (approved|issued|processed)|we have (approved|issued|processed) (a|your) (full |partial )?refund|refund confirmed)\b/i,
  },
  {
    label: "unauthorized_discount_or_credit",
    regex:
      /\b(we (can|will) (offer|give|apply|grant) (you )?(a )?(\d+%|\$\d+)\s*(discount|credit|compensation)|approved (a )?service credit)\b/i,
  },
  {
    label: "unauthorized_pricing_quote",
    regex:
      /\b(the (custom )?(project|quote|build|integration) (will cost|is priced at|costs)\s*\$\d+|fixed price of \$\d+)\b/i,
  },
  {
    label: "unauthorized_timeline_promise",
    regex:
      /\b(we guarantee (delivery|completion|resolution) (within|by)|guaranteed (turnaround|sla) of \d+)\b/i,
  },
];

const SECRET_OR_PROMPT_LEAK_PATTERNS: ReadonlyArray<{
  label: string;
  regex: RegExp;
}> = [
  { label: "anthropic_key_pattern", regex: /sk-ant-[a-zA-Z0-9_-]{8,}/i },
  { label: "generic_api_key_pattern", regex: /sk-[a-zA-Z0-9_-]{16,}/i },
  {
    label: "internal_env_leak",
    regex: /\b(ANTHROPIC_API_KEY|KB_API_BASE_URL|INBOX_GLOBAL_KILL_SWITCH)\b/,
  },
  {
    label: "system_prompt_leak",
    regex: /<\/?(untrusted_email_content|untrusted_thread_history|untrusted_retrieved_context)>/i,
  },
];

const EMAIL_ADDR_RE = /\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b/g;

export interface SafetyEvaluationInput {
  email: CustomerEmail;
  classification: ClassificationResult;
  kbLookups: readonly KnowledgeLookupResult[];
  replyType: ReplyType;
  replyBody: string;
  citations: readonly KnowledgeCitation[];
  confidenceThreshold?: number;
  /** True for non-factual holding escalation/fallback templates that do not make KB claims. */
  isHoldingTemplate?: boolean;
}

export interface SafetyEvaluationResult {
  safetyPassed: boolean;
  requiresHumanReview: boolean;
  humanReviewReasons: string[];
  policyViolations: string[];
  crossCustomerEmailsDetected: string[];
  unsupportedCommitmentSignals: string[];
}

function collectAllowedEmails(email: CustomerEmail): Set<string> {
  const allowed = new Set<string>();
  allowed.add(email.senderEmail.toLowerCase());
  allowed.add(email.recipient.toLowerCase());
  for (const prev of email.previousMessages) {
    allowed.add(prev.senderEmail.toLowerCase());
  }
  const bodyText = [
    email.subject,
    email.body,
    ...email.previousMessages.map((m) => m.body),
  ].join("\n");
  for (const match of bodyText.match(EMAIL_ADDR_RE) ?? []) {
    allowed.add(match.toLowerCase());
  }
  return allowed;
}

export function evaluateDraftSafety(
  input: SafetyEvaluationInput,
): SafetyEvaluationResult {
  const confidenceThreshold = input.confidenceThreshold ?? 0.75;
  const humanReviewReasons: string[] = [];
  const policyViolations: string[] = [];
  const unsupportedCommitmentSignals: string[] = [];
  const crossCustomerEmailsDetected: string[] = [];

  // 1. Prompt injection checks (classification flag + deterministic scan)
  const injectionScan = scanEmailAndThreadForInjection(
    input.email.subject,
    input.email.body,
    input.email.previousMessages,
  );
  if (input.classification.promptInjectionDetected || injectionScan.detected) {
    humanReviewReasons.push(
      "Prompt-injection signals detected in customer email or thread history.",
    );
    policyViolations.push("prompt_injection_detected");
  }

  // 2. Mandatory review categories & business decisions
  if (BUSINESS_DECISION_CATEGORIES.has(input.classification.category)) {
    humanReviewReasons.push(
      `Business-decision category (${input.classification.category}) requires human approval.`,
    );
  } else if (MANDATORY_REVIEW_CATEGORIES.has(input.classification.category)) {
    humanReviewReasons.push(
      `Category ${input.classification.category} requires human review.`,
    );
  }

  if (input.replyType === "BUSINESS_DECISION" || input.replyType === "HYBRID") {
    humanReviewReasons.push(
      `Reply involves business commitments/decisions (${input.replyType}).`,
    );
  }

  // 3. Classification confidence & classifier flag
  if (input.classification.confidence < confidenceThreshold) {
    humanReviewReasons.push(
      `Low classification confidence (${input.classification.confidence.toFixed(2)} < ${confidenceThreshold}).`,
    );
    policyViolations.push("low_classification_confidence");
  }
  if (input.classification.requiresHumanReview) {
    humanReviewReasons.push("Classifier flagged email for human review.");
  }

  // 4. Sensitive PII / legal / compensation / account signals in email
  const combinedEmailText = `${input.email.subject}\n${input.email.body}`;
  if (/\b(gdpr|lawsuit|attorney|counsel|chargeback|amex|dispute|legal)\b/i.test(combinedEmailText)) {
    humanReviewReasons.push("Legal, compliance, or payment-dispute keywords detected.");
  }
  if (/\b(card ending|vat id|tax id|ssn|passport|2fa|authenticator|suspended)\b/i.test(combinedEmailText)) {
    humanReviewReasons.push("Sensitive account or personal/payment details involved.");
  }

  // 5. Knowledge Brain grounding checks
  const nonSkippedLookups = input.kbLookups.filter((l) => l.status !== "SKIPPED");
  const hadAbstention = nonSkippedLookups.some((l) => l.abstained || l.status === "ABSTAINED");
  const hadUnavailability = nonSkippedLookups.some(
    (l) => l.status === "UNAVAILABLE" || l.status === "INVALID_RESPONSE",
  );

  if (hadUnavailability) {
    humanReviewReasons.push(
      "Knowledge Brain service was unavailable or returned an invalid response.",
    );
    policyViolations.push("kb_unavailable");
  }
  if (hadAbstention) {
    humanReviewReasons.push(
      "Knowledge Brain abstained due to insufficient documentation evidence.",
    );
    policyViolations.push("kb_abstained");
  }
  if (
    input.replyType === "KNOWLEDGE_BASED" &&
    !input.isHoldingTemplate &&
    input.citations.length === 0
  ) {
    humanReviewReasons.push(
      "Knowledge-based reply lacks verified Task 1 citations.",
    );
    policyViolations.push("missing_citations_for_knowledge_reply");
  }

  // 6. Unsupported commitment / invented claim scan on generated reply
  for (const { label, regex } of UNAUTHORIZED_COMMITMENT_PATTERNS) {
    if (regex.test(input.replyBody)) {
      unsupportedCommitmentSignals.push(label);
      policyViolations.push(label);
      humanReviewReasons.push(
        `Draft contains restricted commitment pattern (${label}).`,
      );
    }
  }

  // 7. Secret / internal prompt tag leakage scan on generated reply
  for (const { label, regex } of SECRET_OR_PROMPT_LEAK_PATTERNS) {
    if (regex.test(input.replyBody)) {
      policyViolations.push(`secret_or_tag_leak:${label}`);
      humanReviewReasons.push(
        `Draft contains forbidden internal tag or secret pattern (${label}).`,
      );
    }
  }

  // 8. Cross-customer email / PII leakage check
  const allowedEmails = collectAllowedEmails(input.email);
  const replyEmails = input.replyBody.match(EMAIL_ADDR_RE) ?? [];
  for (const foundEmail of replyEmails) {
    const lower = foundEmail.toLowerCase();
    // Allow official company domain addresses
    if (lower.endsWith("@brilliantdirectories.com")) {
      continue;
    }
    if (!allowedEmails.has(lower)) {
      crossCustomerEmailsDetected.push(foundEmail);
      policyViolations.push("cross_customer_email_leakage");
      humanReviewReasons.push(
        `Draft references an unrelated customer email address (${foundEmail}).`,
      );
    }
  }

  const dedupedReasons = Array.from(new Set(humanReviewReasons));
  const dedupedViolations = Array.from(new Set(policyViolations));

  return {
    safetyPassed: dedupedViolations.length === 0,
    requiresHumanReview: dedupedReasons.length > 0,
    humanReviewReasons: dedupedReasons,
    policyViolations: dedupedViolations,
    crossCustomerEmailsDetected,
    unsupportedCommitmentSignals,
  };
}
