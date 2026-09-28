import { createElement } from "react";

export type FreshnessState =
  | "CURRENT"
  | "STALE"
  | "UNVERIFIED"
  | "RECHECK_REQUIRED";

export type ValidationHistoryItem = {
  id: string;
  invoice_id: string;
  source_invoice_version_id: string | null;
  authority_freshness_state: FreshnessState;
  freshness_state: FreshnessState;
  passed_checks: { code: string; outcome: string; message: string }[];
  failed_checks: { code: string; outcome: string; message: string }[];
  warnings: { code: string; outcome: string; message: string }[];
  performed_at: string;
};

export type ReconciliationHistoryItem = {
  id: string;
  invoice_id: string;
  extraction_id: string;
  source_invoice_version_id: string | null;
  overall_status: string;
  results: unknown;
  performed_at: string;
  freshness_state: FreshnessState;
};

export function freshnessCopy(state: FreshnessState): {
  label: string;
  explanation: string;
  tone: "current" | "caution" | "muted";
} {
  switch (state) {
    case "CURRENT":
      return {
        label: "Current",
        explanation: "Checked against the currently authoritative inputs at this read.",
        tone: "current",
      };
    case "STALE":
      return {
        label: "Outdated",
        explanation: "An input has changed. Keep this as history, not proof for current processing.",
        tone: "caution",
      };
    case "UNVERIFIED":
      return {
        label: "Unverified history",
        explanation: "The required source of this result cannot be proven.",
        tone: "muted",
      };
    case "RECHECK_REQUIRED":
      return {
        label: "Recheck required",
        explanation: "Duplicate status must be checked again before relying on this result.",
        tone: "caution",
      };
  }
}

export function TrustStateBadge({
  state,
  className,
}: {
  state: FreshnessState;
  className: string;
}) {
  const copy = freshnessCopy(state);
  return createElement("span", { className, title: copy.explanation }, copy.label);
}

export function sourceVersionCopy(
  sourceVersionId: string | null,
  currentVersionId: string,
  currentVersionNumber: number,
): string {
  if (!sourceVersionId) return "Source version not recorded";
  if (sourceVersionId === currentVersionId) {
    return `Invoice version ${currentVersionNumber} shown above`;
  }
  return "Earlier invoice version";
}

export function validationOutcome(item: ValidationHistoryItem): string {
  if (item.failed_checks.length > 0) return "Issues found at the time";
  if (item.warnings.length > 0) return "Passed with warnings at the time";
  return "Passed at the time";
}

export function reconciliationOutcome(item: ReconciliationHistoryItem): string {
  switch (item.overall_status) {
    case "match": return "Matched at the time";
    case "difference": return "Differences found at the time";
    default: return "Review needed at the time";
  }
}

export function historyErrorMessage(error: unknown): string {
  if (error && typeof error === "object" && "status" in error) {
    if (error.status === 403) return "You do not have access to this history.";
    if (error.status === 404) return "History is unavailable for this invoice.";
  }
  return "History could not be loaded. Try again.";
}

export function historyEmptyMessage(kind: "validation" | "reconciliation"): string {
  return kind === "validation"
    ? "No validation history yet."
    : "No reconciliation history yet.";
}

export const authoritativeInvoiceDescription =
  "Authoritative invoice information used for current processing.";

export const extractionEvidenceDescription =
  "Candidate information from the source document. It does not change the authoritative invoice unless promoted.";
