import type {
  CustomerEmail,
  EmailProcessingStatus,
  OutboundSendRecord,
  ThreadMessage,
} from "../models/index.js";

export interface SendEmailInput {
  idempotencyKey: string;
  emailId: string;
  draftId: string | null;
  recipient: string;
  subject: string;
  body: string;
  sendMode: OutboundSendRecord["sendMode"];
}

export interface SendEmailReceipt {
  sendRecord: OutboundSendRecord;
  deduplicated: boolean;
}

/**
 * Provider-neutral email adapter interface so Gmail/Outlook/SMTP providers
 * can be plugged in later without changing core agent logic.
 */
export interface EmailProviderAdapter {
  readonly providerName: string;
  ingestEmails(emails: readonly CustomerEmail[]): Promise<CustomerEmail[]>;
  fetchIncomingEmails(): Promise<CustomerEmail[]>;
  getThreadMessages(threadId: string): Promise<ThreadMessage[]>;
  sendReply(input: SendEmailInput): Promise<SendEmailReceipt>;
  markProcessed(emailId: string, status: EmailProcessingStatus): Promise<void>;
}
