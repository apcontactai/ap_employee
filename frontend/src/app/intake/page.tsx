"use client";

import { useState, type FormEvent } from "react";
import AppShell from "../AppShell";
import { useAuth, useOrganizationApi } from "../AuthProvider";
import { ApiError } from "../../lib/api";
import { canDownload, scanProgress, type SecurityAttachment } from "../../lib/document-security";
import Understanding from "./Understanding";
import ReviewQueue from "./ReviewQueue";
import InboundEmail from "./InboundEmail";

type Receipt = { id: string; attachments: SecurityAttachment[] };

export default function DocumentSecurityPage() {
  const { organization } = useAuth();
  const key = organization?.kind === "selected" ? organization.membership.organization_id : "unselected";
  return <SecurityReceipt key={key} />;
}

function SecurityReceipt() {
  const api = useOrganizationApi();
  const [receiptId, setReceiptId] = useState("");
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  async function refresh(event: FormEvent) {
    event.preventDefault();
    await loadReceipt(receiptId.trim());
  }

  async function loadReceipt(id: string) {
    if (!api || busy) return;
    setBusy(true); setMessage(null); setReceipt(null);
    try {
      const value = await api.fetch<Receipt>(`/intake-submissions/${encodeURIComponent(id)}`, { cache: "no-store" });
      setReceipt(value);
    } catch (error) {
      setMessage(error instanceof ApiError && error.status === 403
        ? "You do not have permission to read this receipt."
        : "This intake receipt is unavailable in your organization.");
    } finally { setBusy(false); }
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

  return <AppShell title="Document security" active="intake">
    <main className="page-content">
      <h1>Document security</h1>
      <ReviewQueue />
      <InboundEmail onReceipt={(id) => { setReceiptId(id); void loadReceipt(id); }} />
      <p>Check an intake receipt. Documents remain quarantined until a security scan permits retrieval.</p>
      <form onSubmit={refresh}>
        <label htmlFor="receipt">Intake receipt ID</label>{" "}
        <input id="receipt" required maxLength={36} value={receiptId} onChange={(event) => setReceiptId(event.target.value)} />{" "}
        <button type="submit" disabled={!api || busy}>Refresh status</button>
      </form>
      {message && <p role="alert">{message}</p>}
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
