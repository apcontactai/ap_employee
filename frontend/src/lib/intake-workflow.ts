import type { SecurityAttachment } from "./document-security";

export type WorkflowAttachment = SecurityAttachment & {
  released: boolean;
  storage_status: string;
  staging_status: string;
  failure_code: string | null;
  understanding: null | { job_status: string; attempt_count: number; next_attempt_at: string | null;
    outcome: string | null; problem: string | null; classification: string | null };
  review: null | { state: string; invoice_id: string | null;
    promotion: null | { invoice_id: string; invoice_version_id: string } };
  attention_required: boolean;
};
export type WorkflowReceipt = { id: string; channel: string; status: string; created_at: string;
  attention_required: boolean; attachments: WorkflowAttachment[] };

export function words(value: string) { return value.toLowerCase().replaceAll("_", " "); }

export function uploadIssue(files: File[]): string | null {
  if (!files.length || files.length > 10) return "Select between 1 and 10 PDF, PNG or JPEG files.";
  if (files.some((f) => f.size < 1 || f.size > 20 * 1024 * 1024)) return "Each file must be between 1 byte and 20 MiB.";
  if (files.reduce((sum, f) => sum + f.size, 0) > 50 * 1024 * 1024) return "The combined upload must be at most 50 MiB.";
  return null;
}
