"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import AppShell from "./AppShell";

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
  vendor: string;
  date: string;
  amount: number;
  status: InvoiceStatus;
  tone: InvoiceTone;
};

const STORAGE_KEY = "ai_employee_invoices";

const initialInvoices: Invoice[] = [
  {
    id: "INV-1048",
    vendor: "Northstar Office Supplies",
    date: "Sep 11, 2026",
    amount: 4280,
    status: "Needs review",
    tone: "review",
  },
  {
    id: "INV-1047",
    vendor: "Vertex Cloud Services",
    date: "Sep 10, 2026",
    amount: 12840,
    status: "Ready for approval",
    tone: "ready",
  },
  {
    id: "INV-1046",
    vendor: "Atlas Facilities",
    date: "Sep 10, 2026",
    amount: 2165.5,
    status: "Processing",
    tone: "processing",
  },
  {
    id: "INV-1045",
    vendor: "Morrow & Co.",
    date: "Sep 09, 2026",
    amount: 8420,
    status: "Completed",
    tone: "completed",
  },
  {
    id: "INV-1044",
    vendor: "Lumen Telecom",
    date: "Sep 08, 2026",
    amount: 1980,
    status: "Needs review",
    tone: "review",
  },
  {
    id: "INV-1043",
    vendor: "Harbor Logistics",
    date: "Sep 08, 2026",
    amount: 6750,
    status: "Approved",
    tone: "approved",
  },
  {
    id: "INV-1042",
    vendor: "Pioneer Workspace",
    date: "Sep 07, 2026",
    amount: 3150,
    status: "Completed",
    tone: "completed",
  },
  {
    id: "INV-1041",
    vendor: "Clearwater Utilities",
    date: "Sep 06, 2026",
    amount: 2340,
    status: "Exception",
    tone: "exception",
  },
];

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

function loadInvoices(): Invoice[] {
  if (typeof window === "undefined") {
    return initialInvoices;
  }

  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);

    if (!stored) {
      return initialInvoices;
    }

    const parsed = JSON.parse(stored);

    if (!Array.isArray(parsed)) {
      return initialInvoices;
    }

    const normalizedStoredInvoices = parsed
      .filter(
        (invoice): invoice is Invoice =>
          invoice &&
          typeof invoice.id === "string" &&
          typeof invoice.vendor === "string" &&
          typeof invoice.date === "string" &&
          typeof invoice.amount === "number" &&
          typeof invoice.status === "string",
      )
      .map((invoice) => {
        // Older frontend builds used numeric ids (1, 2, 3...).
        // The invoice number is now the single stable frontend id.
        const legacyInvoice =
          invoice as Invoice & { invoiceNumber?: string };

        const normalizedId =
          invoice.id.startsWith("INV-")
            ? invoice.id
            : legacyInvoice.invoiceNumber ?? invoice.id;

        const status = invoice.status as InvoiceStatus;

        return {
          ...invoice,
          id: normalizedId,
          status,
          // Always derive tone from status so older localStorage
          // records cannot lose their status styling.
          tone: getToneForStatus(status),
        };
      })
      .filter((invoice) => invoice.id.startsWith("INV-"));

    const byId = new Map<string, Invoice>();

    for (const invoice of normalizedStoredInvoices) {
      byId.set(invoice.id, invoice);
    }

    for (const invoice of initialInvoices) {
      if (!byId.has(invoice.id)) {
        byId.set(invoice.id, invoice);
      }
    }

    const normalizedInvoices = Array.from(byId.values());

    // Rewrite storage once so legacy numeric ids and stale tones disappear.
    const userInvoices = normalizedInvoices.filter(
      (invoice) =>
        !initialInvoices.some(
          (baseInvoice) => baseInvoice.id === invoice.id,
        ),
    );

    window.localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify(userInvoices),
    );

    return normalizedInvoices;
  } catch {
    return initialInvoices;
  }
}

export default function Home() {
  const [greeting, setGreeting] = useState("Good morning.");
  const [allInvoices, setAllInvoices] =
    useState<Invoice[]>(initialInvoices);

  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] =
    useState<"all" | InvoiceStatus>("all");

  const [isAddModalOpen, setIsAddModalOpen] = useState(false);

  const [selectedFile, setSelectedFile] =
    useState<File | null>(null);

  const [vendor, setVendor] = useState("");
  const [invoiceNumber, setInvoiceNumber] = useState("");
  const [invoiceDate, setInvoiceDate] = useState("");
  const [amount, setAmount] = useState("");
  const [addError, setAddError] = useState("");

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
    const frame = window.requestAnimationFrame(() => {
      setAllInvoices(loadInvoices());
    });

    return () => window.cancelAnimationFrame(frame);
  }, []);

  const filteredInvoices = useMemo(() => {
    const normalizedSearch = search
      .trim()
      .toLowerCase();

    return allInvoices.filter((invoice) => {
      const matchesSearch =
        normalizedSearch.length === 0 ||
        invoice.id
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

  const resetAddForm = () => {
    setSelectedFile(null);
    setVendor("");
    setInvoiceNumber("");
    setInvoiceDate("");
    setAmount("");
    setAddError("");
  };

  const closeAddModal = () => {
    setIsAddModalOpen(false);
    resetAddForm();
  };

  const handleAddInvoice = () => {
    setAddError("");

    if (!selectedFile) {
      setAddError(
        "Please select an invoice document.",
      );
      return;
    }

    if (!vendor.trim()) {
      setAddError(
        "Please enter the vendor name.",
      );
      return;
    }

    if (!invoiceNumber.trim()) {
      setAddError(
        "Please enter the invoice number.",
      );
      return;
    }

    if (!invoiceDate) {
      setAddError(
        "Please enter the invoice date.",
      );
      return;
    }

    const parsedAmount = Number(amount);

    if (
      !amount ||
      Number.isNaN(parsedAmount) ||
      parsedAmount < 0
    ) {
      setAddError(
        "Please enter a valid invoice amount.",
      );
      return;
    }

    if (
      selectedFile.size >
      20 * 1024 * 1024
    ) {
      setAddError(
        "The invoice document must be 20 MiB or smaller.",
      );
      return;
    }

    const normalizedNumber =
      invoiceNumber.trim().toLowerCase();

    const exists = allInvoices.some(
      (invoice) =>
        invoice.id.toLowerCase() ===
        normalizedNumber,
    );

    if (exists) {
      setAddError(
        "An invoice with this invoice number already exists.",
      );
      return;
    }

    const newInvoice: Invoice = {
      id: invoiceNumber.trim(),
      vendor: vendor.trim(),
      date: new Date(
        `${invoiceDate}T00:00:00`,
      ).toLocaleDateString("en-US", {
        month: "short",
        day: "2-digit",
        year: "numeric",
      }),
      amount: parsedAmount,
      status: "Received",
      tone: "received",
    };

    const nextInvoices = [
      newInvoice,
      ...allInvoices,
    ];

    setAllInvoices(nextInvoices);

    try {
      const userCreatedInvoices =
        nextInvoices.filter(
          (invoice) =>
            !initialInvoices.some(
              (baseInvoice) =>
                baseInvoice.id === invoice.id,
            ),
        );

      window.localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify(
          userCreatedInvoices,
        ),
      );
    } catch {
      setAddError(
        "The invoice could not be saved locally.",
      );
      return;
    }

    closeAddModal();
  };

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
              Here’s what your AI Employee is
              working on today.
            </p>
          </div>

          <button
            className="primary-button"
            type="button"
            onClick={() =>
              setIsAddModalOpen(true)
            }
          >
            <span>＋</span>
            Add invoice
          </button>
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
              {needsReviewCount}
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
              {readyForApprovalCount}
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
              {processingCount}
            </div>

            <div className="metric-meta">
              AI Employee working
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
              {completedCount}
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
                Invoices currently moving through
                the AP Employee workflow.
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
                      {invoice.id}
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
                    aria-label={`Open ${invoice.id}`}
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
                        {invoice.id}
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
        </section>
      </main>

      {isAddModalOpen && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="add-invoice-title"
          onMouseDown={(event) => {
            if (
              event.target ===
              event.currentTarget
            ) {
              closeAddModal();
            }
          }}
        >
          <div className="add-invoice-modal">
            <div className="modal-header">
              <div>
                <h2 id="add-invoice-title">
                  Add invoice
                </h2>

                <p>
                  Add an invoice manually for
                  testing the AP Employee
                  workflow.
                </p>
              </div>

              <button
                type="button"
                className="modal-close"
                aria-label="Close"
                onClick={closeAddModal}
              >
                ×
              </button>
            </div>

            <div className="modal-body">
              <div className="form-field">
                <label htmlFor="invoice-document">
                  Invoice document
                </label>

                <input
                  id="invoice-document"
                  type="file"
                  accept=".pdf,.png,.jpg,.jpeg,.webp"
                  className="hidden-file-input"
                  onChange={(event) => {
                    setSelectedFile(
                      event.target.files?.[0] ??
                        null,
                    );
                  }}
                />

                <label
                  htmlFor="invoice-document"
                  className={`upload-area ${
                    selectedFile
                      ? "has-file"
                      : ""
                  }`}
                >
                  <div className="upload-icon">
                    {selectedFile
                      ? "✓"
                      : "↑"}
                  </div>

                  <div className="upload-copy">
                    {selectedFile ? (
                      <>
                        <strong>
                          {selectedFile.name}
                        </strong>

                        <span>
                          {(
                            selectedFile.size /
                            (1024 * 1024)
                          ).toFixed(2)}{" "}
                          MiB · Click to replace
                        </span>
                      </>
                    ) : (
                      <>
                        <strong>
                          Choose an invoice
                          document
                        </strong>

                        <span>
                          PDF, PNG, JPG or WEBP
                          · Maximum 20 MiB
                        </span>
                      </>
                    )}
                  </div>

                  <span className="upload-button">
                    {selectedFile
                      ? "Replace"
                      : "Browse"}
                  </span>
                </label>
              </div>

              <div className="form-grid">
                <div className="form-field">
                  <label htmlFor="invoice-vendor">
                    Vendor
                  </label>

                  <input
                    id="invoice-vendor"
                    className="form-input"
                    value={vendor}
                    onChange={(event) =>
                      setVendor(
                        event.target.value,
                      )
                    }
                    placeholder="Vendor name"
                  />
                </div>

                <div className="form-field">
                  <label htmlFor="invoice-number">
                    Invoice number
                  </label>

                  <input
                    id="invoice-number"
                    className="form-input"
                    value={invoiceNumber}
                    onChange={(event) =>
                      setInvoiceNumber(
                        event.target.value,
                      )
                    }
                    placeholder="INV-1050"
                  />
                </div>
              </div>

              <div className="form-grid">
                <div className="form-field">
                  <label htmlFor="invoice-date">
                    Invoice date
                  </label>

                  <input
                    id="invoice-date"
                    type="date"
                    className="form-input"
                    value={invoiceDate}
                    onChange={(event) =>
                      setInvoiceDate(
                        event.target.value,
                      )
                    }
                  />
                </div>

                <div className="form-field">
                  <label htmlFor="invoice-amount">
                    Total amount
                  </label>

                  <input
                    id="invoice-amount"
                    type="number"
                    min="0"
                    step="0.01"
                    className="form-input"
                    value={amount}
                    onChange={(event) =>
                      setAmount(
                        event.target.value,
                      )
                    }
                    placeholder="0.00"
                  />
                </div>
              </div>

              {addError && (
                <div
                  className="form-error"
                  role="alert"
                >
                  <span>!</span>
                  {addError}
                </div>
              )}
            </div>

            <div className="modal-footer">
              <button
                type="button"
                className="secondary-button"
                onClick={closeAddModal}
              >
                Cancel
              </button>

              <button
                type="button"
                className="primary-button modal-submit"
                onClick={handleAddInvoice}
              >
                Add invoice
              </button>
            </div>
          </div>
        </div>
      )}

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

        .modal-backdrop {
          position: fixed;
          inset: 0;
          z-index: 100;
          display: flex;
          align-items: center;
          justify-content: center;
          padding: 24px;
          background: rgba(15, 23, 42, 0.42);
          backdrop-filter: blur(3px);
        }

        .add-invoice-modal {
          width: 100%;
          max-width: 590px;
          max-height: calc(100vh - 48px);
          overflow: auto;
          background: #ffffff;
          border: 1px solid rgba(226, 232, 240, 0.9);
          border-radius: 17px;
          box-shadow:
            0 30px 80px rgba(15, 23, 42, 0.19),
            0 8px 24px rgba(15, 23, 42, 0.08);
        }

        .modal-header {
          display: flex;
          align-items: flex-start;
          justify-content: space-between;
          gap: 18px;
          padding: 22px 24px 19px;
          border-bottom: 1px solid #edf0f5;
        }

        .modal-header h2 {
          margin: 0;
          color: #182235;
          font-size: 19px;
          line-height: 1.3;
          font-weight: 650;
          letter-spacing: -0.01em;
        }

        .modal-header p {
          margin: 5px 0 0;
          color: #718096;
          font-size: 13px;
          line-height: 1.5;
        }

        .modal-close {
          width: 32px;
          height: 32px;
          flex-shrink: 0;
          display: flex;
          align-items: center;
          justify-content: center;
          border: 1px solid #e1e6ed;
          border-radius: 8px;
          background: #ffffff;
          color: #64748b;
          cursor: pointer;
          font-size: 20px;
          line-height: 1;
        }

        .modal-close:hover {
          background: #f8fafc;
          color: #334155;
        }

        .modal-body {
          display: flex;
          flex-direction: column;
          gap: 17px;
          padding: 22px 24px;
        }

        .form-field {
          display: flex;
          flex-direction: column;
          gap: 7px;
          min-width: 0;
        }

        .form-field label {
          color: #465266;
          font-size: 12px;
          font-weight: 600;
        }

        .hidden-file-input {
          position: absolute;
          width: 1px;
          height: 1px;
          opacity: 0;
          pointer-events: none;
        }

        .upload-area {
          display: flex;
          align-items: center;
          gap: 13px;
          width: 100%;
          min-height: 76px;
          box-sizing: border-box;
          padding: 12px 13px;
          border: 1px dashed #cbd5e1;
          border-radius: 11px;
          background: #fafbfc;
          cursor: pointer;
          transition:
            border-color 120ms ease,
            background 120ms ease;
        }

        .upload-area:hover {
          border-color: #aeb9c8;
          background: #f8fafc;
        }

        .upload-area.has-file {
          border-style: solid;
          border-color: #cbd5e1;
          background: #fbfcfe;
        }

        .upload-icon {
          width: 40px;
          height: 40px;
          flex-shrink: 0;
          display: flex;
          align-items: center;
          justify-content: center;
          border: 1px solid #e2e8f0;
          border-radius: 9px;
          background: #ffffff;
          color: #526071;
          font-size: 17px;
          font-weight: 650;
        }

        .upload-copy {
          min-width: 0;
          flex: 1;
        }

        .upload-copy strong,
        .upload-copy span {
          display: block;
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
        }

        .upload-copy strong {
          color: #253044;
          font-size: 13px;
          font-weight: 600;
        }

        .upload-copy span {
          margin-top: 3px;
          color: #7a8798;
          font-size: 11px;
        }

        .upload-button {
          flex-shrink: 0;
          padding: 7px 10px;
          border: 1px solid #dbe1e9;
          border-radius: 7px;
          background: #ffffff;
          color: #3f4a5a;
          font-size: 12px;
          font-weight: 600;
        }

        .form-grid {
          display: grid;
          grid-template-columns: repeat(
            2,
            minmax(0, 1fr)
          );
          gap: 14px;
        }

        .form-input {
          width: 100%;
          min-height: 42px;
          box-sizing: border-box;
          padding: 0 12px;
          border: 1px solid #dfe5ec;
          border-radius: 9px;
          outline: none;
          background: #ffffff;
          color: #1f2937;
          font-family: inherit;
          font-size: 13px;
          transition:
            border-color 120ms ease,
            box-shadow 120ms ease;
        }

        .form-input::placeholder {
          color: #a0a9b7;
        }

        .form-input:focus {
          border-color: #8fb1e8;
          box-shadow:
            0 0 0 3px
            rgba(37, 99, 235, 0.08);
        }

        .form-error {
          display: flex;
          align-items: center;
          gap: 9px;
          padding: 10px 12px;
          border: 1px solid #fed7aa;
          border-radius: 9px;
          background: #fff8f0;
          color: #9a3412;
          font-size: 12px;
        }

        .form-error span {
          width: 17px;
          height: 17px;
          flex-shrink: 0;
          display: flex;
          align-items: center;
          justify-content: center;
          border-radius: 50%;
          background: #ffedd5;
          font-size: 11px;
          font-weight: 700;
        }

        .modal-footer {
          display: flex;
          align-items: center;
          justify-content: flex-end;
          gap: 9px;
          padding: 15px 24px;
          border-top: 1px solid #edf0f5;
        }

        .secondary-button {
          min-height: 40px;
          padding: 0 14px;
          border: 1px solid #dce2ea;
          border-radius: 8px;
          background: #ffffff;
          color: #4b5563;
          cursor: pointer;
          font-family: inherit;
          font-size: 13px;
          font-weight: 600;
        }

        .secondary-button:hover {
          background: #f8fafc;
        }

        .modal-submit {
          min-height: 40px;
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

          .form-grid {
            grid-template-columns: 1fr;
          }

          .modal-backdrop {
            align-items: flex-end;
            padding: 12px;
          }

          .add-invoice-modal {
            max-height: calc(100vh - 24px);
            border-radius: 15px;
          }
        }

        @media (max-width: 520px) {
          .upload-area {
            align-items: flex-start;
          }

          .upload-button {
            display: none;
          }

          .modal-header,
          .modal-body,
          .modal-footer {
            padding-left: 18px;
            padding-right: 18px;
          }
        }
      `}</style>
    </AppShell>
  );
}
