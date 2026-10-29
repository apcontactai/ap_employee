export type SecurityAttachment = {
  id: string;
  filename: string;
  document_id: string | null;
  security_status: string;
  scan_job_status?: string;
  scan_attempt_count?: number;
  scan_next_attempt_at?: string | null;
  released?: boolean;
};

const labels: Record<string, string> = {
  UNASSESSED: "Quarantined — awaiting scan",
  SCANNING: "Security scan in progress",
  RELEASED: "Released for authorized retrieval",
  REJECTED: "Rejected — retrieval blocked",
  REVIEW_REQUIRED: "Quarantined — security review required",
  SECURITY_ERROR: "Quarantined — technical scan error",
};

export function securityLabel(value: string): string {
  return labels[value] ?? "Quarantined — status unavailable";
}

export function canDownload(attachment: SecurityAttachment): boolean {
  return attachment.released !== false && attachment.security_status === "RELEASED" && attachment.document_id !== null;
}

export function scanProgress(attachment: SecurityAttachment): string {
  if (attachment.scan_job_status === "DEAD_LETTER") return "Scan retries exhausted — security review required";
  if (attachment.scan_job_status === "RETRY") return "Technical retry scheduled; document remains quarantined";
  return securityLabel(attachment.security_status);
}
