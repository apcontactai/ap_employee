import assert from "node:assert/strict";
import { test, afterEach } from "node:test";
import { canDownload, securityLabel, scanProgress } from "./document-security.ts";
import { createOrganizationApi } from "./api.ts";

const originalFetch = globalThis.fetch;
afterEach(() => { globalThis.fetch = originalFetch; });

test("only a released document enables ordinary download", () => {
  for (const security_status of ["UNASSESSED", "SCANNING", "REJECTED", "REVIEW_REQUIRED", "SECURITY_ERROR", "UNKNOWN", "CLEAN"]) {
    assert.equal(canDownload({ document_id: "id", security_status }), false);
  }
  assert.equal(canDownload({ document_id: "id", security_status: "RELEASED" }), true);
  assert.equal(canDownload({ document_id: null, security_status: "RELEASED" }), false);
  assert.match(securityLabel("UNASSESSED"), /Quarantined/);
  assert.match(securityLabel("UNKNOWN"), /Quarantined/);
  assert.match(scanProgress({scan_job_status:"RETRY"}), /remains quarantined/);
  assert.match(scanProgress({scan_job_status:"DEAD_LETTER"}), /review required/);
});

test("document download preserves cookie/organization authority and checks bounded content", async () => {
  const calls = [];
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options });
    return new Response(new Blob(["pdf"], { type: "application/pdf" }), {
      headers: { "Content-Type": "application/pdf", "Content-Length": "3" },
    });
  };
  const api = createOrganizationApi({ kind: "selected", membership: { status: "ACTIVE", organization_id: "tenant-a" } });
  const blob = await api.download("/documents/document-a/content");
  assert.equal(await blob.text(), "pdf");
  assert.equal(calls[0].url, "http://localhost:8000/api/v1/organizations/tenant-a/documents/document-a/content");
  assert.equal(calls[0].options.credentials, "include");
  assert.equal(calls[0].options.cache, "no-store");
  const headers = new Headers(calls[0].options.headers);
  assert.equal(headers.get("X-Organization-ID"), "tenant-a");
  assert.equal(headers.has("Authorization"), false);
  assert.equal(headers.has("X-User-ID"), false);
  await assert.rejects(async () => api.download("/documents/%2e%2e/invoices"));
  globalThis.fetch = async () => new Response("<html>unsafe</html>", {
    headers: { "Content-Type": "text/html", "Content-Length": "19" },
  });
  await assert.rejects(api.download("/documents/document-a/content"));
});
