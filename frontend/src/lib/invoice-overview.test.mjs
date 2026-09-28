import assert from "node:assert/strict";
import { test } from "node:test";

import { loadOverviewData } from "./invoice-overview.ts";

test("overview reads the authenticated invoice and vendor resources", async () => {
  const calls = [];
  const api = {
    async fetch(path) {
      calls.push(path);
      return path.startsWith("/invoices")
        ? [{ id: "backend-invoice", invoice_number: "INV-3337" }]
        : [{ id: "backend-vendor", name: "Real vendor" }];
    },
  };
  const result = await loadOverviewData(api);
  assert.deepEqual(calls, ["/invoices?limit=100", "/vendors"]);
  assert.deepEqual(result.invoices.map((invoice) => invoice.id), ["backend-invoice"]);
  assert.deepEqual(result.vendors.map((vendor) => vendor.id), ["backend-vendor"]);
});

test("backend denial does not produce demo invoices", async () => {
  const api = { fetch: async () => { throw new Error("Denied"); } };
  await assert.rejects(loadOverviewData(api), /Denied/);
});
