"use client";

import { useState } from "react";
import { useOrganizationApi } from "../AuthProvider";

type Route = { address: string; status: string; reconciliation_required: boolean };
type Message = { id: string; received_at: string; subject: string; outcome_code: string | null;
  job_status: string | null; attempt_count: number; next_attempt_at: string | null; submission_id: string | null };
type Detail = Message & { context: { from?: string; to?: string; body?: string; body_truncated?: boolean } | null;
  parts: { id: string; filename: string; disposition: string; part_order: number; size_bytes: number }[] };

const words = (value: string) => value.toLowerCase().replaceAll("_", " ");

export default function InboundEmail({ onReceipt }: { onReceipt: (id: string) => void }) {
  const api = useOrganizationApi();
  const [routes, setRoutes] = useState<Route[]>([]);
  const [messages, setMessages] = useState<Message[]>([]);
  const [selected, setSelected] = useState<Detail | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    if (!api || busy) return;
    setBusy(true); setError(null); setSelected(null); setMessages([]); setRoutes([]);
    try {
      const [route, recent] = await Promise.all([
        api.fetch<{ routes: Route[] }>("/email-intake-route", { cache: "no-store" }),
        api.fetch<{ messages: Message[] }>("/inbound-messages?limit=25", { cache: "no-store" }),
      ]);
      setRoutes(route.routes); setMessages(recent.messages);
    } catch { setError("Email intake status is unavailable. Check your organization and document-read access."); }
    finally { setBusy(false); }
  }

  async function detail(id: string) {
    if (!api || busy) return;
    setBusy(true); setError(null); setSelected(null);
    try { setSelected(await api.fetch<Detail>(`/inbound-messages/${encodeURIComponent(id)}`, { cache: "no-store" })); }
    catch { setError("This email receipt is unavailable in your organization."); }
    finally { setBusy(false); }
  }

  return <section aria-label="AP email intake">
    <h2>AP email intake</h2>
    <p>Message text is context. Invoice authority still requires human review.</p>
    <button type="button" disabled={!api || busy} onClick={() => void refresh()}>Refresh email receipts</button>
    {error && <p role="alert">{error}</p>}
    <div aria-live="polite">
      {routes.map((route) => <p key={route.address}>
        AP inbox: <strong>{route.address}</strong> ({words(route.status)}){" "}
        <button type="button" onClick={() => void navigator.clipboard.writeText(route.address).catch(() => setError("Copy is unavailable; select the inbox address to copy it."))}>Copy address</button>
        {route.reconciliation_required && <span> — Mailbox reconciliation required; contact your operator.</span>}
      </p>)}
      <ul>{messages.map((message) => <li key={message.id}>
        <button type="button" disabled={busy} onClick={() => void detail(message.id)}>{message.subject || "Email receipt"}</button>
        {" — EMAIL — "}{new Date(message.received_at).toLocaleString()}: {words(message.outcome_code ?? message.job_status ?? "pending")}
        {message.next_attempt_at && <span> — retry after {new Date(message.next_attempt_at).toLocaleString()}</span>}
      </li>)}</ul>
      {selected && <article aria-label="Inbound email receipt">
        <h3>{selected.subject || "Email receipt"}</h3>
        <p>Source: EMAIL. State: {words(selected.outcome_code ?? selected.job_status ?? "pending")}. Attempts: {selected.attempt_count}.</p>
        {selected.submission_id && <button type="button" onClick={() => onReceipt(selected.submission_id!)}>Open canonical intake status</button>}
        <ol>{selected.parts.map((part) => <li key={part.id}>{part.filename}: {words(part.disposition)} ({part.size_bytes} bytes)</li>)}</ol>
        <details><summary>Private message context</summary>
          <p>Claimed sender: {selected.context?.from || "Unavailable"}</p>
          <p>Recipients: {selected.context?.to || "Unavailable"}</p>
          <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{selected.context?.body || "No plain-text context available."}</pre>
          {selected.context?.body_truncated && <p>Context excerpt was truncated.</p>}
        </details>
      </article>}
    </div>
  </section>;
}
