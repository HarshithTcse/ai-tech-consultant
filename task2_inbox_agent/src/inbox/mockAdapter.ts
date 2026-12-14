import crypto from "node:crypto";
import type { StructuredLogger } from "../config/index.js";
import type {
  CustomerEmail,
  EmailProcessingStatus,
  OutboundSendRecord,
  ThreadMessage,
} from "../models/index.js";
import {
  AuditLogRepository,
  DuplicateSendError,
  EmailRepository,
  OutboundSendRepository,
} from "../storage/repositories.js";
import type {
  EmailProviderAdapter,
  SendEmailInput,
  SendEmailReceipt,
} from "./adapter.js";

/**
 * Safe development inbox adapter backed by local SQLite storage.
 * Never performs real network email sends.
 */
export class MockInboxAdapter implements EmailProviderAdapter {
  readonly providerName = "mock_local_inbox";

  constructor(
    private readonly emailRepo: EmailRepository,
    private readonly outboundRepo: OutboundSendRepository,
    private readonly auditRepo: AuditLogRepository,
    private readonly logger?: StructuredLogger,
  ) {}

  async ingestEmails(emails: readonly CustomerEmail[]): Promise<CustomerEmail[]> {
    const saved: CustomerEmail[] = [];
    for (const email of emails) {
      const record = this.emailRepo.upsert(email);
      saved.push(record);
      this.auditRepo.record({
        action: "EMAIL_INGESTED",
        actor: "inbox_adapter",
        emailId: record.emailId,
        details: {
          provider: this.providerName,
          threadId: record.threadId,
          status: record.processingStatus,
        },
      });
    }
    this.logger?.info("Ingested emails into mock inbox", { count: saved.length });
    return saved;
  }

  async fetchIncomingEmails(): Promise<CustomerEmail[]> {
    return this.emailRepo.list();
  }

  async getThreadMessages(threadId: string): Promise<ThreadMessage[]> {
    const emails = this.emailRepo
      .list()
      .filter((e) => e.threadId === threadId)
      .sort((a, b) => a.receivedAt.localeCompare(b.receivedAt));

    const messages: ThreadMessage[] = [];
    const seenIds = new Set<string>();

    for (const email of emails) {
      for (const prev of email.previousMessages) {
        if (!seenIds.has(prev.messageId)) {
          seenIds.add(prev.messageId);
          messages.push(prev);
        }
      }
      if (!seenIds.has(email.emailId)) {
        seenIds.add(email.emailId);
        messages.push({
          messageId: email.emailId,
          senderName: email.senderName,
          senderEmail: email.senderEmail,
          direction: "INBOUND",
          body: email.body,
          sentAt: email.receivedAt,
        });
      }
    }

    return messages.sort((a, b) => a.sentAt.localeCompare(b.sentAt));
  }

  async sendReply(input: SendEmailInput): Promise<SendEmailReceipt> {
    const existing = this.outboundRepo.getByIdempotencyKey(input.idempotencyKey);
    if (existing) {
      this.logger?.warn("Blocked duplicate simulated send via idempotency key", {
        emailId: input.emailId,
        idempotencyKey: input.idempotencyKey,
      });
      return { sendRecord: existing, deduplicated: true };
    }

    const record: OutboundSendRecord = {
      sendId: crypto.randomUUID(),
      idempotencyKey: input.idempotencyKey,
      emailId: input.emailId,
      draftId: input.draftId,
      recipient: input.recipient,
      subject: input.subject,
      body: input.body,
      sendMode: input.sendMode,
      simulatedOnly: true,
      sentAt: new Date().toISOString(),
    };

    try {
      const saved = this.outboundRepo.recordSend(record);
      this.auditRepo.record({
        action: "SIMULATED_EMAIL_SENT",
        actor: input.sendMode === "AUTO_SENT" ? "automation" : "human_reviewer",
        emailId: input.emailId,
        details: {
          sendId: saved.sendId,
          sendMode: saved.sendMode,
          simulatedOnly: true,
          idempotencyKey: saved.idempotencyKey,
        },
      });
      return { sendRecord: saved, deduplicated: false };
    } catch (err) {
      if (err instanceof DuplicateSendError) {
        const retryExisting = this.outboundRepo.getByIdempotencyKey(
          input.idempotencyKey,
        );
        if (retryExisting) {
          return { sendRecord: retryExisting, deduplicated: true };
        }
      }
      throw err;
    }
  }

  async markProcessed(
    emailId: string,
    status: EmailProcessingStatus,
  ): Promise<void> {
    this.emailRepo.updateStatus(emailId, status);
  }
}
