// Actual optimized Next UI, scoped synthetic API. PG seam tests prove persistence.
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.TEST_PLAYWRIGHT_MODULE || "playwright");
const base = new URL(process.env.TEST_FRONTEND_URL);
assert.ok(["localhost", "127.0.0.1"].includes(base.hostname));
let browser;
before(async () => { browser = await chromium.launch({ headless: true, executablePath: process.env.TEST_BROWSER_EXECUTABLE }); });
after(async () => { await browser?.close(); });
const org = "10000000-0000-4000-8000-000000000001";
const sid = "30000000-0000-4000-8000-000000000001";
const secondSid = "30000000-0000-4000-8000-000000000002";
const doc = "20000000-0000-4000-8000-000000000001";

async function workspace({ lostAck = false, unavailable = false, delayedHistory = false, delayedReceipt = false } = {}) {
  const context = await browser.newContext();
  const page = await context.newPage();
  const requests = [], uploads = [];
  let phase = "quarantine", committed = delayedHistory || delayedReceipt;
  let releaseInitial;
  const initialGate = new Promise((resolve) => { releaseInitial = resolve; });
  function receipt() {
    const released = phase !== "quarantine";
    const understood = ["review", "promoted", "reopened"].includes(phase);
    return { id: sid, channel: "WEB", status: released ? "RELEASED" : "QUARANTINED", created_at: "2026-10-29T10:00:00Z", attention_required: phase === "review",
      attachments: [{ id: "attachment-1", filename: "invoice.pdf", document_id: doc, security_status: released ? "RELEASED" : "UNASSESSED",
        storage_status: "PRESENT", staging_status: "RETAINED", failure_code: null, released, attention_required: phase === "review",
        understanding: released ? { job_status: understood ? "COMPLETED" : "PENDING", attempt_count: understood ? 1 : 0, next_attempt_at: null,
          outcome: understood ? "NEEDS_REVIEW" : null, classification: understood ? "INVOICE" : null, problem: understood ? "REVIEW_REQUIRED" : null } : null,
        review: understood ? { state: phase === "promoted" ? "PROMOTED" : phase === "reopened" ? "IN_REVIEW" : "NEEDS_REVIEW", invoice_id: ["promoted", "reopened"].includes(phase) ? "invoice-1" : null,
          promotion: phase === "promoted" ? { invoice_id: "invoice-1", invoice_version_id: "version-1" } : null } : null }] };
  }
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request(); const url = new URL(request.url()); const path = url.pathname;
    const headers = { "access-control-allow-origin": base.origin, "access-control-allow-credentials": "true", "access-control-allow-headers": "*",
      "access-control-allow-methods": "GET,POST,PUT,OPTIONS", "cache-control": "private, no-store" };
    const reply = (json, status = 200) => route.fulfill({ json, status, headers });
    if (request.method() === "OPTIONS") return reply({});
    requests.push({ path, method: request.method(), search: url.search });
    if (path.endsWith("/me")) return reply({ user_id: "synthetic-finance", display_name: "Finance", memberships: [{ membership_id: "membership-1", organization_id: org,
      organization_name: "Synthetic organization", status: "ACTIVE", legal_entities: [], permissions: ["document.read", "document.upload", "invoice.review", "invoice.correct", "invoice.create", "invoice.read"] }] });
    if (path.endsWith("/auth/csrf")) return reply({ csrf_token: "synthetic-browser-test-only" });
    assert.equal(request.headers()["x-organization-id"], org);
    assert.equal(request.headers()["x-user-id"], undefined);
    if (path.endsWith("/intake-submissions") && request.method() === "POST") {
      uploads.push({ key: request.headers()["idempotency-key"], csrf: request.headers()["x-csrf-token"], body: request.postData() });
      committed = true;
      if (lostAck && uploads.length === 1) return route.abort();
      return reply(receipt(), 202);
    }
    if (path.endsWith("/intake-workflow")) {
      if (unavailable) return reply({ detail: "INTAKE_WORKFLOW_UNAVAILABLE" }, 503);
      if (delayedHistory && !url.searchParams.has("offset")) {
        await initialGate;
        return reply({ items: [receipt()], next_offset: null });
      }
      return reply({ items: committed && (url.searchParams.get("attention_only") !== "true" || receipt().attention_required)
        ? delayedReceipt ? [receipt(), { ...receipt(), id: secondSid }] : [receipt()] : [], next_offset: null });
    }
    if (path.endsWith("/intake-workflow/" + sid)) {
      if (delayedReceipt) await initialGate;
      return reply(receipt());
    }
    if (path.endsWith("/intake-workflow/" + secondSid)) return reply({ ...receipt(), id: secondSid,
      attachments: receipt().attachments.map((a) => ({ ...a, filename: "new-receipt.pdf" })) });
    if (path.endsWith("/understanding")) return reply({ classification: "INVOICE", processing_state: "NEEDS_REVIEW", problem: "MISSING_FIELDS",
      headers: [{ name: "total", status: "AMBIGUOUS", raw: "unclear printed total", value: null, evidence: [{ id: "anchor", page: 1, text: "Total: unclear", location: { box: [0.1, 0.2, 0.5, 0.3] } }] }], lines: [], pages: [] });
    if (path.endsWith("/review")) return reply({ document_id: doc, state: "NEEDS_REVIEW", row_version: null, revision: null, machine: { attempt_id: "attempt-1", classification: "INVOICE", headers: [], lines: [] }, promotion: null, readiness: null });
    if (path.endsWith("/vendors")) return reply([]);
    return reply({ detail: "Unexpected synthetic request" }, 404);
  });
  await page.goto(new URL("/intake", base).href);
  await page.getByRole("heading", { name: "Document intake", exact: true }).waitFor();
  return { page, requests, uploads, releaseInitial, phase: (value) => { phase = value; }, close: () => context.close() };
}

test("upload lost acknowledgement retries the same command and recovers persisted receipt after refresh", async () => {
  const w = await workspace({ lostAck: true });
  try {
    await w.page.locator("#upload-files").setInputFiles({ name: "invoice.pdf", mimeType: "application/pdf", buffer: Buffer.from("Synthetic browser upload fixture") });
    await w.page.getByRole("button", { name: "Submit documents", exact: true }).click();
    await w.page.getByText("Upload acknowledgement is unavailable.", { exact: false }).waitFor();
    await w.page.getByRole("button", { name: "Retry same upload", exact: true }).click();
    await w.page.getByRole("status").filter({ hasText: "Durable receipt" }).waitFor();
    assert.equal(w.uploads.length, 2);
    assert.equal(w.uploads[0].key, w.uploads[1].key);
    assert.equal(w.uploads[1].csrf, "synthetic-browser-test-only");
    assert.ok(w.uploads.every((r) => r.body.includes("Synthetic browser upload fixture")));
    await w.page.getByRole("region", { name: "Persisted processing status" }).waitFor();
    assert.equal(new URL(w.page.url()).searchParams.get("receipt"), sid);
    assert.equal(await w.page.getByRole("button", { name: "Download", exact: true }).isDisabled(), true);
    await w.page.reload();
    await w.page.getByRole("region", { name: "Persisted processing status" }).waitFor();
    assert.equal(w.uploads.length, 2);
    assert.ok(w.requests.some((r) => r.path.endsWith("/intake-workflow/" + sid)));
  } finally { await w.close(); }
});

test("persisted progression exposes bounded candidates, trusted review navigation and promoted version", async () => {
  const w = await workspace();
  try {
    await w.page.locator("#receipt").fill(sid);
    await w.page.getByRole("button", { name: "Refresh status", exact: true }).click();
    await w.page.getByRole("region", { name: "Persisted processing status" }).waitFor();
    w.phase("understanding");
    await w.page.getByRole("button", { name: "Refresh status", exact: true }).click();
    await w.page.getByText("Machine interpretation job: pending", { exact: false }).waitFor();
    w.phase("review");
    await w.page.getByRole("button", { name: "Refresh status", exact: true }).click();
    await w.page.getByRole("link", { name: "Open trusted review workspace", exact: true }).waitFor();
    await w.page.getByRole("button", { name: "View understanding", exact: true }).click();
    await w.page.getByText("Machine candidates require review.", { exact: false }).waitFor();
    await w.page.getByText("Source evidence", { exact: true }).click();
    await w.page.getByText("Page 1: Total: unclear", { exact: false }).waitFor();
    assert.equal(await w.page.getByRole("link", { name: "Open trusted review workspace" }).getAttribute("href"), `/intake/review/${doc}`);
    assert.equal(w.requests.filter((r) => r.method === "POST").length, 0);
    await Promise.all([w.page.waitForResponse((r) => r.url().includes("attention_only=true")),
      w.page.getByRole("checkbox", { name: "Needs attention only" }).check()]);
    w.phase("promoted");
    await w.page.getByRole("button", { name: "Refresh status", exact: true }).click();
    await w.page.getByRole("link", { name: "Open invoice", exact: true }).waitFor();
    assert.ok(await w.page.getByText("version-1", { exact: true }).isVisible());
    assert.equal(w.requests.filter((r) => r.path.endsWith("/review/promote")).length, 0);
    w.phase("reopened");
    await w.page.getByRole("button", { name: "Refresh status", exact: true }).click();
    await w.page.getByRole("link", { name: "Existing authoritative invoice", exact: true }).waitFor();
    assert.ok(await w.page.getByText("Current review changes have not been promoted", { exact: false }).isVisible());
  } finally { await w.close(); }
});

test("backend failure is visible and never becomes an empty attention queue", async () => {
  const w = await workspace({ unavailable: true });
  try {
    await w.page.getByText("Intake history is unavailable.", { exact: false }).waitFor();
    assert.equal(await w.page.getByText("No matching receipts are available in your authorized scope.", { exact: true }).count(), 0);
  } finally { await w.close(); }
});

test("a late initial read cannot replace the user's newer persisted attention result", async () => {
  const w = await workspace({ delayedHistory: true });
  try {
    await Promise.all([w.page.waitForResponse((r) => r.url().includes("attention_only=true")),
      w.page.getByRole("checkbox", { name: "Needs attention only" }).check()]);
    await w.page.getByText("No matching receipts are available in your authorized scope.", { exact: true }).waitFor();
    await Promise.all([w.page.waitForResponse((r) => r.url().includes("/intake-workflow?limit=20") && !r.url().includes("offset=")),
      Promise.resolve().then(() => w.releaseInitial())]);
    assert.equal(await w.page.getByRole("button", { name: "Open receipt " + sid, exact: true }).count(), 0);
    assert.equal(await w.page.getByRole("checkbox", { name: "Needs attention only" }).isChecked(), true);
  } finally { w.releaseInitial(); await w.close(); }
});

test("a newer receipt selection supersedes an older pending status read", async () => {
  const w = await workspace({ delayedReceipt: true });
  try {
    await Promise.all([w.page.waitForRequest((r) => new URL(r.url()).pathname.endsWith("/intake-workflow/" + sid)),
      w.page.getByRole("button", { name: "Open receipt " + sid, exact: true }).click()]);
    await w.page.getByRole("button", { name: "Open receipt " + secondSid, exact: true }).click();
    await w.page.getByRole("region", { name: "Persisted processing status" }).getByText("new-receipt.pdf", { exact: true }).waitFor();
    const [oldResponse] = await Promise.all([w.page.waitForResponse((r) => new URL(r.url()).pathname.endsWith("/intake-workflow/" + sid)),
      Promise.resolve().then(() => w.releaseInitial())]);
    await oldResponse.finished();
    await w.page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    assert.equal(await w.page.locator("#receipt").inputValue(), secondSid);
    assert.equal(new URL(w.page.url()).searchParams.get("receipt"), secondSid);
  } finally { w.releaseInitial(); await w.close(); }
});
