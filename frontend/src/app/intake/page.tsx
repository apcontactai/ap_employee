"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import AppShell from "../AppShell";
import { useAuth, useOrganizationApi } from "../AuthProvider";
import { ApiError } from "../../lib/api";
import { canDownload, scanProgress, type SecurityAttachment } from "../../lib/document-security";
import Understanding from "./Understanding";
import ReviewQueue from "./ReviewQueue";
import InboundEmail from "./InboundEmail";
import IntakeOperations, { WorkflowStatus } from "./IntakeOperations";
import type { WorkflowReceipt } from "../../lib/intake-workflow";

type Receipt = { id: string; attachments: SecurityAttachment[] };

export default function DocumentSecurityPage() {
  const { organization } = useAuth();
  const key = organization?.kind === "selected" ? organization.membership.organization_id : "unselected";
  return <SecurityReceipt key={key} />;
}

function SecurityReceipt() {
  const api = useOrganizationApi();
  const { organization } = useAuth();
  const canReview = organization?.kind === "selected" && organization.membership.permissions.includes("invoice.review");
  const [receiptId, setReceiptId] = useState("");
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [workflow, setWorkflow] = useState<WorkflowReceipt | null>(null);
  const latestRead = useRef(0);

  useEffect(() => {
    const id = new URL(window.location.href).searchParams.get("receipt");
    if (!id) return;
    let active = true;
    const request = ++latestRead.current;
    const path = canReview ? `/intake-workflow/${encodeURIComponent(id)}` as const
      : `/intake-submissions/${encodeURIComponent(id)}` as const;
    api.fetch<Receipt | WorkflowReceipt>(path, { cache: "no-store" }).then((value) => {
      if (active && request === latestRead.current) { setReceiptId(id); setReceipt(value); if (canReview) setWorkflow(value as WorkflowReceipt); }
    }).catch(() => { if (active && request === latestRead.current) { setReceiptId(id); setMessage("Receipt status is unavailable. Refresh status to retry."); } });
    return () => { active = false; };
  }, [api, canReview]);

  async function refresh(event: FormEvent) {
    event.preventDefault();
    await loadReceipt(receiptId.trim());
  }

  async function loadReceipt(id: string) {
    if (!api) return;
    const request = ++latestRead.current;
    setBusy(true); setMessage(null); setReceipt(null); setWorkflow(null);
    try {
      if (canReview) {
        const value = await api.fetch<WorkflowReceipt>(`/intake-workflow/${encodeURIComponent(id)}`, { cache: "no-store" });
        if (request !== latestRead.current) return;
        setReceipt(value); setWorkflow(value);
      } else {
        const value = await api.fetch<Receipt>(`/intake-submissions/${encodeURIComponent(id)}`, { cache: "no-store" });
        if (request !== latestRead.current) return;
        setReceipt(value);
      }
      setReceiptId(id);
      const url = new URL(window.location.href); url.searchParams.set("receipt", id);
      window.history.replaceState(null, "", url);
    } catch (error) {
      if (request !== latestRead.current) return;
      setMessage(error instanceof ApiError && error.status === 403
        ? "You do not have permission to read this receipt."
        : error instanceof ApiError && error.status === 404 ? "This intake receipt is unavailable in your organization."
        : "Receipt status is unavailable. Check your connection and retry; work may still be processing.");
    } finally { if (request === latestRead.current) setBusy(false); }
  }

  async function download(attachment: SecurityAttachment) {
    if (!api || busy || !canDownload(attachment)) return;
    setBusy(true); setMessage(null);
    try {
      const blob = await api.download(`/documents/${encodeURIComponent(attachment.document_id!)}/content`);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `document.${{ "application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg" }[blob.type]}`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch { setMessage("The document cannot be retrieved. Refresh its security status and try again."); }
    finally { setBusy(false); }
  }

  return <AppShell title="Document intake" active="intake">
    <main className="page-content">
      <h1>Document intake</h1>
      <IntakeOperations onReceipt={(id) => { setReceiptId(id); void loadReceipt(id); }} />
      <ReviewQueue />
      <InboundEmail onReceipt={(id) => { setReceiptId(id); void loadReceipt(id); }} />
      <p>Check an intake receipt. Documents remain quarantined until a security scan permits retrieval.</p>
      <form onSubmit={refresh}>
        <label htmlFor="receipt">Intake receipt ID</label>{" "}
        <input id="receipt" required maxLength={36} value={receiptId} onChange={(event) => setReceiptId(event.target.value)} />{" "}
        <button type="submit" disabled={!api || busy}>Refresh status</button>
      </form>
      {message && <p role="alert">{message}</p>}
      {workflow && <WorkflowStatus receipt={workflow} />}
      <div aria-live="polite">
        {receipt && <ul>{receipt.attachments.map((attachment) => <li key={attachment.id}>
          <strong>{attachment.filename}</strong> — {scanProgress(attachment)}{" "}
          <button type="button" disabled={busy || !canDownload(attachment)} onClick={() => void download(attachment)}>Download</button>
          {canDownload(attachment) && <Understanding documentId={attachment.document_id!} />}
        </li>)}</ul>}
      </div>
    </main>
  </AppShell>;
}
