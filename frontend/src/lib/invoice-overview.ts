import type { OrganizationApi } from "./api";

export type OverviewApiInvoice = {
  id: string;
  vendor_id: string;
  invoice_number: string | null;
  invoice_date: string | null;
  currency: string | null;
  total: string | number | null;
  status: string;
};

export type OverviewApiVendor = {
  id: string;
  name?: string | null;
  vendor_name?: string | null;
  company_name?: string | null;
};

export async function loadOverviewData(api: OrganizationApi) {
  const [invoices, vendors] = await Promise.all([
    api.fetch<OverviewApiInvoice[]>("/invoices?limit=100"),
    api.fetch<OverviewApiVendor[]>("/vendors"),
  ]);
  return { invoices, vendors };
}
