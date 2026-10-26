import assert from "node:assert/strict";
import { test } from "node:test";
import { addHumanLine, changeLineDisposition, commandFor, editValue, humanValue, issueLabel, lineFieldNames, promotionPayload, reviewError } from "./document-review.ts";

test("editing a machine value creates human provenance and preserves its candidate reference", () => {
  const machine = { ...humanValue("18450.00"), basis: "MACHINE_CANDIDATE", source_field_id: "field-1", evidence_ids: ["anchor-1"] };
  const corrected = editValue(machine, "18540.00");
  assert.equal(machine.value, "18450.00");
  assert.equal(corrected.value, "18540.00");
  assert.equal(corrected.source_field_id, "field-1");
  assert.equal(corrected.basis, "HUMAN_ASSERTION");
  assert.deepEqual(corrected.evidence_ids, []);
  assert.equal(corrected.citation, null);
});

test("manual absent values remain absent", () => {
  const value = humanValue("");
  assert.equal(value.value, null);
  assert.equal(value.state, "MISSING");
  assert.equal(value.source_field_id, null);
});

test("editing a human source reading keeps the selected real region and alternative reference", () => {
  const source = { ...humanValue(""), basis: "HUMAN_SOURCE_READING", source_field_id: "total-candidate",
    evidence_ids: ["selected-alternative"], citation: { document_id: "source-document", page: 1, box: [0, 0, 1, 1], text: "Visible total" } };
  const corrected = editValue(source, "18540.00");
  assert.equal(corrected.basis, "HUMAN_SOURCE_READING");
  assert.deepEqual(corrected.evidence_ids, ["selected-alternative"]);
  assert.equal(corrected.citation, source.citation);
});

test("excluding a false positive keeps its stable machine identity", () => {
  const source = { lines: [{ id: "machine-line", origin: "MACHINE", source_line_position: 1, disposition: "INCLUDED", fields: {} }] };
  const reviewed = changeLineDisposition(source, "machine-line", "EXCLUDED_BY_HUMAN");
  assert.equal(reviewed.lines.length, 1);
  assert.equal(reviewed.lines[0].id, "machine-line");
  assert.equal(reviewed.lines[0].source_line_position, 1);
  assert.equal(source.lines[0].disposition, "INCLUDED");
});

test("human added lines have all supported attributes and no invented machine identity", () => {
  const result = addHumanLine({ lines: [] }, "human-line");
  assert.equal(result.lines[0].origin, "HUMAN");
  assert.equal(result.lines[0].source_line_position, null);
  assert.equal(result.lines[0].baseline_line_id, null);
  assert.deepEqual(Object.keys(result.lines[0].fields), lineFieldNames);
  assert.ok(Object.values(result.lines[0].fields).every((v) => v.basis === "HUMAN_ASSERTION" && v.value === null));
});

test("uncertain promotion retries retain the exact original request key and token", () => {
  const body = { review_revision_id: "revision-2", reason: "Reviewed" };
  const first = commandFor(null, "promote", body, 2, () => "request-1");
  const retry = commandFor(first, "promote", body, 2, () => { throw new Error("must retain original identity"); });
  assert.equal(retry, first);
});

test("new intent cannot accidentally replay an earlier promotion request", () => {
  const first = commandFor(null, "promote", { reason: "First" }, 2, () => "first");
  const next = commandFor(first, "promote", { reason: "Different" }, 2, () => "next");
  assert.notEqual(first.key, next.key);
});

test("stale save guidance preserves local edits and asks for comparison", () => {
  assert.match(reviewError(412), /edits are still here/);
  assert.match(reviewError(412), /compare/);
});

test("lost acknowledgement guidance recovers the saved result", () => {
  assert.match(reviewError(0), /Retry the same request/);
  assert.match(reviewError(503), /uncertain/);
});

test("line problems identify the visible row and field without internal UUIDs", () => {
  const text = issueLabel("line.opaque-row-id.quantity:FINANCIAL_REVIEW_REQUIRED", { lines: [{ id: "opaque-row-id" }] });
  assert.equal(text, "Line 1 · quantity: financial review required");
  assert.doesNotMatch(text, /opaque-row-id/);
});

test("selected existing Invoice uses the server token before head binding", () => {
  const state = { invoice_id: null, target_invoice_id: "selected-invoice", target_invoice_row_version: 17,
    revision: { id: "review-2", snapshot: { target_invoice_id: "selected-invoice" } } };
  assert.equal(promotionPayload(state, "Reviewed").expected_invoice_row_version, 17);
  assert.throws(() => promotionPayload({ ...state, target_invoice_row_version: null }, "Reviewed"), /concurrency token/);
});

test("new Invoice promotion requires no existing target token", () => {
  assert.equal(promotionPayload({ invoice_id: null, revision: { id: "review-2", snapshot: { target_invoice_id: null } } }, "Reviewed").expected_invoice_row_version, null);
});
