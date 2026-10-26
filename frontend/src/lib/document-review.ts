export type Citation = { document_id: string; page: number; box: [number, number, number, number]; text: string };
export type ReviewedValue = {
  value: string | null;
  state: "RESOLVED" | "MISSING" | "UNREADABLE" | "AMBIGUOUS" | "CONFLICTING" | "NEEDS_REVIEW";
  basis: "MACHINE_CANDIDATE" | "HUMAN_ASSERTION" | "HUMAN_SOURCE_READING" | "EXISTING_AUTHORITY";
  source_field_id: string | null; evidence_ids: string[]; citation: Citation | null;
};
export type ReviewLine = { id: string; origin: "MACHINE" | "HUMAN" | "BASELINE";
  source_line_position: number | null; baseline_line_id: string | null;
  disposition: "INCLUDED" | "EXCLUDED_BY_HUMAN" | "UNRESOLVED"; fields: Record<string, ReviewedValue> };
export type Snapshot = { schema_version: 1; classification: "INVOICE" | "SUPPORTING_DOCUMENT" | "OTHER" | "UNKNOWN";
  source_complete: boolean; multiple_invoices: boolean; context_basis: "AUTHORIZED_CONTEXT";
  vendor_id: string | null; legal_entity_id: string | null; target_invoice_id: string | null;
  headers: Record<string, ReviewedValue>; lines: ReviewLine[] };
export type Evidence = { id: string; page: number; text: string; location: { box: number[] } };
export type Candidate = { id: string; name: string; status: string; value: string | null; raw: string | null; evidence: Evidence[] };
export type Receipt = { id: string; invoice_id: string; invoice_version_id: string; review_revision_id: string;
  predecessor_version_id: string | null; actor_user_id: string; created_at: string };
export type ReviewState = { document_id: string; row_version: number | null; state: string; invoice_id: string | null;
  invoice_row_version?: number | null; can_reopen?: boolean; source_attempt_changed?: boolean;
  target_invoice_id?: string | null; target_invoice_row_version?: number | null;
  target_invoice_current_version_id?: string | null; target_invoice_baseline_stale?: boolean;
  can_reconcile_target?: boolean;
  revision: { id: string; number: number; source_attempt_id: string; baseline_version_id: string | null;
    actor_user_id: string; membership_id: string; created_at: string; snapshot: Snapshot } | null;
  machine: { attempt_id?: string; classification: string; headers: Candidate[]; lines: { position: number; fields: Candidate[] }[] };
  readiness: { ready: boolean; blockers: string[]; unresolved_optional: string[]; amount_consistency: string } | null;
  promotion: Receipt | null };

export const lineFieldNames = ["description", "item_reference", "hsn_sac", "quantity", "unit", "unit_price", "discount", "taxable_value", "tax_rate", "tax", "total", "po_reference"];

export function humanValue(value: string): ReviewedValue {
  return { value: value.trim() ? value : null, state: value.trim() ? "RESOLVED" : "MISSING",
    basis: "HUMAN_ASSERTION", source_field_id: null, evidence_ids: [], citation: null };
}

export function editValue(previous: ReviewedValue, value: string): ReviewedValue {
  if (previous.basis === "HUMAN_SOURCE_READING") {
    return { ...previous, value: value.trim() ? value : null, state: value.trim() ? "RESOLVED" : "MISSING" };
  }
  return { ...humanValue(value), source_field_id: previous.source_field_id };
}

export function addHumanLine(snapshot: Snapshot, id: string): Snapshot {
  return { ...snapshot, lines: [...snapshot.lines, { id, origin: "HUMAN", source_line_position: null,
    baseline_line_id: null, disposition: "INCLUDED", fields: Object.fromEntries(lineFieldNames.map((name) => [name, humanValue("")])) }] };
}

export function changeLineDisposition(snapshot: Snapshot, id: string, disposition: ReviewLine["disposition"]): Snapshot {
  return { ...snapshot, lines: snapshot.lines.map((line) => line.id === id ? { ...line, disposition } : line) };
}

export function reviewError(status: number, code?: string): string {
  if (status === 412) return `${code === "REVIEW_INVOICE_STALE" ? "The existing Invoice changed." : "This review or its existing Invoice changed."} Your edits are still here. Load the latest saved revision to compare and reconcile before continuing.`;
  if (status === 0 || status === 503) return "The result is uncertain. Retry the same request to recover its saved result.";
  if (status === 403) return "Your current permissions or legal entity scope do not allow this action.";
  return "The action could not complete. Check the review problems and refresh the saved state.";
}

export function promotionPayload(state: ReviewState, reason: string) {
  const target = state.target_invoice_id ?? state.invoice_id ?? state.revision?.snapshot.target_invoice_id;
  const token = target ? state.target_invoice_row_version ?? state.invoice_row_version ?? null : null;
  if (target && (!Number.isSafeInteger(token) || token! < 1)) {
    throw new Error("Load the selected Invoice's concurrency token before promotion.");
  }
  return { review_revision_id: state.revision!.id, expected_invoice_row_version: token, reason: reason.trim() };
}

export function issueLabel(problem: string, snapshot: Snapshot): string {
  const words = (value: string) => value.toLowerCase().replaceAll("_", " ");
  const [path, code] = problem.split(":", 2);
  if (path.startsWith("line.")) {
    const [, id, field] = path.split(".");
    const index = snapshot.lines.findIndex((line) => line.id === id);
    return `Line ${index + 1}${field ? ` · ${words(field)}` : ""}: ${words(code ?? "missing")}`;
  }
  if (path.startsWith("header.")) return `${words(path.slice(7))}: ${words(code ?? "missing")}`;
  if (path.startsWith("REQUIRED_")) return `${words(path.slice(9))} is required`;
  return words(problem);
}

export type PendingCommand = { key: string; body: string; expected: number | null; operation: string };
export function commandFor(previous: PendingCommand | null, operation: string, body: unknown, expected: number | null, createKey: () => string): PendingCommand {
  const serialized = JSON.stringify(body);
  return previous && previous.operation === operation && previous.body === serialized && previous.expected === expected
    ? previous : { key: createKey(), body: serialized, expected, operation };
}
