"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import AppShell from "./AppShell";
import { useOrganizationApi } from "./AuthProvider";
import {
  loadOverviewData,
  type OverviewApiInvoice,
  type OverviewApiVendor,
} from "../lib/invoice-overview";
import { formatInvoiceAmount, unverifiedInvoiceOwner } from "../lib/invoice-display";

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
  amount: string;
  status: InvoiceStatus;
  tone: InvoiceTone;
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

function getGreeting(hour: number) {
  if (hour < 12) return "Good morning.";
  if (hour < 17) return "Good afternoon.";
  return "Good evening.";
}

function getToneForStatus(status: InvoiceStatus): InvoiceTone {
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

function Status({
  tone,
  children,
}: {
  tone: InvoiceTone;
  children: React.ReactNode;
}) {
  return <span className={`status ${tone}`}>{children}</span>;
}

function normalizeStatus(value: string): InvoiceStatus {
  const normalized = value.trim().toLowerCase().replace(/[_-]+/g, " ");
  switch (normalized) {
    case "received": return "Received";
    case "processing": return "Processing";
    case "needs review":
    case "validation required": return "Needs review";
    case "ready for approval":
    case "validated": return "Ready for approval";
    case "approved": return "Approved";
    case "completed": return "Completed";
    case "exception": return "Exception";
    default: return "Received";
  }
}

function mapInvoice(invoice: OverviewApiInvoice, vendors: Map<string, OverviewApiVendor>): Invoice {
  const status = normalizeStatus(invoice.status);
  const vendor = vendors.get(invoice.vendor_id);
  const parsedDate = invoice.invoice_date ? new Date(invoice.invoice_date) : null;
  return {
    id: invoice.id,
    invoiceNumber: invoice.invoice_number?.trim() || invoice.id,
    vendor: vendor?.name?.trim() || vendor?.vendor_name?.trim() ||
      vendor?.company_name?.trim() || invoice.vendor_id,
    date: parsedDate && !Number.isNaN(parsedDate.getTime())
      ? new Intl.DateTimeFormat("en-US", { month: "short", day: "2-digit", year: "numeric" }).format(parsedDate)
      : "Not available",
    amount: formatInvoiceAmount(invoice.total, invoice.currency),
    status,
    tone: getToneForStatus(status),
  };
}

export default function Home() {
  const organizationApi = useOrganizationApi();
  const [greeting, setGreeting] = useState("Good morning.");
  const [allInvoices, setAllInvoices] =
    useState<Invoice[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] =
    useState<"all" | InvoiceStatus>("all");

  useEffect(() => {
    const updateGreeting = () => {
      setGreeting(getGreeting(new Date().getHours()));
    };

    updateGreeting();

    const interval = window.setInterval(
      updateGreeting,
      60_000,
    );

    return () => window.clearInterval(interval);
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      setLoading(true);
      setLoadError(null);
      setAllInvoices([]);
      try {
        const { invoices, vendors } = await loadOverviewData(organizationApi);
        if (cancelled) return;
        const vendorMap = new Map(vendors.map((vendor) => [vendor.id, vendor]));
        setAllInvoices(invoices.map((invoice) => mapInvoice(invoice, vendorMap)));
        setLoadError(null);
      } catch (error) {
        if (cancelled) return;
        setAllInvoices([]);
        setLoadError(error instanceof Error ? error.message : "Unable to load invoices.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void load();
    return () => { cancelled = true; };
  }, [organizationApi]);

  const filteredInvoices = useMemo(() => {
    const normalizedSearch = search
      .trim()
      .toLowerCase();

    return allInvoices.filter((invoice) => {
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

      return matchesSearch && matchesStatus;
    });
  }, [allInvoices, search, statusFilter]);

  const needsReviewCount = allInvoices.filter(
    (invoice) =>
      invoice.status === "Needs review",
  ).length;

  const readyForApprovalCount = allInvoices.filter(
    (invoice) =>
      invoice.status === "Ready for approval",
  ).length;

  const processingCount = allInvoices.filter(
    (invoice) =>
      invoice.status === "Processing",
  ).length;

  const completedCount = allInvoices.filter(
    (invoice) =>
      invoice.status === "Completed",
  ).length;

  return (
    <AppShell
      title="Overview"
      active="overview"
    >
      <main className="main">
        <section className="page-heading">
          <div>
            <p className="eyebrow">
              Accounts payable
            </p>

            <h1>{greeting}</h1>

            <p className="page-subtitle">
              Here’s the current invoice work queue.
            </p>
          </div>

        </section>

        <section
          className="metrics"
          aria-label="Invoice overview"
        >
          <article className="metric-card">
            <div className="metric-top">
              <span className="metric-label">
                Needs review
              </span>

              <span className="metric-indicator review" />
            </div>

            <div className="metric-value">
              {loading || loadError ? "—" : needsReviewCount}
            </div>

            <div className="metric-meta">
              Requires human attention
            </div>
          </article>

          <article className="metric-card">
            <div className="metric-top">
              <span className="metric-label">
                Ready for approval
              </span>

              <span className="metric-indicator ready" />
            </div>

            <div className="metric-value">
              {loading || loadError ? "—" : readyForApprovalCount}
            </div>

            <div className="metric-meta">
              Awaiting human approval
            </div>
          </article>

          <article className="metric-card">
            <div className="metric-top">
              <span className="metric-label">
                Processing
              </span>

              <span className="metric-indicator processing" />
            </div>

            <div className="metric-value">
              {loading || loadError ? "—" : processingCount}
            </div>

            <div className="metric-meta">
              In processing state
            </div>
          </article>

          <article className="metric-card">
            <div className="metric-top">
              <span className="metric-label">
                Completed
              </span>

              <span className="metric-indicator completed" />
            </div>

            <div className="metric-value">
              {loading || loadError ? "—" : completedCount}
            </div>

            <div className="metric-meta">
              AP processing completed
            </div>
          </article>
        </section>

        <section
          className="queue-card"
          aria-labelledby="queue-title"
        >
          <div className="queue-head">
            <div>
              <h2
                id="queue-title"
                className="queue-title"
              >
                Invoice work queue
              </h2>

              <p className="queue-description">
                Up to 100 invoices from the current organization.
                Counts above reflect this queue.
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

          {loading && (
            <div className="empty-state" role="status">
              <strong>Loading invoices</strong>
              <span>Fetching the current organization work queue.</span>
            </div>
          )}

          {loadError && (
            <div className="empty-state" role="alert">
              <strong>Unable to load invoices</strong>
              <span>{loadError}</span>
            </div>
          )}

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
                    {invoice.amount}
                  </div>

                  <div>
                    <Status
                      tone={invoice.tone}
                    >
                      {invoice.status}
                    </Status>
                  </div>

                  <div className="cell">
                    {unverifiedInvoiceOwner}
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

            {!loading && !loadError && filteredInvoices.length ===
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
                      {invoice.amount}
                    </span>
                  </div>
                </Link>
              ),
            )}

            {!loading && !loadError && filteredInvoices.length ===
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
