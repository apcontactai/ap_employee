"use client";
import Link from "next/link";
import { useState } from "react";
import { useOrganizationApi } from "../AuthProvider";

export default function ReviewQueue() {
  const api = useOrganizationApi();
  const [items, setItems] = useState<{ document_id: string; filename: string; state: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [next, setNext] = useState<number | null>(null);
  async function load(offset = 0) {
    setBusy(true); setMessage("");
    try {
      const result = await api.fetch<{ items: typeof items; next_offset: number | null }>(`/document-reviews?limit=50&offset=${offset}`, { cache: "no-store" });
      setItems((old) => offset ? [...old, ...result.items] : result.items); setNext(result.next_offset);
      if (!result.items.length && !offset) setMessage("No documents are available for review.");
    } catch { setMessage("The review queue is unavailable. Check your document and review permissions."); }
    finally { setBusy(false); }
  }
  return <section aria-label="Document review queue">
    <h2>Document review</h2><p>Review source facts and deliberately promote trusted invoice data.</p>
    <button disabled={busy} onClick={() => void load()}>Refresh review queue</button>
    <p role="status">{message}</p>
    <ul>{items.map((item) => <li key={item.document_id}><Link href={`/intake/review/${item.document_id}`}>{item.filename}</Link> — {item.state.toLowerCase().replaceAll("_", " ")}</li>)}</ul>
    {next !== null && <button disabled={busy} onClick={() => void load(next)}>Load more documents</button>}
  </section>;
}
