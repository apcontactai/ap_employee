"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useAuth, useOrganizationApi } from "../AuthProvider";
import { ApiError } from "../../lib/api";
import { uploadIssue, words, type WorkflowReceipt } from "../../lib/intake-workflow";
import styles from "./intake.module.css";

export function WorkflowStatus({ receipt }: { receipt: WorkflowReceipt }) {
  return <section aria-label="Persisted processing status">
    <h2>Processing status</h2>
    <p>Source: {receipt.channel}. Receipt: <code>{receipt.id}</code>. Intake: {words(receipt.status)}.</p>
    <ul>{receipt.attachments.map((attachment) => <li key={attachment.id}>
      <strong>{attachment.filename}</strong>
      <p>Storage: {words(attachment.storage_status)}. Staging: {words(attachment.staging_status)}.</p>
      <p>Security: {words(attachment.security_status)}.
        {attachment.scan_job_status && ` Scan job: ${words(attachment.scan_job_status)}.`}
        {attachment.scan_attempt_count !== undefined && ` Attempts: ${attachment.scan_attempt_count}.`}
        {attachment.scan_next_attempt_at && ` Next scan attempt: ${attachment.scan_next_attempt_at}.`}</p>
      {attachment.failure_code && <p role="status">{words(attachment.failure_code)}. Intake recovery requires operator attention.</p>}
      {attachment.understanding && <p>Machine interpretation job: {words(attachment.understanding.job_status)}
        {attachment.understanding.outcome && `; last recorded outcome: ${words(attachment.understanding.outcome)}`}
        {attachment.understanding.classification && `; classification: ${words(attachment.understanding.classification)}`}.
        {attachment.understanding.problem && ` ${words(attachment.understanding.problem)}.`}
        {` Attempts: ${attachment.understanding.attempt_count}.`}
        {attachment.understanding.next_attempt_at && ` Next attempt: ${attachment.understanding.next_attempt_at}.`}
      </p>}
      {attachment.review && <p>Human review: {words(attachment.review.state)}. {attachment.released &&
        <Link href={`/intake/review/${encodeURIComponent(attachment.document_id!)}`}>Open trusted review workspace</Link>}</p>}
      {attachment.review?.promotion && <p>Authoritative invoice created by explicit human promotion: <Link href={`/invoices/${encodeURIComponent(attachment.review.promotion.invoice_id)}`}>Open invoice</Link>.
        {" "}Promoted version: <code>{attachment.review.promotion.invoice_version_id}</code>.</p>}
      {attachment.review?.invoice_id && !attachment.review.promotion && <p>
        <Link href={`/invoices/${encodeURIComponent(attachment.review.invoice_id)}`}>Existing authoritative invoice</Link>.
        {" "}Current review changes have not been promoted; existing invoice truth remains in effect.</p>}
    </li>)}</ul>
  </section>;
}

export default function IntakeOperations({ onReceipt }: { onReceipt: (id: string) => void }) {
  const api = useOrganizationApi();
  const { organization } = useAuth();
  const permissions = organization?.kind === "selected" ? organization.membership.permissions : [];
  const canUpload = permissions.includes("document.upload");
  const canReview = permissions.includes("document.read") && permissions.includes("invoice.review");
  const [files, setFiles] = useState<File[]>([]);
  const [pending, setPending] = useState<{ key: string; files: File[] } | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [accepted, setAccepted] = useState<string | null>(null);
  const [items, setItems] = useState<WorkflowReceipt[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [attention, setAttention] = useState(false);
  const [loading, setLoading] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const latestRead = useRef(0);

  useEffect(() => {
    if (!canReview) return;
    let active = true;
    const request = ++latestRead.current;
    api.fetch<{ items: WorkflowReceipt[]; next_offset: number | null }>("/intake-workflow?limit=20", { cache: "no-store" })
      .then((value) => { if (active && request === latestRead.current) { setItems(value.items); setNext(value.next_offset); setLoaded(true); } })
      .catch(() => { if (active && request === latestRead.current) setError("Intake history is unavailable. This does not mean there is no work. Retry refresh."); });
    return () => { active = false; };
  }, [api, canReview]);

  async function refresh(offset = 0, onlyAttention = attention) {
    if (loading) return;
    const request = ++latestRead.current;
    setLoading(true); setError(null);
    try {
      const value = await api.fetch<{ items: WorkflowReceipt[]; next_offset: number | null }>(
        `/intake-workflow?limit=20&offset=${offset}&attention_only=${onlyAttention}`, { cache: "no-store" });
      if (request === latestRead.current) {
        setItems((old) => offset ? [...old, ...value.items] : value.items);
        setNext(value.next_offset); setLoaded(true);
      }
    } catch { if (request === latestRead.current) setError("Intake history is unavailable. This does not mean there is no work. Retry refresh."); }
    finally { if (request === latestRead.current) setLoading(false); }
  }

  async function upload(event: FormEvent) {
    event.preventDefault();
    if (uploading || accepted) return;
    const issue = uploadIssue(pending?.files ?? files);
    if (issue) { setUploadError(issue); return; }
    const command = pending ?? { key: crypto.randomUUID(), files: [...files] };
    setPending(command); setUploading(true); setUploadError(null);
    const body = new FormData();
    command.files.forEach((file) => body.append("files", file));
    try {
      const receipt = await api.fetch<{ id: string }>("/intake-submissions?channel=WEB", {
        method: "POST", headers: { "Idempotency-Key": command.key }, body, cache: "no-store",
      });
      setAccepted(receipt.id); setPending(null); onReceipt(receipt.id);
      if (canReview) void refresh(0);
    } catch (error) {
      setUploadError(error instanceof ApiError && error.status === 413 ? "Upload exceeds the server's limits."
        : error instanceof ApiError && error.status === 403 ? "Upload was denied. Your permissions may have changed."
        : "Upload acknowledgement is unavailable. Retry this same upload to recover its receipt safely. You can also check intake history.");
    } finally { setUploading(false); }
  }

  return <section className={styles.operations} aria-label="Document intake operations" aria-busy={loading || uploading}>
    <h2>Submit documents</h2>
    <p>PDF, PNG or JPEG; up to 10 files, 20 MiB each and 50 MiB combined. Documents enter quarantine. Processing continues independently after receipt.</p>
    {canUpload ? <form onSubmit={upload}>
      <label htmlFor="upload-files">Source documents</label>{" "}
      <input id="upload-files" type="file" multiple accept="application/pdf,image/png,image/jpeg" disabled={uploading || !!pending || !!accepted}
        onChange={(event) => { setFiles(Array.from(event.target.files ?? [])); setUploadError(null); }} />
      <button type="submit" disabled={uploading || !!accepted}>{uploading ? "Submitting documents…" : pending ? "Retry same upload" : "Submit documents"}</button>
      {accepted && <p role="status">Durable receipt: <button type="button" onClick={() => onReceipt(accepted)}>{accepted}</button></p>}
      {(accepted || pending) && <button type="button" disabled={uploading} onClick={() => {
        setPending(null); setAccepted(null); setFiles([]); setUploadError(null);
        const input = document.getElementById("upload-files") as HTMLInputElement | null;
        if (input) input.value = "";
      }}>Start another upload</button>}
      {pending && <p>Keep this page open to retry the same request. After refresh, locate any committed receipt in intake history before starting a new upload.</p>}
      {uploadError && <p role="alert">{uploadError}</p>}
    </form> : <p>Your current membership does not include document upload.</p>}
    <h2>Intake history and attention</h2>
    {canReview ? <>
      <p>Persisted receipts from web, email and machine/API intake. Refresh to see committed changes.</p>
      <label><input type="checkbox" checked={attention} disabled={loading} onChange={(event) => {
        const checked = event.target.checked; setAttention(checked); void refresh(0, checked);
      }} /> Needs attention only</label>{" "}
      <button type="button" disabled={loading} onClick={() => void refresh()}>Refresh intake history</button>
      {loading && <p role="status">Refreshing persisted intake status…</p>}
      {error && <p role="alert">{error}</p>}
      {!loaded && !error && <p role="status">Loading intake history…</p>}
      {loaded && !loading && !error && !items.length && <p>{next === null ? "No matching receipts are available in your authorized scope." : "No matching receipts on this page. Continue to older receipts."}</p>}
      <ul className={styles.receipts}>{items.map((item) => <li key={item.id}>
        <button type="button" onClick={() => onReceipt(item.id)}>Open receipt {item.id}</button>
        <span>{item.channel} · {new Date(item.created_at).toLocaleString()} · {words(item.status)}</span>
        <span>{item.attachments.map((a) => a.filename).join(", ")}</span>
        {item.attention_required && <strong>Needs attention</strong>}
      </li>)}</ul>
      {next !== null && <button type="button" disabled={loading} onClick={() => void refresh(next)}>Load older receipts</button>}
    </> : <p>Operational history includes human review state and requires document-read and invoice-review permissions. A known receipt can still be checked below with document-read access.</p>}
  </section>;
}
