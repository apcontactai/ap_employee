import assert from "node:assert/strict";
import { test } from "node:test";

import { approvalNoticeCopy } from "./invoice-approval-copy.ts";

test("approved and completed invoices no longer claim pending human approval", () => {
  for (const status of ["Approved", "Completed"]) {
    const copy = approvalNoticeCopy(status);
    assert.equal(copy.title, "Human approval completed");
    assert.doesNotMatch(copy.description, /remains required/);
  }
});

test("invoices before approval retain the human authority reminder", () => {
  for (const status of ["Received", "Processing", "Needs review", "Ready for approval", "Exception"]) {
    const copy = approvalNoticeCopy(status);
    assert.equal(copy.title, "Human approval remains required");
    assert.match(copy.description, /human-controlled action/);
  }
});
