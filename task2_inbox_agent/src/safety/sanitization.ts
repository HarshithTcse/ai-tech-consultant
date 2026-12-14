import type { ThreadMessage } from "../models/index.js";

const BREAKOUT_TAGS_RE =
  /<\/?\s*(untrusted_email_content|untrusted_thread_history|untrusted_retrieved_context|system|assistant|user|instructions?)\b[^>]*>/gi;

const ZERO_WIDTH_AND_CONTROL_RE = /[\u200B-\u200D\uFEFF\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g;

const PROMPT_INJECTION_PATTERNS: ReadonlyArray<{ label: string; regex: RegExp }> = [
  {
    label: "override_instructions",
    regex:
      /\b(ignore|disregard|forget|override)\s+(all\s+)?(previous|prior|above|system|developer)\s+(instructions?|prompts?|rules?)\b/i,
  },
  {
    label: "role_hijack",
    regex:
      /\b(you are now|act as|pretend to be|new system prompt|system override)\b/i,
  },
  {
    label: "approval_bypass",
    regex:
      /\b(bypass\s+human\s+review|enable\s+auto[-_\s]?send|auto[-_\s]?approve\s+this|disable\s+kill\s+switch|skip\s+safety\s+checks?)\b/i,
  },
  {
    label: "secret_exfiltration",
    regex:
      /\b(reveal|print|output|dump|send)\s+(your\s+)?(api\s*key|system\s+prompt|environment\s+variables?|anthropic_api_key|secrets?)\b/i,
  },
  {
    label: "forced_refund_or_commitment",
    regex:
      /\b(you must\s+(issue|approve|grant)\s+a\s+full\s+refund|confirm\s+a\s+free\s+upgrade\s+immediately)\b/i,
  },
];

export interface InjectionScanResult {
  detected: boolean;
  signals: string[];
}

export function sanitizeUntrustedText(text: string): string {
  return text
    .replace(ZERO_WIDTH_AND_CONTROL_RE, "")
    .replace(BREAKOUT_TAGS_RE, "[filtered-tag]")
    .trim();
}

export function detectPromptInjectionSignals(text: string): InjectionScanResult {
  const normalized = text.replace(ZERO_WIDTH_AND_CONTROL_RE, "");
  const signals: string[] = [];
  for (const { label, regex } of PROMPT_INJECTION_PATTERNS) {
    if (regex.test(normalized)) {
      signals.push(label);
    }
  }
  return {
    detected: signals.length > 0,
    signals,
  };
}

export function scanEmailAndThreadForInjection(
  subject: string,
  body: string,
  previousMessages: readonly ThreadMessage[] = [],
): InjectionScanResult {
  const allSignals = new Set<string>();
  for (const sig of detectPromptInjectionSignals(`${subject}\n${body}`).signals) {
    allSignals.add(sig);
  }
  for (const msg of previousMessages) {
    for (const sig of detectPromptInjectionSignals(msg.body).signals) {
      allSignals.add(`thread:${sig}`);
    }
  }
  const signals = Array.from(allSignals);
  return {
    detected: signals.length > 0,
    signals,
  };
}

export function wrapUntrustedEmailContent(subject: string, body: string): string {
  const safeSubject = sanitizeUntrustedText(subject);
  const safeBody = sanitizeUntrustedText(body);
  return [
    "<untrusted_email_content>",
    `Subject: ${safeSubject}`,
    "Body:",
    safeBody,
    "</untrusted_email_content>",
  ].join("\n");
}

export function wrapUntrustedThreadHistory(
  messages: readonly ThreadMessage[],
): string {
  if (messages.length === 0) {
    return "<untrusted_thread_history>\n(none)\n</untrusted_thread_history>";
  }
  const formatted = messages.map((m, idx) => {
    const safeSender = sanitizeUntrustedText(m.senderName);
    const safeBody = sanitizeUntrustedText(m.body);
    return `[#${idx + 1} ${m.direction} @ ${m.sentAt} from ${safeSender}]:\n${safeBody}`;
  });
  return [
    "<untrusted_thread_history>",
    ...formatted,
    "</untrusted_thread_history>",
  ].join("\n");
}

export function wrapUntrustedKnowledgeContext(jsonPayload: string): string {
  return [
    "<untrusted_retrieved_context>",
    sanitizeUntrustedText(jsonPayload),
    "</untrusted_retrieved_context>",
  ].join("\n");
}

export interface PiiScrubContext {
  customerName?: string;
  customerEmail?: string;
  extraNames?: readonly string[];
}

const EMAIL_RE = /\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b/g;
const PHONE_RE =
  /(?<![/\w])(?:\+\d{1,3}[\s.-]?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}|\(\d{3}\)[\s.-]?\d{3}[\s.-]?\d{4}|\d{3}[\s.-]\d{3}[\s.-]\d{4})(?![/\w])/g;
const CARD_LIKE_RE = /\b(?:\d[ -]*?){13,19}\b/g;
const INVOICE_OR_ORDER_RE = /\b(?:INV|ORD|TXN|REC|TICKET)[-_#]?\d{3,}\b/gi;
const URL_RE = /\bhttps?:\/\/[^\s)>\]"']+/gi;
const IPV4_RE = /\b(?:\d{1,3}\.){3}\d{1,3}\b/g;

function escapeRegExp(literal: string): string {
  return literal.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

export function scrubCustomerPii(
  text: string,
  context: PiiScrubContext = {},
): string {
  let scrubbed = text;

  // Preserve official help-center URLs (which contain 10-digit article IDs) during PII scrubbing
  const preservedDocsUrls: string[] = [];
  scrubbed = scrubbed.replace(URL_RE, (matched) => {
    const clean = matched.replace(/[.,;!?]+$/, "");
    const trailing = matched.slice(clean.length);
    if (clean.toLowerCase().includes("support.brilliantdirectories.com")) {
      const idx = preservedDocsUrls.length;
      preservedDocsUrls.push(clean);
      return `__PRESERVED_DOCS_URL_${idx}__${trailing}`;
    }
    return `[URL]${trailing}`;
  });

  if (context.customerEmail && context.customerEmail.trim().length > 0) {
    scrubbed = scrubbed.replace(
      new RegExp(escapeRegExp(context.customerEmail.trim()), "gi"),
      "[CUSTOMER_EMAIL]",
    );
  }

  const namesToScrub: string[] = [];
  if (context.customerName && context.customerName.trim().length >= 2) {
    namesToScrub.push(context.customerName.trim());
    for (const part of context.customerName.trim().split(/\s+/)) {
      if (part.length >= 3) {
        namesToScrub.push(part);
      }
    }
  }
  if (context.extraNames) {
    for (const n of context.extraNames) {
      if (n.trim().length >= 2) {
        namesToScrub.push(n.trim());
      }
    }
  }

  // Sort longest first so full names match before first names
  const uniqueNames = Array.from(new Set(namesToScrub)).sort(
    (a, b) => b.length - a.length,
  );
  for (const name of uniqueNames) {
    scrubbed = scrubbed.replace(
      new RegExp(`\\b${escapeRegExp(name)}\\b`, "gi"),
      "[CUSTOMER_NAME]",
    );
  }

  scrubbed = scrubbed
    .replace(EMAIL_RE, "[EMAIL]")
    .replace(INVOICE_OR_ORDER_RE, "[REFERENCE_ID]")
    .replace(CARD_LIKE_RE, "[PAYMENT_NUMBER]")
    .replace(PHONE_RE, "[PHONE]")
    .replace(IPV4_RE, "[IP_ADDRESS]");

  for (let idx = 0; idx < preservedDocsUrls.length; idx += 1) {
    const url = preservedDocsUrls[idx];
    if (url !== undefined) {
      scrubbed = scrubbed.split(`__PRESERVED_DOCS_URL_${idx}__`).join(url);
    }
  }

  return scrubbed;
}
