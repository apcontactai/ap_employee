import assert from "node:assert/strict";
import { test } from "node:test";
import { uploadIssue } from "./intake-workflow.ts";
import { canDownload } from "./document-security.ts";

test("web upload bounds cover count, empty files, per-file and combined size", () => {
  const file = (size) => ({ size });
  assert.ok(uploadIssue([]));
  assert.ok(uploadIssue(Array.from({ length: 11 }, () => file(1))));
  assert.ok(uploadIssue([file(0)]));
  assert.ok(uploadIssue([file(20 * 1024 * 1024 + 1)]));
  assert.ok(uploadIssue(Array.from({ length: 3 }, () => file(20 * 1024 * 1024))));
  assert.equal(uploadIssue([file(20 * 1024 * 1024), file(20 * 1024 * 1024), file(10 * 1024 * 1024)]), null);
});

test("the operational release proof can withhold retrieval even when a status label says released", () => {
  assert.equal(canDownload({ id: "attachment", filename: "invoice.pdf", document_id: "document", security_status: "RELEASED", released: false }), false);
});
