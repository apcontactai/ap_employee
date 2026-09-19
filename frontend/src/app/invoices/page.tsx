"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import AppShell from "../AppShell";
import { useRequiredOrganization } from "../AuthProvider";
import { apiFetch } from "../../lib/api";

type InvoiceStatus =
  | "Received"
  | "Processing"
  | "Needs review"
  | "Ready for approval"
  | "Approved"
  | "Completed"
  | "Exception";

type InvoiceTone =
  | "received"
  | "processing"
  | "review"
  | "ready"
  | "approved"
  | "completed"
  | "exception";

type Invoice = {
  id: string;
  invoiceNumber: string;
  vendor: string;
  date: string;
  amount: number;
  status: InvoiceStatus;
  tone: InvoiceTone;
};

type ApiInvoice = {
  id: string;
  organization_id: string;
  vendor_id: string;
  invoice_number: string | null;
  invoice_date: string | null;
  currency: string | null;
  subtotal: string | number | null;
  tax: string | number | null;
  total: string | number | null;
  status: string;
  created_at: string;
  updated_at: string;
};

type ApiVendor = {
  id: string;
  organization_id: string;
  name?: string | null;
  vendor_name?: string | null;
  company_name?: string | null;
};

const statusOptions: InvoiceStatus[] = [
  "Received",
  "Processing",
  "Needs review",
  "Ready for approval",
  "Approved",
  "Completed",
  "Exception",
];

const indianCurrency = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

function normalizeStatus(status: string): InvoiceStatus {
  const normalized = status
    .trim()
    .toLowerCase()
    .replace(/[_-]+/g, " ");

  switch (normalized) {
    case "received":
      return "Received";

    case "processing":
      return "Processing";

    case "needs review":
      return "Needs review";

    case "ready for approval":
      return "Ready for approval";

    case "approved":
      return "Approved";

    case "completed":
      return "Completed";

    case "exception":
      return "Exception";

    case "validation required":
      return "Needs review";

    case "validated":
      return "Ready for approval";

    default:
      return "Received";
  }
}

function getToneForStatus(
  status: InvoiceStatus,
): InvoiceTone {
  switch (status) {
    case "Received":
      return "received";

    case "Processing":
      return "processing";

    case "Needs review":
      return "review";

    case "Ready for approval":
      return "ready";

    case "Approved":
      return "approved";

    case "Completed":
      return "completed";

    case "Exception":
      return "exception";
  }
}

function formatInvoiceDate(
  value: string | null,
): string {
  if (!value) {
    return "—";
  }

  const parsed = new Date(value);

  if (Number.isNaN(parsed.getTime())) {
    return value;
  }

  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "2-digit",
    year: "numeric",
  }).format(parsed);
}

function getVendorName(
  vendor: ApiVendor | undefined,
  vendorId: string,
): string {
  if (!vendor) {
    return vendorId;
  }

  return (
    vendor.name?.trim() ||
    vendor.vendor_name?.trim() ||
    vendor.company_name?.trim() ||
    vendorId
  );
}

function mapInvoice(
  invoice: ApiInvoice,
  vendorMap: Map<string, ApiVendor>,
): Invoice {
  const status = normalizeStatus(invoice.status);

  const amount =
    invoice.total === null ||
    invoice.total === undefined
      ? 0
      : Number(invoice.total);

  return {
    // IMPORTANT:
    // Keep the backend UUID as the internal ID.
    // The detail page and workflow API require this UUID.
    id: invoice.id,

    // Keep the human-readable invoice number separately.
    invoiceNumber:
      invoice.invoice_number?.trim() ||
      invoice.id,

    vendor: getVendorName(
      vendorMap.get(invoice.vendor_id),
      invoice.vendor_id,
    ),

    date: formatInvoiceDate(
      invoice.invoice_date,
    ),

    amount: Number.isFinite(amount)
      ? amount
      : 0,

    status,
    tone: getToneForStatus(status),
  };
}

function Status({
  tone,
  children,
}: {
  tone: InvoiceTone;
  children: React.ReactNode;
}) {
  return (
    <span className={`status ${tone}`}>
      {children}
    </span>
  );
}

export default function InvoicesPage() {
  const organizationId = useRequiredOrganization().organization_id;
  const [allInvoices, setAllInvoices] =
    useState<Invoice[]>([]);

  const [search, setSearch] = useState("");

  const [statusFilter, setStatusFilter] =
    useState<"all" | InvoiceStatus>("all");

  const [loading, setLoading] =
    useState(true);

  const [error, setError] =
    useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    async function loadInvoices() {
      try {
        setLoading(true);
        setError(null);

        const [
          invoices,
          vendors,
        ] = await Promise.all([
          apiFetch<ApiInvoice[]>(
            `/api/v1/organizations/${organizationId}/invoices?limit=100`,
          ),

          apiFetch<ApiVendor[]>(
            `/api/v1/organizations/${organizationId}/vendors`,
          ),
        ]);

        if (cancelled) {
          return;
        }

        const vendorMap =
          new Map<string, ApiVendor>();

        for (const vendor of vendors) {
          vendorMap.set(vendor.id, vendor);
        }

        const mappedInvoices =
          invoices.map((invoice) =>
            mapInvoice(
              invoice,
              vendorMap,
            ),
          );

        setAllInvoices(
          mappedInvoices,
        );
      } catch (requestError) {
        if (cancelled) {
          return;
        }

        const message =
          requestError instanceof Error
            ? requestError.message
            : "Unable to load invoices.";

        setError(message);
        setAllInvoices([]);
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    void loadInvoices();

    return () => {
      cancelled = true;
    };
  }, [organizationId]);

  const filteredInvoices = useMemo(() => {
    const normalizedSearch = search
      .trim()
      .toLowerCase();

    return allInvoices.filter(
      (invoice) => {
        const matchesSearch =
          normalizedSearch.length === 0 ||
          invoice.invoiceNumber
            .toLowerCase()
            .includes(normalizedSearch) ||
          invoice.vendor
            .toLowerCase()
            .includes(normalizedSearch);

        const matchesStatus =
          statusFilter === "all" ||
          invoice.status === statusFilter;

        return (
          matchesSearch &&
          matchesStatus
        );
      },
    );
  }, [
    allInvoices,
    search,
    statusFilter,
  ]);

  return (
    <AppShell
      title="Invoices"
      active="invoices"
    >
      <main className="main">
        <section className="page-heading">
          <div>
            <p className="eyebrow">
              Accounts payable
            </p>

            <h1>Invoices</h1>

            <p className="page-subtitle">
              Review and manage invoices moving
              through the AP Employee workflow.
            </p>
          </div>
        </section>

        <section
          className="queue-card"
          aria-labelledby="invoice-list-title"
        >
          <div className="queue-head">
            <div>
              <h2
                id="invoice-list-title"
                className="queue-title"
              >
                Invoice work queue
              </h2>

              <p className="queue-description">
                All invoices currently moving
                through the AP Employee workflow.
              </p>
            </div>

            <div className="queue-tools">
              <div className="search-wrap">
                <span
                  className="search-icon"
                  aria-hidden="true"
                >
                  ⌕
                </span>

                <input
                  className="search"
                  value={search}
                  onChange={(event) =>
                    setSearch(
                      event.target.value,
                    )
                  }
                  placeholder="Search invoices..."
                  aria-label="Search invoices"
                />

                {search && (
                  <button
                    type="button"
                    className="search-clear"
                    aria-label="Clear search"
                    onClick={() =>
                      setSearch("")
                    }
                  >
                    ×
                  </button>
                )}
              </div>

              <select
                className="filter"
                value={statusFilter}
                onChange={(event) =>
                  setStatusFilter(
                    event.target.value as
                      | "all"
                      | InvoiceStatus,
                  )
                }
                aria-label="Filter invoices by status"
              >
                <option value="all">
                  All statuses
                </option>

                {statusOptions.map(
                  (status) => (
                    <option
                      key={status}
                      value={status}
                    >
                      {status}
                    </option>
                  ),
                )}
              </select>
            </div>
          </div>

          {loading ? (
            <div className="loading-state">
              <div className="loading-state-icon">
                ◌
              </div>

              <strong>
                Loading invoices
              </strong>

              <span>
                Fetching the current AP work queue.
              </span>
            </div>
          ) : error ? (
            <div className="error-state">
              <div className="error-state-icon">
                !
              </div>

              <strong>
                Unable to load invoices
              </strong>

              <span>
                {error}
              </span>
            </div>
          ) : (
            <>
              <div className="desktop-invoice-table">
                <div
                  className="invoice-grid header"
                  aria-hidden="true"
                >
                  <span>Invoice</span>
                  <span>Date</span>
                  <span>Amount</span>
                  <span>Status</span>
                  <span>Owner</span>
                  <span />
                </div>

                {filteredInvoices.map(
                  (invoice) => (
                    <div
                      className="invoice-grid invoice-row"
                      key={invoice.id}
                    >
                      <div className="vendor-cell">
                        <Link
                          href={`/invoices/${invoice.id}`}
                          className="invoice-number invoice-link"
                        >
                          {invoice.invoiceNumber}
                        </Link>

                        <div className="vendor-name">
                          {invoice.vendor}
                        </div>
                      </div>

                      <div className="cell">
                        {invoice.date}
                      </div>

                      <div className="cell amount">
                        {indianCurrency.format(
                          invoice.amount,
                        )}
                      </div>

                      <div>
                        <Status
                          tone={invoice.tone}
                        >
                          {invoice.status}
                        </Status>
                      </div>

                      <div className="cell">
                        AI Employee
                      </div>

                      <Link
                        href={`/invoices/${invoice.id}`}
                        className="row-menu"
                        aria-label={`Open ${invoice.invoiceNumber}`}
                      >
                        •••
                      </Link>
                    </div>
                  ),
                )}

                {filteredInvoices.length ===
                  0 && (
                  <div className="empty-state">
                    <div className="empty-state-icon">
                      ⌕
                    </div>

                    <strong>
                      No invoices found
                    </strong>

                    <span>
                      Try a different search or
                      status filter.
                    </span>
                  </div>
                )}
              </div>

              <div className="mobile-invoice-list">
                {filteredInvoices.map(
                  (invoice) => (
                    <Link
                      href={`/invoices/${invoice.id}`}
                      className="mobile-invoice"
                      key={`mobile-${invoice.id}`}
                    >
                      <div className="mobile-invoice-top">
                        <div>
                          <div className="invoice-number">
                            {invoice.invoiceNumber}
                          </div>

                          <div className="vendor-name">
                            {invoice.vendor}
                          </div>
                        </div>

                        <Status
                          tone={invoice.tone}
                        >
                          {invoice.status}
                        </Status>
                      </div>

                      <div className="mobile-invoice-bottom">
                        <span className="mobile-invoice-meta">
                          {invoice.date}
                        </span>

                        <span className="mobile-invoice-amount">
                          {indianCurrency.format(
                            invoice.amount,
                          )}
                        </span>
                      </div>
                    </Link>
                  ),
                )}

                {filteredInvoices.length ===
                  0 && (
                  <div className="empty-state">
                    <div className="empty-state-icon">
                      ⌕
                    </div>

                    <strong>
                      No invoices found
                    </strong>

                    <span>
                      Try a different search or
                      status filter.
                    </span>
                  </div>
                )}
              </div>
            </>
          )}
        </section>
      </main>

      <style jsx>{`
        .desktop-invoice-table {
          display: block;
        }

        .mobile-invoice-list {
          display: none;
        }

        .search-wrap {
          position: relative;
          display: flex;
          align-items: center;
        }

        .search-wrap .search {
          padding-left: 34px;
          padding-right: 30px;
        }

        .search-icon {
          position: absolute;
          left: 12px;
          top: 50%;
          transform: translateY(-50%);
          color: #8a96a8;
          font-size: 16px;
          pointer-events: none;
        }

        .search-clear {
          position: absolute;
          right: 8px;
          top: 50%;
          transform: translateY(-50%);
          width: 22px;
          height: 22px;
          border: 0;
          border-radius: 50%;
          background: transparent;
          color: #8a96a8;
          cursor: pointer;
          font-size: 17px;
          line-height: 1;
        }

        .search-clear:hover {
          background: #f0f3f7;
          color: #4b5563;
        }

        .invoice-link {
          text-decoration: none;
        }

        .invoice-link:hover {
          text-decoration: underline;
          text-underline-offset: 2px;
        }

        .loading-state,
        .error-state {
          min-height: 240px;
          display: flex;
          flex-direction: column;
          align-items: center;
          justify-content: center;
          gap: 6px;
          border-top: 1px solid #edf0f5;
          color: #718096;
          text-align: center;
          padding: 24px;
        }

        .loading-state strong,
        .error-state strong {
          color: #374151;
          font-size: 13px;
        }

        .loading-state span,
        .error-state span {
          max-width: 620px;
          font-size: 12px;
          line-height: 1.5;
          overflow-wrap: anywhere;
        }

        .loading-state-icon,
        .error-state-icon {
          width: 36px;
          height: 36px;
          margin-bottom: 5px;
          display: flex;
          align-items: center;
          justify-content: center;
          border: 1px solid #e2e7ee;
          border-radius: 9px;
          background: #fafbfc;
          font-size: 18px;
        }

        .error-state-icon {
          color: #b42318;
          border-color: #f1c6c2;
          background: #fef3f2;
          font-weight: 700;
        }

        .empty-state {
          min-height: 180px;
          display: flex;
          flex-direction: column;
          align-items: center;
          justify-content: center;
          gap: 5px;
          color: #718096;
          border-top: 1px solid #edf0f5;
        }

        .empty-state-icon {
          width: 34px;
          height: 34px;
          margin-bottom: 4px;
          display: flex;
          align-items: center;
          justify-content: center;
          border: 1px solid #e2e7ee;
          border-radius: 9px;
          color: #8a96a8;
          background: #fafbfc;
          font-size: 17px;
        }

        .empty-state strong {
          color: #374151;
          font-size: 13px;
        }

        .empty-state span {
          font-size: 12px;
        }

        @media (max-width: 760px) {
          .desktop-invoice-table {
            display: none;
          }

          .mobile-invoice-list {
            display: block;
          }

          .queue-head {
            align-items: stretch;
            flex-direction: column;
          }

          .queue-tools {
            display: grid;
            grid-template-columns: 1fr;
          }

          .mobile-invoice {
            display: block;
            padding: 16px 18px;
            border-top: 1px solid #edf0f5;
            color: inherit;
            text-decoration: none;
          }

          .mobile-invoice:first-child {
            border-top: 0;
          }

          .mobile-invoice-top {
            display: flex;
            align-items: flex-start;
            justify-content: space-between;
            gap: 12px;
          }

          .mobile-invoice-bottom {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 12px;
            margin-top: 14px;
          }

          .mobile-invoice-meta {
            color: #718096;
            font-size: 12px;
          }

          .mobile-invoice-amount {
            color: #111827;
            font-size: 13px;
            font-weight: 650;
          }
        }
      `}</style>
    </AppShell>
  );
}
