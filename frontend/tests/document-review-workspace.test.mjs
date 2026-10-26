// Runs the actual Next workspace in headless Chrome with a scoped synthetic API.
// The separate PostgreSQL/API suite verifies that API contract against real data.
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.TEST_PLAYWRIGHT_MODULE || "playwright");
const base = new URL(process.env.TEST_FRONTEND_URL);
assert.ok(["127.0.0.1", "localhost", "[::1]"].includes(base.hostname));
assert.ok(process.env.TEST_BROWSER_EXECUTABLE);
let browser;
before(async () => { browser = await chromium.launch({ headless: true, executablePath: process.env.TEST_BROWSER_EXECUTABLE }); });
after(async () => { await browser?.close(); });

const org = "10000000-0000-4000-8000-000000000001";
const doc = "20000000-0000-4000-8000-000000000001";
const invoice = "30000000-0000-4000-8000-000000000001";
const names = ["invoice_number", "invoice_date", "currency", "subtotal", "tax", "total", "vendor_name", "supplier_gstin", "buyer_name", "buyer_gstin", "document_type", "po_reference", "discount", "freight", "other_charges", "taxable_value", "cgst", "sgst", "igst", "cess", "rounding", "payment_terms", "due_date", "hsn_sac", "irn", "place_of_supply"];
function snapshot(target) {
  const printed = { invoice_number: "REVIEWED-1", invoice_date: "2026-10-25", currency: "INR", vendor_name: "Synthetic supplier", total: "200.00" };
  return { schema_version: 1, classification: "INVOICE", source_complete: true, multiple_invoices: false,
    context_basis: "AUTHORIZED_CONTEXT", vendor_id: "synthetic-vendor", legal_entity_id: null, target_invoice_id: target,
    headers: Object.fromEntries(names.map((name) => [name, { value: printed[name] ?? null, state: printed[name] ? "RESOLVED" : "MISSING",
      basis: "HUMAN_ASSERTION", source_field_id: null, evidence_ids: [], citation: null }])), lines: [] };
}

async function workspace({ existing = true, stale = false } = {}) {
  const context = await browser.newContext();
  const page = await context.newPage();
  const requests = [];
  let state = { document_id: doc, invoice_id: null, row_version: null, state: "NEEDS_REVIEW", revision: null,
    machine: { attempt_id: "synthetic-attempt", classification: "INVOICE", headers: [], lines: [] },
    promotion: null, readiness: null };
  let rejected = false;
  let promoted = false;
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const body = request.method() === "POST" || request.method() === "PUT" ? request.postDataJSON() : null;
    const headers = { "access-control-allow-origin": base.origin, "access-control-allow-credentials": "true",
      "access-control-allow-headers": "*", "access-control-allow-methods": "GET,POST,PUT,OPTIONS", "cache-control": "private, no-store" };
    const reply = (json, status = 200) => route.fulfill({ status, headers, json });
    if (request.method() === "OPTIONS") return reply({});
    requests.push({ path, method: request.method(), body });
    if (path.endsWith("/me")) return reply({ user_id: "synthetic-reviewer", display_name: "Reviewer", memberships: [{ membership_id: "synthetic-membership", organization_id: org, organization_name: "Synthetic organization", status: "ACTIVE", legal_entities: [], permissions: ["document.read", "invoice.review", "invoice.correct", "invoice.create", "invoice.read", "vendor.read"] }] });
    if (path.endsWith("/auth/csrf")) return reply({ csrf_token: "synthetic-browser-test-only" });
    if (path.endsWith("/vendors")) return reply([{ id: "synthetic-vendor", name: "Synthetic supplier" }]);
    if (path.endsWith("/review/promote")) {
      assert.equal(body.expected_invoice_row_version, existing ? rejected ? 18 : 17 : null);
      if (stale && !rejected) { rejected = true; return reply({ detail: "REVIEW_INVOICE_STALE" }, 412); }
      promoted = true;
      const receipt = { id: "synthetic-receipt", invoice_id: invoice, invoice_version_id: rejected ? "authoritative-N-plus-2" : existing ? "authoritative-N-plus-1" : "authoritative-version-1", review_revision_id: state.revision.id, predecessor_version_id: existing ? "baseline" : null };
      state = { ...state, invoice_id: invoice, state: "PROMOTED", row_version: state.row_version + 1, promotion: receipt };
      return reply(receipt);
    }
    if (path.endsWith("/review/reopen")) {
      assert.equal(body.expected_invoice_row_version, 18);
      const values = snapshot(invoice); values.headers.invoice_number.value = "CURRENT-BASELINE";
      state = { ...state, row_version: state.row_version + 1, target_invoice_baseline_stale: false, can_reconcile_target: false,
        revision: { ...state.revision, id: "reconciled-revision", snapshot: values } };
      return reply(state);
    }
    if (path.endsWith("/review") && request.method() === "POST") {
      assert.equal(body.target_invoice_id, existing ? invoice : null);
      state = { ...state, row_version: 1, state: "READY_TO_PROMOTE", target_invoice_id: existing ? invoice : null,
        target_invoice_row_version: existing ? 17 : null, target_invoice_current_version_id: existing ? "baseline" : null,
        revision: { id: "review-1", number: 1, source_attempt_id: "synthetic-attempt", baseline_version_id: existing ? "baseline" : null, snapshot: snapshot(existing ? invoice : null) },
        readiness: { ready: true, blockers: [], unresolved_optional: [], amount_consistency: "NOT_DETERMINISTICALLY_VERIFIED" } };
      return reply(state);
    }
    if (path.endsWith("/review") && request.method() === "PUT") {
      state = { ...state, row_version: state.row_version + 1, revision: { ...state.revision, id: "saved-" + state.row_version, snapshot: body.snapshot } };
      return reply(state);
    }
    if (path.endsWith("/review")) {
      if (rejected && !promoted) state = { ...state, target_invoice_row_version: 18, target_invoice_current_version_id: "changed-baseline", target_invoice_baseline_stale: true, can_reconcile_target: true };
      return reply(state);
    }
    return reply({ detail: "Unexpected synthetic API request" }, 404);
  });
  await page.goto(new URL(`/intake/review/${doc}`, base).href);
  await page.getByRole("button", { name: "Start human review" }).waitFor();
  if (existing) await page.getByLabel("Existing Invoice ID (optional, deliberate selection)").fill(invoice);
  await page.getByRole("button", { name: "Start human review" }).click();
  await page.getByLabel("invoice number", { exact: true }).waitFor();
  return { page, requests, close: () => context.close() };
}

async function confirm(page) {
  await page.getByLabel("Final promotion reason").fill("Reviewed synthetic source");
  await page.getByLabel(/I deliberately promote/).check();
  await page.getByRole("button", { name: "Promote reviewed invoice data" }).click();
}

test("workspace selects existing Invoice, keeps server token through save/confirmation and displays N+1 receipt", async () => {
  const w = await workspace();
  try {
    await w.page.getByLabel("invoice number", { exact: true }).fill("HUMAN-CORRECTION");
    await w.page.getByRole("button", { name: "Save reviewed revision" }).click();
    await confirm(w.page);
    await w.page.getByText("Receipt synthetic-receipt", { exact: true }).waitFor();
    assert.ok(await w.page.getByText("Authoritative version authoritative-N-plus-1", { exact: true }).isVisible());
    assert.equal(w.requests.find((r) => r.path.endsWith("/promote")).body.expected_invoice_row_version, 17);
  } finally { await w.close(); }
});

test("workspace retains local edits on stale target and explicitly reconciles against the loaded baseline", async () => {
  const w = await workspace({ stale: true });
  try {
    await confirm(w.page);
    await w.page.getByRole("status").filter({ hasText: "The existing Invoice changed." }).waitFor();
    const field = w.page.getByLabel("invoice number", { exact: true });
    await field.fill("LOCAL AFTER STALE");
    await w.page.getByRole("button", { name: /Load latest saved revision/ }).click();
    await w.page.getByRole("button", { name: "Reconcile with current Invoice baseline" }).waitFor();
    assert.equal(await field.inputValue(), "LOCAL AFTER STALE");
    await w.page.getByRole("button", { name: "Reconcile with current Invoice baseline" }).click();
    await w.page.getByText("Local edits retained before target reconciliation", { exact: true }).waitFor();
    assert.equal(await field.inputValue(), "CURRENT-BASELINE");
    await w.page.getByText("Local edits retained before target reconciliation", { exact: true }).click();
    assert.ok(await w.page.locator("details").filter({ hasText: "Local edits retained before target reconciliation" }).getByText(/LOCAL AFTER STALE/).isVisible());
    await field.fill("RECONCILED REVIEW");
    await w.page.getByRole("button", { name: "Save reviewed revision" }).click();
    await confirm(w.page);
    await w.page.getByText("Authoritative version authoritative-N-plus-2", { exact: true }).waitFor();
  } finally { await w.close(); }
});

test("workspace new Invoice flow submits no existing token", async () => {
  const w = await workspace({ existing: false });
  try {
    await confirm(w.page);
    await w.page.getByText("Authoritative version authoritative-version-1", { exact: true }).waitFor();
    assert.equal(w.requests.find((r) => r.path.endsWith("/promote")).body.expected_invoice_row_version, null);
  } finally { await w.close(); }
});
