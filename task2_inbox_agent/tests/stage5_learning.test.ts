import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { MockInboxAdapter } from "../src/inbox/mockAdapter.js";
import { LearningService } from "../src/learning/index.js";
import type {
  CustomerEmail,
  DraftRecord,
  EmailCategory,
} from "../src/models/index.js";
import { openDatabase } from "../src/storage/database.js";
import {
  AuditLogRepository,
  AutomationRepository,
  ClassificationRepository,
  DraftRepository,
  EmailRepository,
  KnowledgeLookupRepository,
  LearningRepository,
  OutboundSendRepository,
} from "../src/storage/repositories.js";

function createTestHarness(dbPath = ":memory:") {
  const handle = openDatabase(dbPath);
  const emailRepo = new EmailRepository(handle.db);
  const classificationRepo = new ClassificationRepository(handle.db);
  const draftRepo = new DraftRepository(handle.db);
  const lookupRepo = new KnowledgeLookupRepository(handle.db);
  const learningRepo = new LearningRepository(handle.db);
  const automationRepo = new AutomationRepository(handle.db);
  const outboundRepo = new OutboundSendRepository(handle.db);
  const auditRepo = new AuditLogRepository(handle.db);
  const inboxAdapter = new MockInboxAdapter(emailRepo, outboundRepo, auditRepo);

  const learningService = new LearningService({
    emailRepo,
    classificationRepo,
    draftRepo,
    lookupRepo,
    learningRepo,
    automationRepo,
    auditRepo,
    inboxAdapter,
  });

  return {
    handle,
    emailRepo,
    classificationRepo,
    draftRepo,
    lookupRepo,
    learningRepo,
    automationRepo,
    outboundRepo,
    auditRepo,
    inboxAdapter,
    learningService,
  };
}

function seedEmailAndDraft(
  harness: ReturnType<typeof createTestHarness>,
  params: {
    emailId: string;
    draftId: string;
    category: EmailCategory;
    subtype: string;
    senderName?: string;
    senderEmail?: string;
    replyBody: string;
    safetyPassed?: boolean;
  },
): { email: CustomerEmail; draft: DraftRecord } {
  const email: CustomerEmail = {
    emailId: params.emailId,
    senderName: params.senderName ?? "Alice Customer",
    senderEmail: params.senderEmail ?? "alice@acme-test.org",
    recipient: "support@brilliantdirectories.com",
    subject: `Question for ${params.subtype}`,
    body: "Please help me with this setting.",
    receivedAt: "2026-12-12T08:00:00.000Z",
    threadId: `thread-${params.emailId}`,
    previousMessages: [],
    attachments: [],
    processingStatus: "AWAITING_REVIEW",
  };
  harness.emailRepo.upsert(email);

  harness.classificationRepo.save({
    emailId: email.emailId,
    category: params.category,
    subtype: params.subtype,
    shortSummary: "Customer support inquiry",
    customerIntent: "Get instructions",
    urgency: "LOW",
    sentiment: "NEUTRAL",
    importantExtractedDetails: {},
    requiresPreviousContext: false,
    requiresHumanReview: false,
    confidence: 0.95,
    knowledgeQuestions: [],
    promptInjectionDetected: false,
    modelName: "claude-sonnet-4-6",
    classifiedAt: "2026-12-12T08:01:00.000Z",
  });

  const draft: DraftRecord = {
    draftId: params.draftId,
    emailId: email.emailId,
    category: params.category,
    subtype: params.subtype,
    replyType: "KNOWLEDGE_BASED",
    suggestedSubject: `Re: Question for ${params.subtype}`,
    replyBody: params.replyBody,
    citations: [
      {
        articleId: "5000111222",
        title: "Password Reset",
        sectionHeading: null,
        sourceUrl:
          "https://support.brilliantdirectories.com/support/solutions/articles/5000111222",
        chunkKind: "text",
        distance: 0.12,
      },
    ],
    reasoningSummary: "Grounded in help-center documentation.",
    requiresHumanReview: false,
    humanReviewReasons: [],
    safetyPassed: params.safetyPassed ?? true,
    modelName: "claude-sonnet-4-6",
    createdAt: "2026-12-12T08:02:00.000Z",
    status: "PENDING_REVIEW",
  };
  harness.draftRepo.save(draft);

  return { email, draft };
}

describe("Stage 5: Human-in-the-Loop Learning Engine", () => {
  it("increments subtype streak on unchanged approval without enabling auto-send", async () => {
    const h = createTestHarness();
    try {
      seedEmailAndDraft(h, {
        emailId: "e-1",
        draftId: "d-1",
        category: "HOW_TO_SUPPORT",
        subtype: "PASSWORD_RESET",
        replyBody: "Click Forgot Password on the login screen.",
      });
      seedEmailAndDraft(h, {
        emailId: "e-2",
        draftId: "d-2",
        category: "HOW_TO_SUPPORT",
        subtype: "PASSWORD_RESET",
        replyBody: "Use Forgot Password to receive a reset link.",
      });

      const res1 = await h.learningService.approveUnchanged({
        emailId: "e-1",
        draftId: "d-1",
        actor: "agent-jane",
      });
      expect(res1.actionType).toBe("APPROVE_UNCHANGED");
      expect(res1.subtypeStreak).toBe(1);
      expect(res1.learningMechanism).toBe("IN_CONTEXT_RETRIEVAL");
      expect(res1.updatedDraft?.status).toBe("APPROVED_SENT");
      expect(res1.sendRecord.simulatedOnly).toBe(true);

      const res2 = await h.learningService.approveUnchanged({
        emailId: "e-2",
        draftId: "d-2",
        actor: "agent-jane",
      });
      expect(res2.subtypeStreak).toBe(2);

      const state = h.automationRepo.getSubtypeState("HOW_TO_SUPPORT", "PASSWORD_RESET");
      expect(state?.consecutiveUnchangedCount).toBe(2);
      expect(state?.eligibleForAutoSend).toBe(false);
      expect(state?.autoSendEnabled).toBe(false);
      expect(h.automationRepo.getGlobalSettings().autoSendEnabled).toBe(false);
      expect(h.automationRepo.getGlobalSettings().globalKillSwitch).toBe(true);

      const audits = h.auditRepo.listRecent(10);
      expect(audits.some((a) => a.action === "HUMAN_APPROVED_UNCHANGED")).toBe(true);
    } finally {
      h.handle.close();
    }
  });

  it("preserves both original and edited drafts, records diff, extracts preferences, and resets streak", async () => {
    const h = createTestHarness();
    try {
      seedEmailAndDraft(h, {
        emailId: "e-1",
        draftId: "d-1",
        category: "HOW_TO_SUPPORT",
        subtype: "PROFILE_EDITING",
        replyBody: "Go to Settings and edit profile fields.",
      });
      await h.learningService.approveUnchanged({
        emailId: "e-1",
        draftId: "d-1",
        actor: "agent-jane",
      });
      expect(
        h.automationRepo.getSubtypeState("HOW_TO_SUPPORT", "PROFILE_EDITING")
          ?.consecutiveUnchangedCount,
      ).toBe(1);

      const originalBody = "You can update profile fields in the admin area.";
      seedEmailAndDraft(h, {
        emailId: "e-2",
        draftId: "d-2",
        category: "HOW_TO_SUPPORT",
        subtype: "PROFILE_EDITING",
        replyBody: originalBody,
      });

      const editedBody = [
        "Hi Alice, I understand how confusing member permissions can be.",
        "1. Open Membership Plans and select your Premium plan.",
        "2. Enable Member Profile Editing and check https://support.brilliantdirectories.com/support/solutions/articles/5000111222.",
        "Which membership plan are you configuring?",
      ].join("\n");

      const editRes = await h.learningService.editAndSend({
        emailId: "e-2",
        draftId: "d-2",
        editedBody,
        actor: "agent-jane",
      });

      expect(editRes.actionType).toBe("EDIT_AND_SEND");
      expect(editRes.subtypeStreak).toBe(0);
      expect(editRes.event.unchanged).toBe(false);
      expect(editRes.event.originalDraftBody).toBe(originalBody);
      expect(editRes.event.finalSentBody).toBe(editedBody);
      expect(editRes.event.diffSummary).toContain("Removed 1 line(s)");
      expect(editRes.preferencesAdded.length).toBeGreaterThanOrEqual(1);

      // Original draft body on drafts table must remain intact!
      const draftRow = h.draftRepo.getById("d-2");
      expect(draftRow?.status).toBe("EDITED_SENT");
      expect(draftRow?.replyBody).toBe(originalBody);

      expect(
        h.auditRepo.listRecent(10).some((a) => a.action === "HUMAN_EDITED_AND_SENT"),
      ).toBe(true);
    } finally {
      h.handle.close();
    }
  });

  it("handles human-written custom replies, supersedes pending draft, and resets streak", async () => {
    const h = createTestHarness();
    try {
      seedEmailAndDraft(h, {
        emailId: "e-1",
        draftId: "d-1",
        category: "BILLING_QUESTION",
        subtype: "INVOICE_COPY",
        replyBody: "Please check your billing dashboard.",
      });
      await h.learningService.approveUnchanged({
        emailId: "e-1",
        draftId: "d-1",
        actor: "agent-bob",
      });
      expect(
        h.automationRepo.getSubtypeState("BILLING_QUESTION", "INVOICE_COPY")
          ?.consecutiveUnchangedCount,
      ).toBe(1);

      seedEmailAndDraft(h, {
        emailId: "e-2",
        draftId: "d-2",
        category: "BILLING_QUESTION",
        subtype: "INVOICE_COPY",
        replyBody: "AI draft that will be ignored.",
      });

      const customReply =
        "Hi Alice, I apologize for the wait. Could you share the invoice month you need so I can resend the PDF right away?";
      const res = await h.learningService.writeOwnReply({
        emailId: "e-2",
        replyBody: customReply,
        actor: "agent-bob",
      });

      expect(res.actionType).toBe("WRITE_OWN_REPLY");
      expect(res.subtypeStreak).toBe(0);
      expect(res.event.originalDraftBody).toBe("AI draft that will be ignored.");
      expect(res.event.finalSentBody).toBe(customReply);
      expect(res.updatedDraft?.status).toBe("SUPERSEDED_BY_CUSTOM");
      expect(res.updatedDraft?.replyBody).toBe("AI draft that will be ignored.");
      expect(res.preferencesAdded.length).toBeGreaterThanOrEqual(1);
    } finally {
      h.handle.close();
    }
  });

  it("isolates learning events, preferences, and streaks strictly by exact category and subtype", async () => {
    const h = createTestHarness();
    try {
      seedEmailAndDraft(h, {
        emailId: "e-pw-1",
        draftId: "d-pw-1",
        category: "HOW_TO_SUPPORT",
        subtype: "PASSWORD_RESET",
        replyBody: "Reset password via Forgot Password.",
      });
      await h.learningService.approveUnchanged({
        emailId: "e-pw-1",
        draftId: "d-pw-1",
        actor: "agent-1",
      });

      seedEmailAndDraft(h, {
        emailId: "e-prof-1",
        draftId: "d-prof-1",
        category: "HOW_TO_SUPPORT",
        subtype: "PROFILE_EDITING",
        replyBody: "Edit profile under Membership Plans.",
      });
      await h.learningService.editAndSend({
        emailId: "e-prof-1",
        draftId: "d-prof-1",
        editedBody: "Sorry for the confusion! 1. Open Membership Plans -> Profile Editing.",
        actor: "agent-1",
      });

      // PASSWORD_RESET streak must stay 1, unaffected by PROFILE_EDITING edit
      expect(
        h.automationRepo.getSubtypeState("HOW_TO_SUPPORT", "PASSWORD_RESET")
          ?.consecutiveUnchangedCount,
      ).toBe(1);
      expect(
        h.automationRepo.getSubtypeState("HOW_TO_SUPPORT", "PROFILE_EDITING")
          ?.consecutiveUnchangedCount,
      ).toBe(0);

      // Context for PASSWORD_RESET must not contain PROFILE_EDITING preferences or examples
      const pwCtx = h.learningService.getDraftingContext(
        "HOW_TO_SUPPORT",
        "PASSWORD_RESET",
      );
      expect(pwCtx.examples).toHaveLength(1);
      expect(pwCtx.examples[0]).toContain("Forgot Password");
      expect(pwCtx.preferences).toHaveLength(0);

      const profCtx = h.learningService.getDraftingContext(
        "HOW_TO_SUPPORT",
        "PROFILE_EDITING",
      );
      expect(profCtx.preferences.length).toBeGreaterThanOrEqual(1);
    } finally {
      h.handle.close();
    }
  });

  it("scrubs customer PII before storing reusable examples and persists across DB reopen", async () => {
    const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), "inbox-stage5-"));
    const dbPath = path.join(tempDir, "learning.db");

    try {
      {
        const h = createTestHarness(dbPath);
        try {
          seedEmailAndDraft(h, {
            emailId: "e-pii-1",
            draftId: "d-pii-1",
            category: "HOW_TO_SUPPORT",
            subtype: "DNS_SSL_SETUP",
            senderName: "Jonathan Mercer",
            senderEmail: "j.mercer@secretclient.io",
            replyBody:
              "Hi Jonathan Mercer, for j.mercer@secretclient.io (INV-77401, phone 415-555-0199, site https://secretclient.io), update your A record as shown at https://support.brilliantdirectories.com/support/solutions/articles/5000111222.",
          });

          await h.learningService.approveUnchanged({
            emailId: "e-pii-1",
            draftId: "d-pii-1",
            actor: "agent-1",
          });
        } finally {
          h.handle.close();
        }
      }

      // Reopen SQLite file and confirm persistence + zero PII leakage in retrieved context
      {
        const h2 = createTestHarness(dbPath);
        try {
          const ctx = h2.learningService.getDraftingContext(
            "HOW_TO_SUPPORT",
            "DNS_SSL_SETUP",
          );
          expect(ctx.examples).toHaveLength(1);
          const storedExample = ctx.examples[0] ?? "";
          expect(storedExample).not.toContain("Jonathan");
          expect(storedExample).not.toContain("Mercer");
          expect(storedExample).not.toContain("j.mercer@secretclient.io");
          expect(storedExample).not.toContain("INV-77401");
          expect(storedExample).not.toContain("415-555-0199");
          expect(storedExample).not.toContain("https://secretclient.io");
          expect(storedExample).toContain(
            "https://support.brilliantdirectories.com/support/solutions/articles/5000111222",
          );

          const metrics = h2.learningService.getMetrics();
          expect(metrics.totalLearningEvents).toBe(1);
          expect(metrics.unchangedApprovals).toBe(1);
          expect(metrics.acceptanceRate).toBe(1);
        } finally {
          h2.handle.close();
        }
      }
    } finally {
      fs.rmSync(tempDir, { recursive: true, force: true });
    }
  });

  it("does not increment streak when an unsafe draft is approved unchanged", async () => {
    const h = createTestHarness();
    try {
      seedEmailAndDraft(h, {
        emailId: "e-unsafe",
        draftId: "d-unsafe",
        category: "HOW_TO_SUPPORT",
        subtype: "PASSWORD_RESET",
        replyBody: "Unsafe ungrounded text",
        safetyPassed: false,
      });

      const res = await h.learningService.approveUnchanged({
        emailId: "e-unsafe",
        draftId: "d-unsafe",
        actor: "agent-1",
      });
      expect(res.subtypeStreak).toBe(0);
      const metrics = h.learningService.getMetrics();
      expect(metrics.unchangedApprovals).toBe(0);
      expect(metrics.unsafeOrFallbackApprovals).toBe(1);
      expect(metrics.acceptanceRate).toBe(0);
    } finally {
      h.handle.close();
    }
  });
});
