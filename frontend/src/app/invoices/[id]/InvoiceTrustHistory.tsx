"use client";

import { useEffect, useState } from "react";
import { useOrganizationApi } from "../../AuthProvider";
import {
  freshnessCopy,
  historyEmptyMessage,
  historyErrorMessage,
  reconciliationOutcome,
  sourceVersionCopy,
  TrustStateBadge,
  validationOutcome,
  type FreshnessState,
  type ReconciliationHistoryItem,
  type ValidationHistoryItem,
} from "../../../lib/invoice-trust";
import styles from "./InvoiceTrustHistory.module.css";

const PAGE_SIZE = 10;
const COMPARISON_FIELDS = [
  ["vendor_name", "Vendor name"],
  ["invoice_number", "Invoice number"],
  ["invoice_date", "Invoice date"],
  ["currency", "Currency"],
  ["subtotal", "Subtotal"],
  ["tax", "Tax"],
  ["total", "Total"],
] as const;

function comparisonValue(value: unknown): string {
  return typeof value === "string" || typeof value === "number"
    ? String(value)
    : "Not available";
}

function dateTime(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "Time unavailable"
    : new Intl.DateTimeFormat("en-US", {
        dateStyle: "medium", timeStyle: "short",
      }).format(date);
}

function TrustBadge({ state }: { state: FreshnessState }) {
  const copy = freshnessCopy(state);
  return <TrustStateBadge state={state} className={`${styles.badge} ${styles[copy.tone]}`} />;
}

function ReconciliationDetails({ results }: { results: unknown }) {
  if (!results || typeof results !== "object" || Array.isArray(results)) return null;
  const fields = results as Record<string, unknown>;
  const rows = COMPARISON_FIELDS.filter(([key]) => {
    const value = fields[key];
    return value && typeof value === "object" && !Array.isArray(value);
  });
  if (rows.length === 0) return null;
  return (
    <details className={styles.details}>
      <summary>View comparison fields</summary>
      <div className={styles.comparison}>
        {rows.map(([field, label]) => {
          const value = fields[field] as Record<string, unknown>;
          return (
            <div key={field} className={styles.comparisonRow}>
              <strong>{label}</strong>
              <span>Invoice: {comparisonValue(value.stored_value)}</span>
              <span>Extraction: {comparisonValue(value.extracted_value)}</span>
              <span>{comparisonValue(value.result).replaceAll("_", " ")}</span>
            </div>
          );
        })}
      </div>
    </details>
  );
}

export default function InvoiceTrustHistory({
  invoiceId,
  currentVersionId,
  currentVersionNumber,
  latestExtractionId,
}: {
  invoiceId: string;
  currentVersionId: string;
  currentVersionNumber: number;
  latestExtractionId: string | null;
}) {
  const api = useOrganizationApi();
  const [validations, setValidations] = useState<ValidationHistoryItem[]>([]);
  const [reconciliations, setReconciliations] = useState<ReconciliationHistoryItem[]>([]);
  const [validationLoading, setValidationLoading] = useState(true);
  const [reconciliationLoading, setReconciliationLoading] = useState(true);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [reconciliationError, setReconciliationError] = useState<string | null>(null);
  const [validationMore, setValidationMore] = useState(false);
  const [reconciliationMore, setReconciliationMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState<"validation" | "reconciliation" | null>(null);
  const [reload, setReload] = useState(0);
  const [isRunning, setIsRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const path: `/${string}` = `/invoices/${encodeURIComponent(invoiceId)}`;
    async function load() {
      setValidationLoading(true);
      setReconciliationLoading(true);
      setValidationError(null);
      setReconciliationError(null);
      const [validationResult, reconciliationResult] = await Promise.allSettled([
        api.fetch<ValidationHistoryItem[]>(`${path}/validations?limit=${PAGE_SIZE}&offset=0`, { cache: "no-store" }),
        api.fetch<ReconciliationHistoryItem[]>(`${path}/reconciliations?limit=${PAGE_SIZE}&offset=0`, { cache: "no-store" }),
      ]);
      if (cancelled) return;
      if (validationResult.status === "fulfilled") {
        setValidations(validationResult.value);
        setValidationMore(validationResult.value.length === PAGE_SIZE);
      } else {
        setValidations([]);
        setValidationMore(false);
        setValidationError(historyErrorMessage(validationResult.reason));
      }
      if (reconciliationResult.status === "fulfilled") {
        setReconciliations(reconciliationResult.value);
        setReconciliationMore(reconciliationResult.value.length === PAGE_SIZE);
      } else {
        setReconciliations([]);
        setReconciliationMore(false);
        setReconciliationError(historyErrorMessage(reconciliationResult.reason));
      }
      setValidationLoading(false);
      setReconciliationLoading(false);
    }
    void load();
    return () => { cancelled = true; };
  }, [api, invoiceId, reload]);

  async function loadMore(kind: "validation" | "reconciliation") {
    if (loadingMore) return;
    setLoadingMore(kind);
    const current = kind === "validation" ? validations : reconciliations;
    const resource = kind === "validation" ? "validations" : "reconciliations";
    try {
      const path: `/${string}` = `/invoices/${encodeURIComponent(invoiceId)}/${resource}?limit=${PAGE_SIZE}&offset=${current.length}`;
      if (kind === "validation") {
        const rows = await api.fetch<ValidationHistoryItem[]>(path, { cache: "no-store" });
        setValidations((previous) => [...previous, ...rows]);
        setValidationMore(rows.length === PAGE_SIZE);
      } else {
        const rows = await api.fetch<ReconciliationHistoryItem[]>(path, { cache: "no-store" });
        setReconciliations((previous) => [...previous, ...rows]);
        setReconciliationMore(rows.length === PAGE_SIZE);
      }
    } catch (error) {
      if (kind === "validation") setValidationError(historyErrorMessage(error));
      else setReconciliationError(historyErrorMessage(error));
    } finally {
      setLoadingMore(null);
    }
  }

  const retry = () => setReload((value) => value + 1);
  async function runReconciliation() {
    if (!latestExtractionId || isRunning) return;
    setIsRunning(true);
    setRunError(null);
    try {
      await api.fetch(
        `/invoices/${encodeURIComponent(invoiceId)}/reconciliation?extraction_id=${encodeURIComponent(latestExtractionId)}`,
        { method: "POST" },
      );
      setReload((value) => value + 1);
    } catch (error) {
      setRunError(historyErrorMessage(error));
    } finally {
      setIsRunning(false);
    }
  }
  return (
    <>
      <section className={styles.card} aria-labelledby="validation-history-title">
        <div className={styles.heading}>
          <div>
            <h2 id="validation-history-title">Validation history</h2>
            <p>Past checks remain useful evidence. Duplicate clearance needs a fresh check before a current decision.</p>
          </div>
        </div>
        {validationLoading ? <p className={styles.message}>Loading validation history…</p> :
          validationError && validations.length === 0 ? <div className={styles.message} role="alert">{validationError} <button onClick={retry}>Retry</button></div> :
          validations.length === 0 ? <p className={styles.message}>{historyEmptyMessage("validation")}</p> :
          <ol className={styles.list}>{validations.map((item) => (
            <li key={item.id} className={styles.item}>
              <div className={styles.itemTop}>
                <strong>{validationOutcome(item)}</strong>
                <TrustBadge state={item.freshness_state} />
              </div>
              <p className={styles.meta}>{dateTime(item.performed_at)} · {sourceVersionCopy(item.source_invoice_version_id, currentVersionId, currentVersionNumber)}</p>
              <p className={styles.explanation}>{freshnessCopy(item.freshness_state).explanation}</p>
              <p className={styles.meta}>Invoice authority: {freshnessCopy(item.authority_freshness_state).label}. {item.passed_checks.length} passed, {item.failed_checks.length} failed, {item.warnings.length} warnings.</p>
              {item.failed_checks.length > 0 && <p className={styles.explanation}>Issues: {item.failed_checks.map((check) => check.message).join("; ")}</p>}
            </li>
          ))}</ol>}
        {validationMore && <button className={styles.more} disabled={loadingMore !== null} onClick={() => void loadMore("validation")}>{loadingMore === "validation" ? "Loading…" : "Load earlier validations"}</button>}
        {validationError && validations.length > 0 && <p className={styles.message} role="alert">{validationError}</p>}
      </section>

      <section className={styles.card} aria-labelledby="reconciliation-history-title">
        <div className={styles.heading}>
          <div>
            <h2 id="reconciliation-history-title">Reconciliation history</h2>
            <p>Each run compares the invoice with extraction evidence. The latest run may still be outdated.</p>
          </div>
          {latestExtractionId && <button className={styles.runButton} disabled={isRunning} onClick={() => void runReconciliation()}>{isRunning ? "Reconciling…" : "Run reconciliation"}</button>}
        </div>
        {runError && <p className={styles.message} role="alert">{runError}</p>}
        {reconciliationLoading ? <p className={styles.message}>Loading reconciliation history…</p> :
          reconciliationError && reconciliations.length === 0 ? <div className={styles.message} role="alert">{reconciliationError} <button onClick={retry}>Retry</button></div> :
          reconciliations.length === 0 ? <p className={styles.message}>{historyEmptyMessage("reconciliation")}</p> :
          <ol className={styles.list}>{reconciliations.map((item, index) => (
            <li key={item.id} className={styles.item}>
              <div className={styles.itemTop}>
                <strong>{index === 0 ? "Latest run · " : "Earlier run · "}{reconciliationOutcome(item)}</strong>
                <TrustBadge state={item.freshness_state} />
              </div>
              <p className={styles.meta}>{dateTime(item.performed_at)} · {sourceVersionCopy(item.source_invoice_version_id, currentVersionId, currentVersionNumber)}</p>
              <p className={styles.explanation}>{freshnessCopy(item.freshness_state).explanation}</p>
              <ReconciliationDetails results={item.results} />
            </li>
          ))}</ol>}
        {reconciliationMore && <button className={styles.more} disabled={loadingMore !== null} onClick={() => void loadMore("reconciliation")}>{loadingMore === "reconciliation" ? "Loading…" : "Load earlier reconciliations"}</button>}
        {reconciliationError && reconciliations.length > 0 && <p className={styles.message} role="alert">{reconciliationError}</p>}
      </section>
    </>
  );
}
