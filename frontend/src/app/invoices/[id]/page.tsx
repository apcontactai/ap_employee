"use client";

import Link from "next/link";
import {
  useEffect,
  useMemo,
  useState,
} from "react";
import { useParams } from "next/navigation";
import AppShell from "../../AppShell";
import {
  apiFetch,
  getOrganizationId,
} from "../../../lib/api";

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
  currency: string;
  subtotal?: number;
  tax?: number;
  status: InvoiceStatus;
  tone: InvoiceTone;
  source: string;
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

type ApiInvoiceExtraction = {
  id: string;
  organization_id: string;
  invoice_id: string;
  document_id: string;
  status: string;
  provider: string | null;
  model_name: string | null;
  extracted_data: Record<string, unknown> | null;
  error_message: string | null;
  metadata_json: Record<string, unknown> | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
};

type ReconciliationOutcome =
  | "match"
  | "difference"
  | "missing_from_extraction"
  | "missing_from_record"
  | "unknown"
  | "not_comparable";

type ApiReconciliationField = {
  result: ReconciliationOutcome;
  stored_value: string | number | null;
  extracted_value: string | number | null;
  message: string;
};

type ApiReconciliation = {
  id: string;
  organization_id: string;
  invoice_id: string;
  extraction_id: string;
  overall_status: "match" | "difference" | "incomplete";
  results: Record<string, ApiReconciliationField>;
  performed_at: string;
};

const indianCurrency = new Intl.NumberFormat(
  "en-IN",
  {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  },
);

function normalizeStatus(
  status: string,
): InvoiceStatus {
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

function formatInvoiceDate(
  value: string | null,
): string {
  if (!value) {
    return "Not available";
  }

  const parsed = new Date(value);

  if (Number.isNaN(parsed.getTime())) {
    return value;
  }

  return new Intl.DateTimeFormat(
    "en-US",
    {
      month: "short",
      day: "2-digit",
      year: "numeric",
    },
  ).format(parsed);
}

function formatMoney(
  value: number | undefined,
  currency: string,
): string {
  if (
    value === undefined ||
    !Number.isFinite(value)
  ) {
    return "—";
  }

  if (currency === "UNKNOWN") {
    return value.toFixed(2);
  }

  if (currency === "INR") {
    return indianCurrency.format(value);
  }

  try {
    return new Intl.NumberFormat(
      "en-US",
      {
        style: "currency",
        currency,
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      },
    ).format(value);
  } catch {
    return `${currency} ${value.toFixed(2)}`;
  }
}

function mapApiInvoice(
  invoice: ApiInvoice,
  vendorMap: Map<string, ApiVendor>,
): Invoice {
  const amount =
    invoice.total === null ||
    invoice.total === undefined
      ? 0
      : Number(invoice.total);

  const subtotal =
    invoice.subtotal === null ||
    invoice.subtotal === undefined
      ? undefined
      : Number(invoice.subtotal);

  const tax =
    invoice.tax === null ||
    invoice.tax === undefined
      ? undefined
      : Number(invoice.tax);

  const status =
    normalizeStatus(invoice.status);

  const invoiceNumber =
    invoice.invoice_number?.trim() ||
    invoice.id;

  const currency =
    invoice.currency?.trim().toUpperCase() ||
    "UNKNOWN";

  return {
    id: invoice.id,
    invoiceNumber,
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
    currency,
    subtotal:
      Number.isFinite(subtotal)
        ? subtotal
        : undefined,
    tax:
      Number.isFinite(tax)
        ? tax
        : undefined,
    status,
    tone: getToneForStatus(status),
    source: "Backend invoice",
  };
}

function getExtractionValue(
  extraction: ApiInvoiceExtraction | null,
  key: string,
): string {
  if (!extraction?.extracted_data) {
    return "—";
  }

  const value =
    extraction.extracted_data[key];

  if (
    value === null ||
    value === undefined ||
    value === ""
  ) {
    return "Not extracted";
  }

  return String(value);
}

function getExtractionValidation(
  extraction: ApiInvoiceExtraction | null,
): {
  isValid: boolean | null;
  failedChecks: string[];
  warnings: string[];
} {
  const metadata = extraction?.metadata_json;

  if (!metadata) {
    return {
      isValid: null,
      failedChecks: [],
      warnings: [],
    };
  }

  const validation =
    typeof metadata.validation === "object" &&
    metadata.validation !== null
      ? (metadata.validation as Record<string, unknown>)
      : metadata;

  const isValid =
    typeof validation.is_valid === "boolean"
      ? validation.is_valid
      : typeof validation.isValid === "boolean"
        ? validation.isValid
        : null;

  const failedChecksValue =
    validation.failed_checks ??
    validation.failedChecks;

  const warningsValue =
    validation.warnings;

  const failedChecks =
    Array.isArray(failedChecksValue)
      ? failedChecksValue.map((item) => {
          if (typeof item === "string") {
            return item;
          }

          if (
            typeof item === "object" &&
            item !== null
          ) {
            const check =
              item as Record<string, unknown>;

            return String(
              check.message ??
                check.name ??
                check.check ??
                item,
            );
          }

          return String(item);
        })
      : [];

  const warnings =
    Array.isArray(warningsValue)
      ? warningsValue.map((item) => {
          if (typeof item === "string") {
            return item;
          }

          if (
            typeof item === "object" &&
            item !== null
          ) {
            const warning =
              item as Record<string, unknown>;

            return String(
              warning.message ??
                warning.name ??
                warning.warning ??
                item,
            );
          }

          return String(item);
        })
      : [];

  return {
    isValid,
    failedChecks,
    warnings,
  };
}

function formatExtractionStatus(
  status: string,
): string {
  return status
    .trim()
    .toLowerCase()
    .replace(/[_-]+/g, " ")
    .replace(
      /\b\w/g,
      (letter) =>
        letter.toUpperCase(),
    );
}

function formatReconciliationValue(
  value: string | number | null,
): string {
  if (value === null || value === undefined || value === "") {
    return "Not available";
  }

  return String(value);
}

function reconciliationLabel(
  result: ReconciliationOutcome,
): string {
  switch (result) {
    case "match":
      return "Match";
    case "difference":
      return "Difference";
    case "missing_from_extraction":
      return "Missing from extraction";
    case "missing_from_record":
      return "Missing from record";
    case "unknown":
      return "Unknown";
    case "not_comparable":
      return "Not comparable";
  }
}

function reconciliationTone(
  result: ReconciliationOutcome,
): "match" | "difference" | "incomplete" {
  switch (result) {
    case "match":
      return "match";
    case "difference":
      return "difference";
    default:
      return "incomplete";
  }
}

const reconciliationFields = [
  ["vendor_name", "Vendor name"],
  ["invoice_number", "Invoice number"],
  ["invoice_date", "Invoice date"],
  ["currency", "Currency"],
  ["subtotal", "Subtotal"],
  ["tax", "Tax"],
  ["total", "Total"],
] as const;

function StatusBadge({
  tone,
  children,
}: {
  tone: InvoiceTone;
  children: React.ReactNode;
}) {
  return (
    <span
      className={`detail-status ${tone}`}
    >
      <span className="status-dot" />
      {children}
    </span>
  );
}

function DetailRow({
  label,
  value,
}: {
  label: string;
  value: React.ReactNode;
}) {
  return (
    <div className="detail-row">
      <span className="detail-label">
        {label}
      </span>

      <span className="detail-value">
        {value}
      </span>
    </div>
  );
}

function TimelineItem({
  label,
  description,
  active,
  complete,
  last,
}: {
  label: string;
  description: string;
  active?: boolean;
  complete?: boolean;
  last?: boolean;
}) {
  return (
    <div
      className={`timeline-item ${
        active ? "active" : ""
      }`}
    >
      <div className="timeline-marker-column">
        <div
          className={`timeline-marker ${
            complete
              ? "complete"
              : active
                ? "current"
                : ""
          }`}
        >
          {complete ? "✓" : ""}
        </div>

        {!last && (
          <div className="timeline-line" />
        )}
      </div>

      <div className="timeline-content">
        <div className="timeline-label">
          {label}
        </div>

        <div className="timeline-description">
          {description}
        </div>
      </div>
    </div>
  );
}

export default function InvoiceDetailPage() {
  const params = useParams();

  const rawId = Array.isArray(params?.id)
    ? params.id[0]
    : params?.id;

  const [invoice, setInvoice] =
    useState<Invoice | null>(null);

  const [extraction, setExtraction] =
    useState<ApiInvoiceExtraction | null>(
      null,
    );

  const [reconciliation, setReconciliation] =
    useState<ApiReconciliation | null>(null);

  const [reconciliationError, setReconciliationError] =
    useState<string | null>(null);

  const [isReconciliationLoading, setIsReconciliationLoading] =
    useState(false);

  const [extractionError, setExtractionError] =
    useState<string | null>(null);

  const [isLoading, setIsLoading] =
    useState(true);

  const [isActionLoading, setIsActionLoading] =
    useState(false);

  const [actionError, setActionError] =
    useState<string | null>(null);

  const [menuOpen, setMenuOpen] =
    useState(false);

  async function loadInvoice() {
    const organizationId =
      getOrganizationId();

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

    const vendorMap =
      new Map<string, ApiVendor>();

    for (const vendor of vendors) {
      vendorMap.set(
        vendor.id,
        vendor,
      );
    }

    const normalizedId =
      decodeURIComponent(
        rawId ?? "",
      ).trim().toLowerCase();

    const apiInvoice =
      invoices.find((item) => {
        const databaseId =
          item.id
            .trim()
            .toLowerCase();

        const invoiceNumber =
          item.invoice_number
            ?.trim()
            .toLowerCase();

        return (
          databaseId === normalizedId ||
          invoiceNumber === normalizedId
        );
      });

    if (!apiInvoice) {
      setInvoice(null);
      setExtraction(null);
      setExtractionError(null);
      return;
    }

    setInvoice(
      mapApiInvoice(
        apiInvoice,
        vendorMap,
      ),
    );

    try {
      const latestExtraction =
        await apiFetch<ApiInvoiceExtraction>(
          `/api/v1/organizations/${organizationId}/invoices/${apiInvoice.id}/extraction`,
        );

      setExtraction(
        latestExtraction,
      );

      setExtractionError(null);
    } catch (error) {
      setExtraction(null);

      if (
        error instanceof Error &&
        error.message.includes(
          "No extraction exists",
        )
      ) {
        setExtractionError(null);
      } else if (
        error instanceof Error
      ) {
        setExtractionError(
          error.message,
        );
      } else {
        setExtractionError(
          "Failed to load invoice extraction.",
        );
      }
    }
  }

  useEffect(() => {
    let cancelled = false;

    async function initialLoad() {
      try {
        setIsLoading(true);
        setActionError(null);

        const organizationId =
          getOrganizationId();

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
          vendorMap.set(
            vendor.id,
            vendor,
          );
        }

        const normalizedId =
          decodeURIComponent(
            rawId ?? "",
          ).trim().toLowerCase();

        const apiInvoice =
          invoices.find((item) => {
            const databaseId =
              item.id
                .trim()
                .toLowerCase();

            const invoiceNumber =
              item.invoice_number
                ?.trim()
                .toLowerCase();

            return (
              databaseId === normalizedId ||
              invoiceNumber === normalizedId
            );
          });

        if (!apiInvoice) {
          setInvoice(null);
          setExtraction(null);
          setExtractionError(null);
          return;
        }

        setInvoice(
          mapApiInvoice(
            apiInvoice,
            vendorMap,
          ),
        );

        try {
          const latestExtraction =
            await apiFetch<ApiInvoiceExtraction>(
              `/api/v1/organizations/${organizationId}/invoices/${apiInvoice.id}/extraction`,
            );

          if (!cancelled) {
            setExtraction(
              latestExtraction,
            );

            setExtractionError(
              null,
            );
          }

          if (
            !cancelled &&
            latestExtraction.status
              .trim()
              .toLowerCase() === "completed"
          ) {
            setIsReconciliationLoading(true);
            setReconciliationError(null);

            try {
              const result =
                await apiFetch<ApiReconciliation>(
                  `/api/v1/organizations/${organizationId}/invoices/${apiInvoice.id}/reconciliation?extraction_id=${encodeURIComponent(latestExtraction.id)}`,
                  {
                    method: "POST",
                  },
                );

              if (!cancelled) {
                setReconciliation(result);
              }
            } catch (error) {
              if (!cancelled) {
                setReconciliation(null);
                setReconciliationError(
                  error instanceof Error
                    ? error.message
                    : "Failed to reconcile the invoice.",
                );
              }
            } finally {
              if (!cancelled) {
                setIsReconciliationLoading(false);
              }
            }
          } else if (!cancelled) {
            setReconciliation(null);
            setReconciliationError(null);
          }
        } catch (error) {
          if (!cancelled) {
            setExtraction(null);
            setReconciliation(null);
            setReconciliationError(null);

            if (
              error instanceof Error &&
              error.message.includes(
                "No extraction exists",
              )
            ) {
              setExtractionError(
                null,
              );
            } else if (
              error instanceof Error
            ) {
              setExtractionError(
                error.message,
              );
            } else {
              setExtractionError(
                "Failed to load invoice extraction.",
              );
            }
          }
        }
      } catch (error) {
        if (!cancelled) {
          setInvoice(null);

          if (
            error instanceof Error &&
            error.message
          ) {
            setActionError(
              error.message,
            );
          } else {
            setActionError(
              "Failed to load invoice.",
            );
          }
        }
      } finally {
        if (!cancelled) {
          setIsLoading(false);
        }
      }
    }

    void initialLoad();

    return () => {
      cancelled = true;
    };
  }, [rawId]);

  async function runWorkflowAction(
    action:
      | "process"
      | "approve"
      | "complete"
      | "restart",
  ) {
    if (
      !invoice ||
      isActionLoading
    ) {
      return;
    }

    setIsActionLoading(true);
    setActionError(null);
    setMenuOpen(false);

    try {
      const organizationId =
        getOrganizationId();

      const endpointMap = {
        process: `/api/v1/organizations/${organizationId}/invoices/${invoice.id}/workflow/process`,
        approve: `/api/v1/organizations/${organizationId}/invoices/${invoice.id}/workflow/approve`,
        complete: `/api/v1/organizations/${organizationId}/invoices/${invoice.id}/workflow/complete`,
        restart: `/api/v1/organizations/${organizationId}/invoices/${invoice.id}/workflow/restart`,
      };

      await apiFetch<unknown>(
        endpointMap[action],
        {
          method: "POST",
        },
      );

      await loadInvoice();
    } catch (error) {
      if (
        error instanceof Error &&
        error.message
      ) {
        setActionError(
          error.message,
        );
      } else {
        setActionError(
          "The workflow action could not be completed.",
        );
      }
    } finally {
      setIsActionLoading(false);
    }
  }

  const workflow = useMemo(() => {
    if (!invoice) {
      return [];
    }

    const stages: {
      status: InvoiceStatus;
      label: string;
      description: string;
    }[] = [
      {
        status: "Received",
        label: "Received",
        description:
          "Invoice has entered the AP Employee workspace.",
      },
      {
        status: "Processing",
        label: "Processing",
        description:
          "The AP Employee is processing the invoice.",
      },
      {
        status: "Needs review",
        label: "Needs review",
        description:
          "A business or data issue requires human attention.",
      },
      {
        status: "Ready for approval",
        label: "Ready for approval",
        description:
          "Automated checks have passed and human approval is required.",
      },
      {
        status: "Approved",
        label: "Approved",
        description:
          "A human approver has approved the invoice.",
      },
      {
        status: "Completed",
        label: "Completed",
        description:
          "V1 AP processing has been completed.",
      },
    ];

    const currentIndex =
      stages.findIndex(
        (stage) =>
          stage.status ===
          invoice.status,
      );

    if (
      invoice.status ===
      "Exception"
    ) {
      return [
        {
          ...stages[0],
          complete: false,
          active: false,
        },
        {
          ...stages[1],
          complete: false,
          active: false,
        },
        {
          status:
            "Exception" as InvoiceStatus,
          label: "Exception",
          description:
            "Processing stopped because the invoice requires operational attention.",
          complete: false,
          active: true,
        },
      ];
    }

    return stages.map(
      (stage, index) => ({
        ...stage,
        complete:
          currentIndex > index,
        active:
          currentIndex === index,
      }),
    );
  }, [invoice]);

  if (isLoading) {
    return (
      <AppShell
        title="Invoice review"
        active="invoices"
      >
        <main className="detail-main">
          <div className="detail-loading">
            <div className="loading-icon">
              ◌
            </div>

            <strong>
              Loading invoice
            </strong>

            <span>
              Fetching the invoice from the
              AP Employee backend.
            </span>
          </div>
        </main>

        <style jsx>{`
          .detail-main {
            min-height: calc(100vh - 64px);
            padding: 56px 36px;
            background: #f8fafc;
          }

          .detail-loading {
            min-height: 360px;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            gap: 8px;
            color: #718096;
            text-align: center;
          }

          .loading-icon {
            width: 42px;
            height: 42px;
            display: flex;
            align-items: center;
            justify-content: center;
            border: 1px solid #dfe5ec;
            border-radius: 12px;
            background: #fff;
            font-size: 20px;
          }

          .detail-loading strong {
            color: #182230;
            font-size: 14px;
          }

          .detail-loading span {
            font-size: 12px;
          }

          @media (max-width: 760px) {
            .detail-main {
              padding: 32px 18px;
            }
          }
        `}</style>
      </AppShell>
    );
  }

  if (!invoice) {
    return (
      <AppShell
        title="Invoice review"
        active="invoices"
      >
        <main className="detail-main">
          <section className="not-found-card">
            <div className="not-found-icon">
              ▧
            </div>

            <h1>
              Invoice not found
            </h1>

            <p>
              {actionError ||
                "This invoice could not be found in the current workspace."}
            </p>

            <Link
              href="/invoices"
              className="primary-button"
            >
              ←&nbsp; Back to invoices
            </Link>
          </section>
        </main>

        <style jsx>{`
          .detail-main {
            min-height: calc(100vh - 64px);
            padding: 68px 36px;
            background: #f8fafc;
          }

          .not-found-card {
            width: min(100%, 540px);
            margin: 0 auto;
            padding: 42px 32px;
            display: flex;
            flex-direction: column;
            align-items: center;
            text-align: center;
            background: #fff;
            border: 1px solid #e2e8f0;
            border-radius: 16px;
            box-shadow:
              0 1px 2px rgba(16, 24, 40, 0.04),
              0 8px 24px rgba(16, 24, 40, 0.04);
          }

          .not-found-icon {
            width: 50px;
            height: 50px;
            display: flex;
            align-items: center;
            justify-content: center;
            margin-bottom: 16px;
            border: 1px solid #dfe5ec;
            border-radius: 12px;
            background: #f8fafc;
            color: #64748b;
            font-size: 22px;
          }

          .not-found-card h1 {
            margin: 0;
            color: #101828;
            font-size: 28px;
            font-weight: 650;
            letter-spacing: -0.025em;
          }

          .not-found-card p {
            margin: 10px 0 26px;
            color: #667085;
            font-size: 14px;
          }

          .primary-button {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            min-height: 42px;
            padding: 0 18px;
            border-radius: 9px;
            background: #101828;
            color: #fff;
            text-decoration: none;
            font-size: 13px;
            font-weight: 600;
          }

          .primary-button:hover {
            background: #182230;
          }

          @media (max-width: 760px) {
            .detail-main {
              padding: 36px 18px;
            }
          }
        `}</style>
      </AppShell>
    );
  }

  const amount =
    formatMoney(
      invoice.amount,
      invoice.currency,
    );

  const subtotal =
    formatMoney(
      invoice.subtotal,
      invoice.currency,
    );

  const tax =
    formatMoney(
      invoice.tax,
      invoice.currency,
    );

  const canApprove =
    invoice.status ===
    "Ready for approval";

  const canProcess =
    invoice.status === "Received" ||
    invoice.status ===
      "Needs review";

  const canComplete =
    invoice.status === "Approved";

  const canRestart =
    invoice.status === "Exception";

  const extractionValidation =
    getExtractionValidation(
      extraction,
    );

  const extractionStatus =
    extraction
      ? formatExtractionStatus(
          extraction.status,
        )
      : "Not available";

  return (
    <AppShell
      title="Invoice review"
      active="invoices"
    >
      <main className="detail-main">
        <div className="detail-container">
          <div className="breadcrumb-row">
            <Link
              href="/invoices"
              className="back-link"
            >
              ←&nbsp; Back to invoices
            </Link>
          </div>

          <section className="invoice-header">
            <div className="header-left">
              <div className="header-eyebrow">
                Accounts payable
              </div>

              <div className="title-row">
                <h1>
                  {invoice.invoiceNumber}
                </h1>

                <StatusBadge
                  tone={invoice.tone}
                >
                  {invoice.status}
                </StatusBadge>
              </div>

              <p className="header-description">
                Review invoice information,
                validation state, and AP
                Employee workflow progress.
              </p>
            </div>

            <div className="header-actions">
              {canApprove && (
                <button
                  type="button"
                  className="action-button primary"
                  disabled={
                    isActionLoading
                  }
                  onClick={() =>
                    void runWorkflowAction(
                      "approve",
                    )
                  }
                >
                  {isActionLoading
                    ? "Approving..."
                    : "Approve invoice"}
                </button>
              )}

              {canProcess && (
                <button
                  type="button"
                  className="action-button primary"
                  disabled={
                    isActionLoading
                  }
                  onClick={() =>
                    void runWorkflowAction(
                      "process",
                    )
                  }
                >
                  {isActionLoading
                    ? "Processing..."
                    : "Process invoice"}
                </button>
              )}

              {canComplete && (
                <button
                  type="button"
                  className="action-button primary"
                  disabled={
                    isActionLoading
                  }
                  onClick={() =>
                    void runWorkflowAction(
                      "complete",
                    )
                  }
                >
                  {isActionLoading
                    ? "Completing..."
                    : "Complete"}
                </button>
              )}

              {canRestart && (
                <button
                  type="button"
                  className="action-button primary"
                  disabled={
                    isActionLoading
                  }
                  onClick={() =>
                    void runWorkflowAction(
                      "restart",
                    )
                  }
                >
                  {isActionLoading
                    ? "Restarting..."
                    : "Restart processing"}
                </button>
              )}

              <div className="menu-wrap">
                <button
                  type="button"
                  className="action-button secondary"
                  aria-label="Invoice actions"
                  onClick={() =>
                    setMenuOpen(
                      (current) =>
                        !current,
                    )
                  }
                  disabled={
                    isActionLoading
                  }
                >
                  •••
                </button>

                {menuOpen && (
                  <div className="action-menu">
                    <button
                      type="button"
                      onClick={() =>
                        setMenuOpen(
                          false,
                        )
                      }
                    >
                      View audit history
                    </button>

                    <button
                      type="button"
                      onClick={() => {
                        setMenuOpen(
                          false,
                        );

                        void (async () => {
                          setIsActionLoading(
                            true,
                          );
                          setActionError(
                            null,
                          );

                          try {
                            await loadInvoice();
                          } catch {
                            setActionError(
                              "Failed to refresh invoice.",
                            );
                          } finally {
                            setIsActionLoading(
                              false,
                            );
                          }
                        })();
                      }}
                    >
                      Refresh invoice
                    </button>
                  </div>
                )}
              </div>
            </div>
          </section>

          {actionError && (
            <div
              className="action-error"
              role="alert"
            >
              <span className="action-error-icon">
                !
              </span>

              <div>
                <strong>
                  Workflow action failed
                </strong>

                <p>
                  {actionError}
                </p>
              </div>

              <button
                type="button"
                aria-label="Dismiss error"
                onClick={() =>
                  setActionError(null)
                }
              >
                ×
              </button>
            </div>
          )}

          <section className="summary-strip">
            <div className="summary-item">
              <span className="summary-label">
                Vendor
              </span>

              <span className="summary-value">
                {invoice.vendor}
              </span>
            </div>

            <div className="summary-divider" />

            <div className="summary-item">
              <span className="summary-label">
                Invoice date
              </span>

              <span className="summary-value">
                {invoice.date}
              </span>
            </div>

            <div className="summary-divider" />

            <div className="summary-item">
              <span className="summary-label">
                Total amount
              </span>

              <span className="summary-value amount">
                {amount}
              </span>
            </div>

            <div className="summary-divider" />

            <div className="summary-item">
              <span className="summary-label">
                Owner
              </span>

              <span className="summary-value">
                AI Employee
              </span>
            </div>
          </section>

          <div className="content-grid">
            <div className="main-column">
              <section className="card document-card">
                <div className="card-header">
                  <div>
                    <h2>
                      Invoice document
                    </h2>

                    <p>
                      Source document associated
                      with this invoice.
                    </p>
                  </div>

                  <span className="document-label">
                    Source
                  </span>
                </div>

                <div className="document-preview">
                  <div className="document-placeholder">
                    <div className="document-icon">
                      ▤
                    </div>

                    <strong>
                      Document preview
                    </strong>

                    <span>
                      The source document preview
                      will become available when
                      document storage and preview
                      are connected.
                    </span>
                  </div>
                </div>
              </section>

              <section className="card">
                <div className="card-header">
                  <div>
                    <h2>
                      Invoice details
                    </h2>

                    <p>
                      Structured information
                      currently stored for this
                      invoice.
                    </p>
                  </div>
                </div>

                <div className="details-grid">
                  <DetailRow
                    label="Invoice number"
                    value={
                      invoice.invoiceNumber
                    }
                  />

                  <DetailRow
                    label="Vendor"
                    value={invoice.vendor}
                  />

                  <DetailRow
                    label="Invoice date"
                    value={invoice.date}
                  />

                  <DetailRow
                    label="Currency"
                    value={invoice.currency}
                  />

                  <DetailRow
                    label="Subtotal"
                    value={subtotal}
                  />

                  <DetailRow
                    label="Tax"
                    value={tax}
                  />

                  <DetailRow
                    label="Total"
                    value={
                      <strong>
                        {amount}
                      </strong>
                    }
                  />

                  <DetailRow
                    label="Current status"
                    value={
                      <StatusBadge
                        tone={invoice.tone}
                      >
                        {invoice.status}
                      </StatusBadge>
                    }
                  />
                </div>
              </section>

              <section className="card">
                <div className="card-header">
                  <div>
                    <h2>
                      AP Employee processing
                    </h2>

                    <p>
                      Current automated processing
                      context for this invoice.
                    </p>
                  </div>
                </div>

                <div className="processing-panel">
                  <div className="processing-icon">
                    AI
                  </div>

                  <div className="processing-content">
                    <strong>
                      AP Employee
                    </strong>

                    <span>
                      This invoice is being managed
                      through the controlled V1
                      Accounts Payable workflow.
                    </span>
                  </div>

                  <div className="processing-state">
                    <StatusBadge
                      tone={invoice.tone}
                    >
                      {invoice.status}
                    </StatusBadge>
                  </div>
                </div>
              </section>

              <section className="card extraction-card">
                <div className="card-header">
                  <div>
                    <h2>
                      AI extraction
                    </h2>

                    <p>
                      Latest structured data extracted
                      from the source document.
                    </p>
                  </div>

                  <span
                    className={`extraction-status ${
                      extractionValidation.isValid ===
                      false
                        ? "failed"
                        : extractionValidation.isValid ===
                            true
                          ? "passed"
                          : ""
                    }`}
                  >
                    {extractionStatus}
                  </span>
                </div>

                {extractionError && (
                  <div className="extraction-inline-error">
                    <strong>
                      Extraction data unavailable
                    </strong>

                    <span>
                      {extractionError}
                    </span>
                  </div>
                )}

                {!extraction &&
                  !extractionError && (
                    <div className="extraction-empty">
                      No AI extraction is available for
                      this invoice yet.
                    </div>
                  )}

                {extraction && (
                  <>
                    <div className="extraction-grid">
                      <DetailRow
                        label="Vendor"
                        value={getExtractionValue(
                          extraction,
                          "vendor_name",
                        )}
                      />

                      <DetailRow
                        label="Invoice number"
                        value={getExtractionValue(
                          extraction,
                          "invoice_number",
                        )}
                      />

                      <DetailRow
                        label="Invoice date"
                        value={getExtractionValue(
                          extraction,
                          "invoice_date",
                        )}
                      />

                      <DetailRow
                        label="Currency"
                        value={getExtractionValue(
                          extraction,
                          "currency",
                        )}
                      />

                      <DetailRow
                        label="Subtotal"
                        value={getExtractionValue(
                          extraction,
                          "subtotal",
                        )}
                      />

                      <DetailRow
                        label="Tax"
                        value={getExtractionValue(
                          extraction,
                          "tax",
                        )}
                      />

                      <DetailRow
                        label="Total"
                        value={getExtractionValue(
                          extraction,
                          "total",
                        )}
                      />

                      <DetailRow
                        label="Provider"
                        value={
                          extraction.provider ||
                          "—"
                        }
                      />

                      <DetailRow
                        label="Model"
                        value={
                          extraction.model_name ||
                          "—"
                        }
                      />
                    </div>

                    {(extractionValidation.failedChecks
                      .length > 0 ||
                      extractionValidation.warnings
                        .length > 0) && (
                      <div className="extraction-validation">
                        {extractionValidation.failedChecks.map(
                          (check) => (
                            <div
                              className="extraction-validation-row failed"
                              key={`failed-${check}`}
                            >
                              <div className="validation-symbol">
                                !
                              </div>

                              <div>
                                <strong>
                                  Extraction validation
                                  failed
                                </strong>

                                <span>
                                  {check}
                                </span>
                              </div>
                            </div>
                          ),
                        )}

                        {extractionValidation.warnings.map(
                          (warning) => (
                            <div
                              className="extraction-validation-row warning"
                              key={`warning-${warning}`}
                            >
                              <div className="validation-symbol">
                                !
                              </div>

                              <div>
                                <strong>
                                  Extraction warning
                                </strong>

                                <span>
                                  {warning}
                                </span>
                              </div>
                            </div>
                          ),
                        )}
                      </div>
                    )}
                  </>
                )}
              </section>

              <section className="card reconciliation-card">
                <div className="card-header">
                  <div>
                    <h2>
                      Reconciliation
                    </h2>

                    <p>
                      Comparison between the stored invoice record and the latest AI extraction.
                    </p>
                  </div>

                  {reconciliation && (
                    <span
                      className={`reconciliation-overall ${reconciliation.overall_status}`}
                    >
                      {reconciliation.overall_status === "match"
                        ? "All fields match"
                        : reconciliation.overall_status === "incomplete"
                          ? "Review required"
                          : "Differences found"}
                    </span>
                  )}
                </div>

                {isReconciliationLoading && (
                  <div className="reconciliation-state">
                    <span className="reconciliation-state-icon">◌</span>
                    <strong>Reconciling invoice data</strong>
                    <span>
                      Comparing the stored record with the latest completed extraction.
                    </span>
                  </div>
                )}

                {reconciliationError && (
                  <div className="reconciliation-error">
                    <strong>Reconciliation unavailable</strong>
                    <span>{reconciliationError}</span>
                  </div>
                )}

                {!isReconciliationLoading &&
                  !reconciliation &&
                  !reconciliationError && (
                    <div className="reconciliation-state">
                      <strong>No reconciliation available</strong>
                      <span>
                        A completed AI extraction is required before the invoice can be reconciled.
                      </span>
                    </div>
                  )}

                {reconciliation && (
                  <div className="reconciliation-table">
                    <div className="reconciliation-grid reconciliation-header">
                      <span>Field</span>
                      <span>Stored record</span>
                      <span>AI extraction</span>
                      <span>Result</span>
                    </div>

                    {reconciliationFields.map(
                      ([field, label]) => {
                        const result =
                          reconciliation.results[field];

                        if (!result) {
                          return null;
                        }

                        const tone =
                          reconciliationTone(result.result);

                        return (
                          <div
                            className="reconciliation-grid reconciliation-row"
                            key={field}
                          >
                            <div className="reconciliation-field">
                              {label}
                            </div>

                            <div className="reconciliation-value">
                              {formatReconciliationValue(
                                result.stored_value,
                              )}
                            </div>

                            <div className="reconciliation-value">
                              {formatReconciliationValue(
                                result.extracted_value,
                              )}
                            </div>

                            <div>
                              <span
                                className={`reconciliation-result ${tone}`}
                              >
                                {reconciliationLabel(
                                  result.result,
                                )}
                              </span>

                              <span className="reconciliation-message">
                                {result.message}
                              </span>
                            </div>
                          </div>
                        );
                      },
                    )}
                  </div>
                )}
              </section>

              <section className="card">
                <div className="card-header">
                  <div>
                    <h2>
                      Validation
                    </h2>

                    <p>
                      Deterministic checks used to
                      establish invoice readiness.
                    </p>
                  </div>
                </div>

                <div className="validation-list">
                  <div className="validation-row">
                    <div className="validation-symbol">
                      ✓
                    </div>

                    <div>
                      <strong>
                        Invoice record loaded
                      </strong>

                      <span>
                        Invoice belongs to the
                        current organization.
                      </span>
                    </div>
                  </div>

                  <div className="validation-row">
                    <div className="validation-symbol">
                      ✓
                    </div>

                    <div>
                      <strong>
                        Structured invoice data
                      </strong>

                      <span>
                        Core invoice fields are
                        available from the backend
                        record.
                      </span>
                    </div>
                  </div>

                  <div className="validation-row">
                    <div
                      className={`validation-symbol ${
                        extractionValidation.isValid ===
                        false
                          ? "validation-failed"
                          : ""
                      }`}
                    >
                      {extractionValidation.isValid ===
                      false
                        ? "!"
                        : "✓"}
                    </div>

                    <div>
                      <strong>
                        Extraction validation
                      </strong>

                      <span>
                        {extraction
                          ? extractionValidation.isValid ===
                            false
                            ? "The latest AI extraction contains data that requires human review."
                            : extractionValidation.isValid ===
                                true
                              ? "The latest AI extraction passed its structural validation checks."
                              : "The latest AI extraction has no recorded validation result."
                          : "No AI extraction is available yet."}
                      </span>
                    </div>
                  </div>

                  <div className="validation-row">
                    <div className="validation-symbol">
                      ✓
                    </div>

                    <div>
                      <strong>
                        Workflow state
                      </strong>

                      <span>
                        Current state is{" "}
                        {invoice.status.toLowerCase()}.
                      </span>
                    </div>
                  </div>
                </div>
              </section>
            </div>

            <aside className="side-column">
              <section className="card workflow-card">
                <div className="card-header">
                  <div>
                    <h2>
                      Workflow
                    </h2>

                    <p>
                      Invoice processing timeline.
                    </p>
                  </div>
                </div>

                <div className="timeline">
                  {workflow.map(
                    (stage, index) => (
                      <TimelineItem
                        key={stage.label}
                        label={stage.label}
                        description={
                          stage.description
                        }
                        complete={
                          "complete" in stage
                            ? stage.complete
                            : false
                        }
                        active={
                          "active" in stage
                            ? stage.active
                            : false
                        }
                        last={
                          index ===
                          workflow.length - 1
                        }
                      />
                    ),
                  )}
                </div>
              </section>

              <section className="card">
                <div className="card-header compact">
                  <div>
                    <h2>
                      Operational information
                    </h2>
                  </div>
                </div>

                <div className="operational-list">
                  <DetailRow
                    label="Source"
                    value={invoice.source}
                  />

                  <DetailRow
                    label="Owner"
                    value="AI Employee"
                  />

                  <DetailRow
                    label="Processing scope"
                    value="V1 AP"
                  />

                  <DetailRow
                    label="Payment"
                    value="Not performed"
                  />

                  <DetailRow
                    label="Accounting posting"
                    value="Not performed"
                  />
                </div>
              </section>

              <section className="notice-card">
                <div className="notice-icon">
                  i
                </div>

                <div>
                  <strong>
                    Human approval remains required
                  </strong>

                  <p>
                    The AP Employee can process and
                    validate invoice information, but
                    consequential approval remains a
                    human-controlled action.
                  </p>
                </div>
              </section>
            </aside>
          </div>
        </div>
      </main>

      <style jsx>{`
        .detail-main {
          min-height: calc(100vh - 64px);
          padding: 30px 36px 60px;
          background: #f8fafc;
        }

        .detail-container {
          width: min(100%, 1320px);
          margin: 0 auto;
        }

        .breadcrumb-row {
          margin-bottom: 20px;
        }

        .back-link {
          color: #667085;
          text-decoration: none;
          font-size: 12px;
          font-weight: 550;
        }

        .back-link:hover {
          color: #175cd3;
        }

        .invoice-header {
          display: flex;
          align-items: flex-end;
          justify-content: space-between;
          gap: 28px;
          margin-bottom: 22px;
        }

        .header-left {
          min-width: 0;
        }

        .header-eyebrow {
          margin-bottom: 7px;
          color: #175cd3;
          font-size: 10px;
          font-weight: 750;
          letter-spacing: 0.08em;
          text-transform: uppercase;
        }

        .title-row {
          display: flex;
          align-items: center;
          flex-wrap: wrap;
          gap: 12px;
        }

        .title-row h1 {
          margin: 0;
          color: #101828;
          font-size: 30px;
          font-weight: 650;
          letter-spacing: -0.03em;
        }

        .header-description {
          max-width: 700px;
          margin: 7px 0 0;
          color: #667085;
          font-size: 13px;
          line-height: 1.55;
        }

        .header-actions {
          display: flex;
          align-items: center;
          gap: 8px;
          flex-shrink: 0;
        }

        .action-button {
          min-height: 38px;
          padding: 0 14px;
          border-radius: 8px;
          font-size: 12px;
          font-weight: 600;
          cursor: pointer;
        }

        .action-button:disabled {
          cursor: not-allowed;
          opacity: 0.65;
        }

        .action-button.primary {
          border: 1px solid #175cd3;
          background: #175cd3;
          color: #fff;
        }

        .action-button.primary:hover {
          background: #1849a9;
        }

        .action-button.secondary {
          min-width: 40px;
          border: 1px solid #dfe5ec;
          background: #fff;
          color: #475467;
        }

        .action-button.secondary:hover {
          background: #f8fafc;
        }

        .menu-wrap {
          position: relative;
        }

        .action-menu {
          position: absolute;
          z-index: 20;
          right: 0;
          top: calc(100% + 7px);
          width: 190px;
          padding: 5px;
          border: 1px solid #e2e8f0;
          border-radius: 9px;
          background: #fff;
          box-shadow:
            0 8px 20px rgba(16, 24, 40, 0.08),
            0 2px 5px rgba(16, 24, 40, 0.04);
        }

        .action-menu button {
          display: block;
          width: 100%;
          padding: 9px 10px;
          border: 0;
          border-radius: 6px;
          background: transparent;
          color: #344054;
          text-align: left;
          font-size: 12px;
          cursor: pointer;
        }

        .action-menu button:hover {
          background: #f8fafc;
        }

        .action-error {
          display: flex;
          align-items: flex-start;
          gap: 11px;
          margin-bottom: 18px;
          padding: 12px 14px;
          border: 1px solid #fecdca;
          border-radius: 10px;
          background: #fef3f2;
        }

        .action-error-icon {
          width: 22px;
          height: 22px;
          display: flex;
          align-items: center;
          justify-content: center;
          flex-shrink: 0;
          border-radius: 50%;
          background: #fecdca;
          color: #b42318;
          font-size: 11px;
          font-weight: 800;
        }

        .action-error > div {
          flex: 1;
          min-width: 0;
        }

        .action-error strong {
          display: block;
          color: #912018;
          font-size: 11px;
        }

        .action-error p {
          margin: 3px 0 0;
          color: #b42318;
          font-size: 10px;
          line-height: 1.45;
          word-break: break-word;
        }

        .action-error > button {
          border: 0;
          background: transparent;
          color: #b42318;
          font-size: 18px;
          line-height: 1;
          cursor: pointer;
        }

        :global(.detail-status) {
          display: inline-flex;
          align-items: center;
          gap: 6px;
          min-height: 24px;
          padding: 0 9px;
          border-radius: 999px;
          font-size: 10px;
          font-weight: 650;
          white-space: nowrap;
        }

        :global(.status-dot) {
          width: 5px;
          height: 5px;
          border-radius: 50%;
          background: currentColor;
        }

        :global(.detail-status.received) {
          background: #eff8ff;
          color: #026aa2;
        }

        :global(.detail-status.processing) {
          background: #f2f4f7;
          color: #475467;
        }

        :global(.detail-status.review) {
          background: #fffaeb;
          color: #b54708;
        }

        :global(.detail-status.ready) {
          background: #eff8ff;
          color: #175cd3;
        }

        :global(.detail-status.approved) {
          background: #f4f3ff;
          color: #5925dc;
        }

        :global(.detail-status.completed) {
          background: #ecfdf3;
          color: #067647;
        }

        :global(.detail-status.exception) {
          background: #fef3f2;
          color: #b42318;
        }

        .summary-strip {
          display: grid;
          grid-template-columns:
            minmax(180px, 1.3fr)
            auto
            minmax(150px, 1fr)
            auto
            minmax(150px, 1fr)
            auto
            minmax(130px, 0.8fr);
          align-items: center;
          min-height: 78px;
          padding: 0 22px;
          border: 1px solid #e2e8f0;
          border-radius: 12px;
          background: #fff;
          box-shadow:
            0 1px 2px rgba(16, 24, 40, 0.03);
        }

        .summary-item {
          display: flex;
          flex-direction: column;
          gap: 5px;
          min-width: 0;
        }

        .summary-label {
          color: #98a2b3;
          font-size: 9px;
          font-weight: 700;
          letter-spacing: 0.07em;
          text-transform: uppercase;
        }

        .summary-value {
          overflow: hidden;
          color: #344054;
          font-size: 12px;
          font-weight: 550;
          text-overflow: ellipsis;
          white-space: nowrap;
        }

        .summary-value.amount {
          color: #101828;
          font-size: 14px;
          font-weight: 700;
        }

        .summary-divider {
          width: 1px;
          height: 34px;
          margin: 0 22px;
          background: #eaecf0;
        }

        .content-grid {
          display: grid;
          grid-template-columns:
            minmax(0, 1.7fr)
            minmax(300px, 0.8fr);
          gap: 20px;
          margin-top: 20px;
          align-items: start;
        }

        .main-column,
        .side-column {
          display: flex;
          flex-direction: column;
          gap: 20px;
          min-width: 0;
        }

        .card {
          overflow: hidden;
          border: 1px solid #e2e8f0;
          border-radius: 12px;
          background: #fff;
          box-shadow:
            0 1px 2px rgba(16, 24, 40, 0.03);
        }

        .card-header {
          display: flex;
          align-items: flex-start;
          justify-content: space-between;
          gap: 16px;
          padding: 19px 20px;
          border-bottom: 1px solid #edf0f5;
        }

        .card-header.compact {
          padding-bottom: 14px;
        }

        .card-header h2 {
          margin: 0;
          color: #182230;
          font-size: 14px;
          font-weight: 650;
        }

        .card-header p {
          margin: 5px 0 0;
          color: #667085;
          font-size: 11px;
          line-height: 1.5;
        }

        .document-label {
          color: #98a2b3;
          font-size: 9px;
          font-weight: 700;
          letter-spacing: 0.06em;
          text-transform: uppercase;
        }

        .document-preview {
          min-height: 300px;
          padding: 20px;
          background: #f8fafc;
        }

        .document-placeholder {
          min-height: 258px;
          display: flex;
          flex-direction: column;
          align-items: center;
          justify-content: center;
          padding: 30px;
          border: 1px dashed #d0d5dd;
          border-radius: 10px;
          background: #fff;
          text-align: center;
        }

        .document-icon {
          width: 46px;
          height: 46px;
          display: flex;
          align-items: center;
          justify-content: center;
          margin-bottom: 12px;
          border: 1px solid #e2e8f0;
          border-radius: 11px;
          background: #f8fafc;
          color: #667085;
          font-size: 20px;
        }

        .document-placeholder strong {
          color: #344054;
          font-size: 13px;
        }

        .document-placeholder span {
          max-width: 430px;
          margin-top: 6px;
          color: #98a2b3;
          font-size: 11px;
          line-height: 1.55;
        }

        .details-grid,
        .extraction-grid {
          display: grid;
          grid-template-columns: 1fr 1fr;
          column-gap: 28px;
          padding: 3px 20px 9px;
        }

        :global(.detail-row) {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 18px;
          min-height: 47px;
          border-bottom: 1px solid #f0f2f5;
        }

        :global(.detail-label) {
          color: #98a2b3;
          font-size: 11px;
          flex-shrink: 0;
        }

        :global(.detail-value) {
          min-width: 0;
          overflow: hidden;
          color: #344054;
          font-size: 11px;
          font-weight: 550;
          text-align: right;
          text-overflow: ellipsis;
          white-space: nowrap;
        }

        :global(.detail-value strong) {
          color: #101828;
          font-weight: 700;
        }

        .processing-panel {
          display: flex;
          align-items: center;
          gap: 14px;
          padding: 18px 20px;
        }

        .processing-icon {
          width: 40px;
          height: 40px;
          display: flex;
          align-items: center;
          justify-content: center;
          flex-shrink: 0;
          border: 1px solid #dbe7ff;
          border-radius: 10px;
          background: #eff6ff;
          color: #175cd3;
          font-size: 10px;
          font-weight: 800;
          letter-spacing: 0.03em;
        }

        .processing-content {
          display: flex;
          flex: 1;
          min-width: 0;
          flex-direction: column;
          gap: 4px;
        }

        .processing-content strong {
          color: #344054;
          font-size: 12px;
        }

        .processing-content span {
          color: #667085;
          font-size: 11px;
          line-height: 1.5;
        }

        .processing-state {
          flex-shrink: 0;
        }

        .extraction-status {
          min-height: 24px;
          display: inline-flex;
          align-items: center;
          padding: 0 9px;
          border-radius: 999px;
          background: #f2f4f7;
          color: #475467;
          font-size: 9px;
          font-weight: 700;
          letter-spacing: 0.04em;
          text-transform: uppercase;
          white-space: nowrap;
        }

        .extraction-status.passed {
          background: #ecfdf3;
          color: #067647;
        }

        .extraction-status.failed {
          background: #fef3f2;
          color: #b42318;
        }

        .extraction-inline-error {
          display: flex;
          flex-direction: column;
          gap: 3px;
          margin: 14px 20px 0;
          padding: 11px 12px;
          border: 1px solid #fecdca;
          border-radius: 8px;
          background: #fef3f2;
        }

        .extraction-inline-error strong {
          color: #912018;
          font-size: 10px;
        }

        .extraction-inline-error span {
          color: #b42318;
          font-size: 10px;
          line-height: 1.45;
          word-break: break-word;
        }

        .extraction-empty {
          padding: 22px 20px;
          color: #98a2b3;
          font-size: 11px;
        }

        .extraction-validation {
          padding: 0 20px 10px;
        }

        .extraction-validation-row {
          display: flex;
          align-items: flex-start;
          gap: 11px;
          padding: 11px 0;
          border-top: 1px solid #f0f2f5;
        }

        .extraction-validation-row > div:last-child {
          display: flex;
          flex-direction: column;
          gap: 3px;
        }

        .extraction-validation-row strong {
          color: #344054;
          font-size: 10px;
        }

        .extraction-validation-row span {
          color: #667085;
          font-size: 10px;
          line-height: 1.45;
        }

        .extraction-validation-row.failed .validation-symbol {
          background: #fef3f2;
          color: #b42318;
        }

        .extraction-validation-row.warning .validation-symbol {
          background: #fffaeb;
          color: #b54708;
        }

        .validation-list {
          padding: 6px 20px 10px;
        }

        .validation-row {
          display: flex;
          align-items: flex-start;
          gap: 11px;
          padding: 13px 0;
          border-bottom: 1px solid #f0f2f5;
        }

        .validation-row:last-child {
          border-bottom: 0;
        }

        .validation-symbol {
          width: 22px;
          height: 22px;
          display: flex;
          align-items: center;
          justify-content: center;
          flex-shrink: 0;
          border-radius: 50%;
          background: #ecfdf3;
          color: #067647;
          font-size: 11px;
          font-weight: 800;
        }

        .validation-symbol.validation-failed {
          background: #fef3f2;
          color: #b42318;
        }

        .validation-row > div:last-child {
          display: flex;
          flex-direction: column;
          gap: 3px;
        }

        .validation-row strong {
          color: #344054;
          font-size: 11px;
        }

        .validation-row span {
          color: #667085;
          font-size: 10px;
          line-height: 1.45;
        }

        .workflow-card {
          padding-bottom: 10px;
        }

        .timeline {
          padding: 16px 20px 5px;
        }

        :global(.timeline-item) {
          display: flex;
          gap: 12px;
        }

        :global(.timeline-marker-column) {
          display: flex;
          width: 18px;
          flex-direction: column;
          align-items: center;
          flex-shrink: 0;
        }

        :global(.timeline-marker) {
          width: 16px;
          height: 16px;
          display: flex;
          align-items: center;
          justify-content: center;
          border: 1px solid #d0d5dd;
          border-radius: 50%;
          background: #fff;
          color: #fff;
          font-size: 8px;
          font-weight: 800;
          z-index: 1;
        }

        :global(.timeline-marker.complete) {
          border-color: #12b76a;
          background: #12b76a;
        }

        :global(.timeline-marker.current) {
          border: 4px solid #dbeafe;
          background: #175cd3;
        }

        :global(.timeline-line) {
          width: 1px;
          flex: 1;
          min-height: 32px;
          background: #e4e7ec;
        }

        :global(.timeline-content) {
          min-width: 0;
          padding-bottom: 22px;
        }

        :global(.timeline-label) {
          color: #344054;
          font-size: 11px;
          font-weight: 650;
        }

        :global(.timeline-item.active .timeline-label) {
          color: #175cd3;
        }

        :global(.timeline-description) {
          margin-top: 3px;
          color: #98a2b3;
          font-size: 9px;
          line-height: 1.45;
        }

        .operational-list {
          padding: 0 20px 8px;
        }

        .notice-card {
          display: flex;
          align-items: flex-start;
          gap: 11px;
          padding: 15px;
          border: 1px solid #dbeafe;
          border-radius: 12px;
          background: #eff6ff;
        }

        .notice-icon {
          width: 22px;
          height: 22px;
          display: flex;
          align-items: center;
          justify-content: center;
          flex-shrink: 0;
          border: 1px solid #bfdbfe;
          border-radius: 50%;
          background: #fff;
          color: #175cd3;
          font-size: 11px;
          font-weight: 700;
        }

        .notice-card strong {
          display: block;
          color: #1e3a8a;
          font-size: 11px;
        }

        .notice-card p {
          margin: 4px 0 0;
          color: #365486;
          font-size: 10px;
          line-height: 1.5;
        }

        .reconciliation-overall {
          display: inline-flex;
          align-items: center;
          min-height: 28px;
          padding: 0 9px;
          border-radius: 999px;
          font-size: 10px;
          font-weight: 700;
          white-space: nowrap;
        }

        .reconciliation-overall.match {
          border: 1px solid #abefc6;
          background: #ecfdf3;
          color: #067647;
        }

        .reconciliation-overall.difference,
        .reconciliation-overall.incomplete {
          border: 1px solid #fedf89;
          background: #fffaeb;
          color: #b54708;
        }

        .reconciliation-table {
          overflow-x: auto;
          border-top: 1px solid #edf0f5;
        }

        .reconciliation-grid {
          min-width: 760px;
          display: grid;
          grid-template-columns: 1.1fr 1fr 1fr 1.4fr;
          column-gap: 18px;
          align-items: start;
        }

        .reconciliation-header {
          padding: 11px 18px;
          background: #fafbfc;
          color: #667085;
          font-size: 10px;
          font-weight: 700;
          letter-spacing: 0.03em;
          text-transform: uppercase;
        }

        .reconciliation-row {
          padding: 13px 18px;
          border-top: 1px solid #edf0f5;
        }

        .reconciliation-field {
          color: #344054;
          font-size: 12px;
          font-weight: 600;
        }

        .reconciliation-value {
          min-width: 0;
          color: #475467;
          font-size: 12px;
          overflow-wrap: anywhere;
        }

        .reconciliation-result {
          display: inline-flex;
          align-items: center;
          min-height: 23px;
          padding: 0 7px;
          border-radius: 999px;
          font-size: 9px;
          font-weight: 750;
          letter-spacing: 0.01em;
          text-transform: uppercase;
        }

        .reconciliation-result.match {
          border: 1px solid #abefc6;
          background: #ecfdf3;
          color: #067647;
        }

        .reconciliation-result.difference,
        .reconciliation-result.incomplete {
          border: 1px solid #fecdca;
          background: #fef3f2;
          color: #b42318;
        }

        .reconciliation-message {
          display: block;
          margin-top: 5px;
          color: #667085;
          font-size: 10px;
          line-height: 1.45;
        }

        .reconciliation-state,
        .reconciliation-error {
          display: flex;
          flex-direction: column;
          gap: 5px;
          padding: 18px;
          border-top: 1px solid #edf0f5;
          color: #667085;
          font-size: 11px;
          line-height: 1.45;
        }

        .reconciliation-state strong {
          color: #344054;
          font-size: 12px;
        }

        .reconciliation-state-icon {
          width: 28px;
          height: 28px;
          display: flex;
          align-items: center;
          justify-content: center;
          margin-bottom: 2px;
          border: 1px solid #e2e8f0;
          border-radius: 8px;
          background: #fafbfc;
        }

        .reconciliation-error {
          border-top-color: #fecdca;
          background: #fef3f2;
          color: #912018;
        }

        .reconciliation-error strong {
          font-size: 12px;
        }

        @media (max-width: 1050px) {
          .content-grid {
            grid-template-columns: 1fr;
          }

          .side-column {
            display: grid;
            grid-template-columns: 1fr 1fr;
            align-items: start;
          }

          .notice-card {
            grid-column: 1 / -1;
          }
        }

        @media (max-width: 850px) {
          .summary-strip {
            grid-template-columns: 1fr 1fr;
            gap: 0;
            padding: 12px 18px;
          }

          .summary-divider {
            display: none;
          }

          .summary-item {
            min-height: 58px;
            justify-content: center;
          }

          .details-grid,
          .extraction-grid {
            grid-template-columns: 1fr;
          }

          .side-column {
            display: flex;
          }

          .invoice-header {
            align-items: flex-start;
            flex-direction: column;
          }

          .header-actions {
            width: 100%;
          }
        }

        @media (max-width: 600px) {
          .detail-main {
            padding: 24px 16px 45px;
          }

          .title-row h1 {
            font-size: 25px;
          }

          .summary-strip {
            grid-template-columns: 1fr;
          }

          .summary-item {
            min-height: 52px;
          }

          .header-actions {
            flex-wrap: wrap;
          }

          .action-button.primary {
            flex: 1;
          }

          .document-preview {
            padding: 12px;
          }

          .document-placeholder {
            min-height: 220px;
            padding: 20px;
          }

          .processing-panel {
            align-items: flex-start;
            flex-wrap: wrap;
          }

          .processing-state {
            width: 100%;
            padding-left: 54px;
          }

          :global(.detail-row) {
            gap: 10px;
          }

          .action-error {
            margin-bottom: 14px;
          }
        }
      `}</style>
    </AppShell>
  );
}