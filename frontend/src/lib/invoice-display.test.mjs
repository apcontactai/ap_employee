import assert from "node:assert/strict";
import { test } from "node:test";

import { formatInvoiceAmount, unverifiedInvoiceOwner } from "./invoice-display.ts";

test("invoice amounts retain their supplied USD and INR currencies", () => {
  assert.match(formatInvoiceAmount("125.50", "USD"), /USD\s*125\.50/);
  assert.match(formatInvoiceAmount("125.50", "INR"), /INR\s*125\.50/);
});

test("missing or invalid totals never become zero", () => {
  assert.equal(formatInvoiceAmount(null, "INR"), "Not available");
  assert.equal(formatInvoiceAmount("", "INR"), "Not available");
  assert.equal(formatInvoiceAmount("invalid", "INR"), "Not available");
  assert.match(formatInvoiceAmount(0, "INR"), /INR\s*0\.00/);
});

test("missing or unknown currency never becomes INR", () => {
  assert.equal(formatInvoiceAmount("125.50", null), "125.50 (currency unavailable)");
  assert.equal(formatInvoiceAmount("125.50", "UNKNOWN"), "125.50 (currency unavailable)");
});

test("no verified invoice owner is invented", () => {
  assert.equal(unverifiedInvoiceOwner, "Not available");
});
