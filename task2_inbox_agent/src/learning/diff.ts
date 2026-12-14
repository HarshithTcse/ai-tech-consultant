import { scrubCustomerPii, type PiiScrubContext } from "../safety/index.js";

export interface DiffAnalysis {
  changed: boolean;
  summary: string;
  addedLines: string[];
  removedLines: string[];
  inferredCorrections: string[];
  inferredPreferences: string[];
}

function normalizeLines(text: string): string[] {
  return text
    .replace(/\r\n/g, "\n")
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
}

export function analyzeReplyDiff(
  originalText: string,
  finalText: string,
  piiContext: PiiScrubContext,
): DiffAnalysis {
  const scrubbedOrig = scrubCustomerPii(originalText, piiContext);
  const scrubbedFinal = scrubCustomerPii(finalText, piiContext);

  if (scrubbedOrig.trim() === scrubbedFinal.trim()) {
    return {
      changed: false,
      summary: "No textual changes between original draft and final reply.",
      addedLines: [],
      removedLines: [],
      inferredCorrections: [],
      inferredPreferences: [],
    };
  }

  const origLines = normalizeLines(scrubbedOrig);
  const finalLines = normalizeLines(scrubbedFinal);

  const origSet = new Set(origLines);
  const finalSet = new Set(finalLines);

  const removedLines = origLines.filter((l) => !finalSet.has(l));
  const addedLines = finalLines.filter((l) => !origSet.has(l));

  const corrections: string[] = [];
  const preferences: string[] = [];

  const origWords = scrubbedOrig.trim().split(/\s+/).length;
  const finalWords = scrubbedFinal.trim().split(/\s+/).length;
  if (finalWords < origWords * 0.75) {
    preferences.push("Prefer shorter, more concise replies.");
  } else if (finalWords > origWords * 1.3) {
    preferences.push("Include fuller step-by-step detail in replies.");
  }

  const empathyRegex = /\b(sorry|apologize|understand|frustrating|inconvenience)\b/i;
  if (!empathyRegex.test(scrubbedOrig) && empathyRegex.test(scrubbedFinal)) {
    preferences.push("Open with stronger empathy and acknowledgment of customer impact.");
    corrections.push("Added empathetic acknowledgment missing in original draft.");
  }

  const followUpRegex = /\?/g;
  const origQuestions = (scrubbedOrig.match(followUpRegex) ?? []).length;
  const finalQuestions = (scrubbedFinal.match(followUpRegex) ?? []).length;
  if (finalQuestions > origQuestions) {
    preferences.push("Ask clear clarifying follow-up questions when details are missing.");
    corrections.push("Added clarifying follow-up question(s) in final reply.");
  }

  if (/step\s*1|\b1\.\s+/i.test(scrubbedFinal) && !/step\s*1|\b1\.\s+/i.test(scrubbedOrig)) {
    preferences.push("Format instructions as numbered steps for readability.");
  }

  if (/support\.brilliantdirectories\.com/i.test(scrubbedFinal) && !/support\.brilliantdirectories\.com/i.test(scrubbedOrig)) {
    corrections.push("Included direct official help-center reference link.");
    preferences.push("Include relevant official help-center article link when helpful.");
  }

  if (corrections.length === 0) {
    corrections.push(
      `Human edited ${removedLines.length} line(s) and added ${addedLines.length} line(s).`,
    );
  }

  const summaryParts: string[] = [
    `Removed ${removedLines.length} line(s), added ${addedLines.length} line(s) (words: ${origWords} -> ${finalWords}).`,
  ];
  if (removedLines.length > 0) {
    summaryParts.push(`Removed: "${removedLines.slice(0, 2).join(" | ")}"`);
  }
  if (addedLines.length > 0) {
    summaryParts.push(`Added: "${addedLines.slice(0, 2).join(" | ")}"`);
  }

  return {
    changed: true,
    summary: summaryParts.join(" "),
    addedLines,
    removedLines,
    inferredCorrections: corrections,
    inferredPreferences: Array.from(new Set(preferences)),
  };
}

export function extractPreferencesFromCustomReply(
  replyText: string,
  piiContext: PiiScrubContext,
): { corrections: string[]; preferences: string[] } {
  const scrubbed = scrubCustomerPii(replyText, piiContext);
  const preferences: string[] = [];

  if (/\b(sorry|apologize|understand|appreciate your patience)\b/i.test(scrubbed)) {
    preferences.push("Lead with empathetic, polite acknowledgment.");
  }
  if (/\b1\.\s+|\n-\s+/m.test(scrubbed)) {
    preferences.push("Use structured bullet or numbered steps.");
  }
  if (/\?/.test(scrubbed)) {
    preferences.push("Request missing information directly with concise questions.");
  }
  if (/support\.brilliantdirectories\.com/i.test(scrubbed)) {
    preferences.push("Reference official help-center URLs when applicable.");
  }
  if (preferences.length === 0) {
    preferences.push("Match the human agent's concise, natural company tone.");
  }

  return {
    corrections: ["Human bypassed AI draft and authored an independent reply."],
    preferences: Array.from(new Set(preferences)),
  };
}
