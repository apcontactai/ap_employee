import assert from "node:assert/strict";
import { test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { ApiError } from "./api.ts";
import {
  authoritativeInvoiceDescription,
  extractionEvidenceDescription,
  freshnessCopy,
  historyEmptyMessage,
  historyErrorMessage,
  reconciliationOutcome,
  sourceVersionCopy,
  TrustStateBadge,
  validationOutcome,
} from "./invoice-trust.ts";

test("current validation presents authority and duplicate trust separately", () => {
  const source = "version-current";
  assert.equal(sourceVersionCopy(source, source, 3), "Invoice version 3 shown above");
  assert.equal(freshnessCopy("CURRENT").label, "Current");
  assert.equal(freshnessCopy("CURRENT").tone, "current");
  assert.equal(freshnessCopy("RECHECK_REQUIRED").label, "Recheck required");
  assert.match(freshnessCopy("RECHECK_REQUIRED").explanation, /Duplicate status must be checked again/);
  assert.notEqual(freshnessCopy("RECHECK_REQUIRED").tone, "current");
  const authority = renderToStaticMarkup(createElement(TrustStateBadge, { state: "CURRENT", className: "current" }));
  const clearance = renderToStaticMarkup(createElement(TrustStateBadge, { state: "RECHECK_REQUIRED", className: "caution" }));
  assert.match(authority, />Current<\/span>/);
  assert.match(clearance, />Recheck required<\/span>/);
  assert.doesNotMatch(clearance, /class="current"/);
});

test("historical passed checks never supply a current-looking result label", () => {
  const item = { failed_checks: [], warnings: [], passed_checks: [{}] };
  assert.equal(validationOutcome(item), "Passed at the time");
  assert.equal(sourceVersionCopy("old", "current", 3), "Earlier invoice version");
  assert.equal(freshnessCopy("STALE").label, "Outdated");
  assert.notEqual(freshnessCopy("STALE").tone, "current");
  assert.match(renderToStaticMarkup(createElement(TrustStateBadge, { state: "STALE", className: "caution" })), />Outdated<\/span>/);
});

test("unverified history keeps missing provenance visible", () => {
  assert.equal(sourceVersionCopy(null, "current", 3), "Source version not recorded");
  assert.equal(freshnessCopy("UNVERIFIED").label, "Unverified history");
  assert.notEqual(freshnessCopy("UNVERIFIED").tone, "current");
  assert.match(renderToStaticMarkup(createElement(TrustStateBadge, { state: "UNVERIFIED", className: "muted" })), />Unverified history<\/span>/);
});

test("latest matched reconciliation can still be stale", () => {
  assert.equal(reconciliationOutcome({ overall_status: "match" }), "Matched at the time");
  assert.equal(freshnessCopy("STALE").label, "Outdated");
});

test("empty and denied history have clear conservative copy", () => {
  assert.equal(historyEmptyMessage("validation"), "No validation history yet.");
  assert.equal(historyEmptyMessage("reconciliation"), "No reconciliation history yet.");
  assert.equal(historyErrorMessage(new ApiError(403, "Forbidden")), "You do not have access to this history.");
  assert.equal(historyErrorMessage(new ApiError(404, "Not found")), "History is unavailable for this invoice.");
  assert.match(historyErrorMessage(new Error("offline")), /could not be loaded/);
});

test("authoritative invoice copy distinguishes extraction candidate evidence", () => {
  assert.match(authoritativeInvoiceDescription, /Authoritative invoice/);
  assert.match(extractionEvidenceDescription, /Candidate information/);
  assert.match(extractionEvidenceDescription, /unless promoted/);
});
