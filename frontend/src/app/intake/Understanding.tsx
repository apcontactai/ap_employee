"use client";

import { useState } from "react";
import { useOrganizationApi } from "../AuthProvider";

type Evidence = { id: string; page: number; text: string; location: { box: number[]; element: string } };
type Candidate = { name: string; status: string; raw: string | null; value: string | null; evidence: Evidence[] };
type Result = { classification: string | null; processing_state: string; problem: string | null;
  job_status?: string; attempt_count?: number; next_attempt_at?: string | null;
  headers: Candidate[]; lines: { position: number; fields: Candidate[] }[]; pages: { number: number; problem: string }[] };

function words(value: string) { return value.toLowerCase().replaceAll("_", " "); }

function Fields({ fields }: { fields: Candidate[] }) {
  return <dl>{fields.map((field) => <div key={field.name}>
    <dt>{words(field.name)}</dt>
    <dd>{field.status === "EXTRACTED" ? field.value : words(field.status)}
      {field.raw && field.raw !== field.value && <p>Observed: {field.raw}</p>}
      {field.evidence.length > 0 && <details><summary>Source evidence</summary>
        <ul>{field.evidence.map((e) => <li key={e.id}>Page {e.page}: {e.text}
          <small> — source region {e.location.box.map((n) => n.toFixed(3)).join(", ")}</small>
        </li>)}</ul></details>}
    </dd>
  </div>)}</dl>;
}

export default function Understanding({ documentId }: { documentId: string }) {
  const api = useOrganizationApi();
  const [result, setResult] = useState<Result | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function refresh() {
    if (!api || busy) return;
    setBusy(true); setResult(null); setError(null);
    try { setResult(await api.fetch<Result>(`/documents/${encodeURIComponent(documentId)}/understanding`, { cache: "no-store" })); }
    catch { setError("Understanding is unavailable. Check document security status and your access, then retry."); }
    finally { setBusy(false); }
  }
  return <section aria-label="Document understanding">
    <button type="button" disabled={!api || busy} onClick={() => void refresh()}>View understanding</button>
    {error && <p role="alert">{error}</p>}
    {result && <div aria-live="polite">
      <p>Machine candidates require review. They have not created or changed invoice accounting records.</p>
      <p>Type: {words(result.classification ?? "not classified")}. State: {words(result.processing_state)}.</p>
      {result.problem && <p>{words(result.problem)}</p>}
      {result.next_attempt_at && <p>Next processing attempt: {result.next_attempt_at}</p>}
      {result.pages.filter((p) => p.problem !== "NONE").map((p) => <p key={p.number}>Page {p.number}: {words(p.problem)}</p>)}
      <Fields fields={result.headers} />
      {result.lines.map((line) => <section key={line.position}><h3>Line {line.position}</h3><Fields fields={line.fields} /></section>)}
    </div>}
  </section>;
}
