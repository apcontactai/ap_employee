"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import AppShell from "../../../AppShell";
import { useAuth, useOrganizationApi } from "../../../AuthProvider";
import { ApiError } from "../../../../lib/api";
import { addHumanLine, changeLineDisposition, commandFor, editValue, issueLabel, promotionPayload, reviewError,
  type Candidate, type PendingCommand, type Receipt, type ReviewedValue, type ReviewState, type Snapshot } from "../../../../lib/document-review";
import styles from "./review.module.css";

function words(value: string) { return value.toLowerCase().replaceAll("_", " "); }

function ValueEditor({ name, value, machine, documentId, disabled, onChange, showPage }: {
  name: string; value: ReviewedValue; machine?: Candidate; documentId: string; disabled: boolean;
  onChange: (value: ReviewedValue) => void; showPage: (page: number) => void;
}) {
  return <div className={styles.field}>
    <label><strong>{words(name)}</strong><input disabled={disabled} maxLength={2000} value={value.value ?? ""}
      onChange={(event) => onChange(editValue(value, event.target.value))} /></label>
    <small>Machine: {machine?.status === "EXTRACTED" ? machine.value : words(machine?.status ?? "not observed")}</small>
    {machine?.raw && machine.raw !== machine.value && <small>Observed: {machine.raw}</small>}
    {value.basis !== "MACHINE_CANDIDATE" && value.source_field_id && <small>Corrected during human review</small>}
    <small>Reviewed: {words(value.state)} · {value.basis === "HUMAN_ASSERTION" ? "Human-entered · no source evidence asserted" : words(value.basis)}</small>
    <div><label>Value basis <select disabled={disabled} value={value.basis} onChange={(event) => {
      const basis = event.target.value as ReviewedValue["basis"];
      onChange({ ...value, basis, evidence_ids: [], citation: basis === "HUMAN_SOURCE_READING"
        ? { document_id: documentId, page: 1, box: [0, 0, 1, 1], text: "" } : null });
    }}>
      {!["HUMAN_ASSERTION", "HUMAN_SOURCE_READING"].includes(value.basis) && <option value={value.basis}>{words(value.basis)}</option>}
      <option value="HUMAN_ASSERTION">Human assertion</option><option value="HUMAN_SOURCE_READING">Human source reading</option>
    </select></label></div>
    {value.citation && <fieldset disabled={disabled}><legend>Human source citation</legend>
      <label>Page <input type="number" min={1} max={20} value={value.citation.page} onChange={(event) => onChange({ ...value, citation: { ...value.citation!, page: Number(event.target.value) } })} /></label>
      <label>Visible source text <input maxLength={400} value={value.citation.text} onChange={(event) => onChange({ ...value, citation: { ...value.citation!, text: event.target.value } })} /></label>
      <label>Region: left, top, right, bottom (0–1)<input value={value.citation.box.join(", ")} onChange={(event) => {
        const box = event.target.value.split(",").map(Number);
        if (box.length === 4 && box.every(Number.isFinite)) onChange({ ...value, citation: { ...value.citation!, box: box as [number, number, number, number] } });
      }} /></label>
    </fieldset>}
    {machine?.evidence.length ? <details><summary>Machine source evidence</summary><ul>{machine.evidence.map((e) => <li key={e.id}>
      <button type="button" onClick={() => showPage(e.page)}>Page {e.page}</button>: {e.text}
      <small>Region {e.location.box.join(", ")}</small>
      <button type="button" disabled={disabled} onClick={() => onChange({ ...value, basis: "HUMAN_SOURCE_READING",
        source_field_id: machine.id, evidence_ids: [e.id], citation: { document_id: documentId, page: e.page,
          box: e.location.box as [number, number, number, number], text: e.text } })}>Use this source region for the reviewed value</button>
    </li>)}</ul></details> : null}
    {value.state !== "RESOLVED" && <small>The value remains absent until explicitly resolved.</small>}
  </div>;
}

export default function DocumentReviewPage() {
  const { documentId } = useParams<{ documentId: string }>();
  const { organization } = useAuth();
  return <Workspace key={`${organization?.kind === "selected" ? organization.membership.organization_id : "none"}:${documentId}`} documentId={documentId} />;
}

function Workspace({ documentId }: { documentId: string }) {
  const api = useOrganizationApi();
  const { organization } = useAuth();
  const membership = organization?.kind === "selected" ? organization.membership : null;
  const canEdit = !!membership?.permissions.includes("invoice.correct");
  const [state, setState] = useState<ReviewState | null>(null);
  const [draft, setDraft] = useState<Snapshot | null>(null);
  const [comparison, setComparison] = useState<ReviewState | null>(null);
  const [recoveryDraft, setRecoveryDraft] = useState<Snapshot | null>(null);
  const [vendors, setVendors] = useState<{ id: string; name: string }[]>([]);
  const [target, setTarget] = useState("");
  const [reason, setReason] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [history, setHistory] = useState<{ id: string; number: number; operation: string; actor_user_id: string; created_at: string; promotion: Receipt | null }[]>([]);
  const [historyDetail, setHistoryDetail] = useState<Snapshot | null>(null);
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const pending = useRef<PendingCommand | null>(null);
  const path = `/documents/${encodeURIComponent(documentId)}/review` as const;

  function adopt(result: ReviewState) { setState(result); setDraft(result.revision ? structuredClone(result.revision.snapshot) : null); setReceipt(result.promotion); setComparison(null); setConfirm(false); }
  async function load(compare = false) {
    setBusy(true); setMessage("");
    try { const result = await api.fetch<ReviewState>(path, { cache: "no-store" }); if (compare) setComparison(result); else adopt(result); }
    catch (error) { setMessage(reviewError(error instanceof ApiError ? error.status : 0)); }
    finally { setBusy(false); }
  }
  useEffect(() => {
    let active = true;
    void api.fetch<ReviewState>(path, { cache: "no-store" }).then((result) => { if (active) adopt(result); })
      .catch((error) => { if (active) setMessage(reviewError(error instanceof ApiError ? error.status : 0)); });
    if (membership?.permissions.includes("vendor.read")) void api.fetch<{ id: string; name: string }[]>("/vendors?limit=100")
      .then((result) => { if (active) setVendors(result); }).catch(() => { if (active) setMessage("Vendor choices are unavailable. An existing vendor must be deliberately selected."); });
    return () => { active = false; };
  }, [api, path, membership]);
  useEffect(() => () => { if (blobUrl) URL.revokeObjectURL(blobUrl); }, [blobUrl]);

  async function command(operation: "initialize" | "save" | "reopen" | "promote", selectedState = state) {
    if (!state || busy) return;
    const activeState = selectedState ?? state;
    if (operation === "promote" && (activeState.target_invoice_id || activeState.revision?.snapshot.target_invoice_id)
      && !(activeState.target_invoice_row_version ?? activeState.invoice_row_version)) {
      setMessage("Load the selected Invoice's concurrency token before promotion."); return;
    }
    const body = operation === "initialize" ? { source_attempt_id: state.machine.attempt_id, target_invoice_id: target.trim() || null }
      : operation === "save" ? { source_attempt_id: state.revision!.source_attempt_id, snapshot: draft }
      : operation === "reopen" ? { expected_invoice_row_version: activeState.target_invoice_row_version ?? activeState.invoice_row_version }
      : promotionPayload(activeState, reason);
    const expected = operation === "initialize" ? null : activeState.row_version;
    const intent = commandFor(pending.current, operation, body, expected, () => crypto.randomUUID());
    pending.current = intent; setBusy(true); setMessage("");
    try {
      const result = await api.fetch<ReviewState | Receipt>(`${path}${["reopen", "promote"].includes(operation) ? `/${operation}` : ""}`, {
        method: operation === "save" ? "PUT" : "POST", body: intent.body,
        headers: { "Idempotency-Key": intent.key, ...(expected ? { "If-Match": `"${expected}"` } : {}) },
      });
      if (operation === "promote") { setReceipt(result as Receipt); setConfirm(false); setMessage("Promoted. The committed receipt is shown below.");
        const refreshed = await api.fetch<ReviewState>(path, { cache: "no-store" }); adopt(refreshed);
      } else {
        if (operation === "reopen" && !activeState.invoice_id) setRecoveryDraft(draft);
        adopt(result as ReviewState);
      }
      pending.current = null;
    } catch (error) { setMessage(reviewError(error instanceof ApiError ? error.status : 0, error instanceof ApiError ? error.message : undefined)); }
    finally { setBusy(false); }
  }
  async function source() {
    setBusy(true);
    try { const blob = await api.download(`/documents/${encodeURIComponent(documentId)}/content`); setBlobUrl(URL.createObjectURL(blob)); }
    catch { setMessage("Source retrieval is unavailable. Refresh security status and your access."); }
    finally { setBusy(false); }
  }
  async function loadHistory() {
    try { setHistory(await api.fetch<typeof history>(`${path}/revisions?limit=50`, { cache: "no-store" })); }
    catch { setMessage("Review history is unavailable with your current access."); }
  }
  const dirty = !!state?.revision && JSON.stringify(draft) !== JSON.stringify(state.revision.snapshot);
  const disabled = busy || !canEdit || !!receipt;
  const permission = state?.invoice_id || state?.revision?.snapshot.target_invoice_id ? "invoice.read" : "invoice.create";
  return <AppShell title="Document review" active="intake"><main className={`page-content ${styles.workspace}`}>
    <Link href="/intake">Back to intake</Link><h1>Review invoice source facts</h1>
    <p>Saving keeps human review history. Explicit promotion creates trusted invoice data.</p>
    <p role="status" aria-live="polite">{message}</p>
    <button disabled={busy} onClick={() => void load(!!draft)}>Load latest saved revision{draft ? " for comparison" : ""}</button>
    {comparison && <section className={styles.notice}><h2>Latest saved revision {comparison.revision?.number}</h2>
      <p>Your local edits remain in the form. Compare them with the saved values below.</p><pre>{JSON.stringify(comparison.revision?.snapshot, null, 2)}</pre>
      {comparison.target_invoice_id && <p>Selected Invoice {comparison.target_invoice_id}; current version {comparison.target_invoice_current_version_id}. {comparison.target_invoice_baseline_stale ? "The saved review baseline is stale." : "The saved baseline is current."}</p>}
      {comparison.can_reconcile_target && <><p>Reconciliation starts a new revision from current authoritative values. Your local form will remain available below for reference.</p>
        <button disabled={busy || !canEdit} onClick={() => void command("reopen", comparison)}>Reconcile with current Invoice baseline</button></>}
      <button onClick={() => adopt(comparison)}>Use latest saved revision and replace local edits</button></section>}
    {recoveryDraft && <details><summary>Local edits retained before target reconciliation</summary><pre>{JSON.stringify(recoveryDraft, null, 2)}</pre></details>}
    {!state && <p>Loading document review…</p>}
    {state && <><p>Review: {words(state.state)}. Machine classification: {words(state.machine.classification ?? "unknown")}.</p>
      {state.invoice_id && <p><Link href={`/invoices/${state.invoice_id}`}>Existing authoritative Invoice</Link>. Draft review changes take effect only after promotion; reclassification does not cancel this Invoice.</p>}
      {!state.invoice_id && state.target_invoice_id && <p>Selected existing Invoice <Link href={`/invoices/${state.target_invoice_id}`}>{state.target_invoice_id}</Link>; current version {state.target_invoice_current_version_id}. {state.target_invoice_baseline_stale && "The target changed; load the latest saved revision to reconcile before promotion."}</p>}
      {state.source_attempt_changed && <p className={styles.notice}>A newer machine attempt exists. This review retains its selected source attempt; no machine result was substituted.</p>}
      <div className={styles.columns}><section className={styles.source}><h2>Source document</h2>
        <button disabled={busy} onClick={() => void source()}>Open source viewer / download</button>
        {blobUrl && <><p><a href={blobUrl} download={`source-${documentId}`}>Download source</a> · Page <input type="number" min={1} max={20} value={page} onChange={(e) => setPage(Number(e.target.value))} /></p>
          <iframe title="Released source document" src={`${blobUrl}#page=${page}`} sandbox="" referrerPolicy="no-referrer" /></>}
        <p>Evidence coordinates refer to the original source page. Human citations remain distinct from machine evidence.</p>
      </section><section><h2>Reviewed values</h2>
      {!state.revision && <><label>Existing Invoice ID (optional, deliberate selection)<input value={target} onChange={(event) => setTarget(event.target.value)} /></label>
        <button disabled={busy || !canEdit || !state.machine.attempt_id} onClick={() => void command("initialize")}>Start human review</button></>}
      {draft && <><fieldset disabled={disabled}><legend>Document and authorized context</legend>
        <label>Classification <select value={draft.classification} onChange={(e) => setDraft({ ...draft, classification: e.target.value as Snapshot["classification"] })}>
          {["INVOICE", "SUPPORTING_DOCUMENT", "OTHER", "UNKNOWN"].map((value) => <option key={value} value={value}>{words(value)}</option>)}</select></label>
        <label>Existing vendor <select value={draft.vendor_id ?? ""} onChange={(e) => setDraft({ ...draft, vendor_id: e.target.value || null })}>
          <option value="">Select an existing vendor deliberately</option>{vendors.map((vendor) => <option value={vendor.id} key={vendor.id}>{vendor.name}</option>)}</select></label>
        <label>Existing Vendor ID (deliberate selection)<input value={draft.vendor_id ?? ""} onChange={(e) => setDraft({ ...draft, vendor_id: e.target.value || null })} /></label>
        <label>Legal entity <select disabled={!!draft.target_invoice_id} value={draft.legal_entity_id ?? ""} onChange={(e) => setDraft({ ...draft, legal_entity_id: e.target.value || null })}>
          <option value="">Organization-level transitional scope</option>{membership?.legal_entities.filter((entity) => entity.status === "ACTIVE").map((entity) => <option key={entity.legal_entity_id} value={entity.legal_entity_id}>{entity.name}</option>)}</select></label>
        <label><input type="checkbox" checked={draft.source_complete} onChange={(e) => setDraft({ ...draft, source_complete: e.target.checked })} /> I reviewed enough source content to establish one complete invoice</label>
        <label><input type="checkbox" checked={draft.multiple_invoices} onChange={(e) => setDraft({ ...draft, multiple_invoices: e.target.checked })} /> Source contains multiple independent invoices</label>
      </fieldset>
      {Object.entries(draft.headers).map(([name, value]) => <ValueEditor key={name} name={name} value={value} documentId={documentId} disabled={disabled}
        machine={state.machine.headers.find((f) => f.name === name)} showPage={setPage}
        onChange={(changed) => setDraft({ ...draft, headers: { ...draft.headers, [name]: changed } })} />)}
      </>}
      </section></div>
      {draft && <section><h2>Reviewed lines</h2><p>Every machine row remains included, explicitly excluded, or unresolved.</p>
        {draft.lines.map((line, index) => <fieldset key={line.id} disabled={disabled} className={styles.line}><legend>Line {index + 1} · {words(line.origin)}{line.source_line_position ? ` · source row ${line.source_line_position}` : ""}</legend>
          <label>Outcome <select value={line.disposition} onChange={(e) => setDraft(changeLineDisposition(draft, line.id, e.target.value as typeof line.disposition))}>
            <option value="INCLUDED">Included</option><option value="EXCLUDED_BY_HUMAN">Excluded by human</option><option value="UNRESOLVED">Unresolved</option></select></label>
          {Object.entries(line.fields).map(([name, value]) => <ValueEditor key={name} name={name} value={value} documentId={documentId} disabled={disabled || line.disposition !== "INCLUDED"}
            machine={state.machine.lines.find((row) => row.position === line.source_line_position)?.fields.find((f) => f.name === name)} showPage={setPage}
            onChange={(changed) => setDraft({ ...draft, lines: draft.lines.map((item) => item.id === line.id ? { ...item, fields: { ...item.fields, [name]: changed } } : item) })} />)}
        </fieldset>)}
        <button disabled={disabled || draft.lines.length >= 400} onClick={() => setDraft(addHumanLine(draft, crypto.randomUUID()))}>Add missed line (human-entered)</button>
      </section>}
      {state.revision && <section className={styles.actions}><h2>Save and promote</h2>
        <button disabled={disabled || !dirty} onClick={() => void command("save")}>Save reviewed revision</button>
        {dirty && <p>Save your changes before promotion.</p>}
        {state.readiness && <><p>Saved revision: {state.readiness.ready ? "Ready to promote" : "Needs review"}.</p>
          <ul>{state.readiness.blockers.map((problem) => <li key={problem}>{draft ? issueLabel(problem, draft) : words(problem)}</li>)}</ul>
          <p>Amount consistency: {words(state.readiness.amount_consistency)}.</p>
          <details><summary>Optional unresolved facts ({state.readiness.unresolved_optional.length})</summary><ul>{state.readiness.unresolved_optional.map((problem) => <li key={problem}>{draft ? issueLabel(problem, draft) : words(problem)}</li>)}</ul></details></>}
        {!receipt && <><label>Final promotion reason<textarea maxLength={2000} value={reason} disabled={busy} onChange={(e) => setReason(e.target.value)} /></label>
          <label><input type="checkbox" checked={confirm} disabled={busy || dirty || !state.readiness?.ready} onChange={(e) => setConfirm(e.target.checked)} /> I deliberately promote this saved revision as trusted invoice data, including the displayed optional omissions.</label>
          <button disabled={busy || dirty || !confirm || !reason.trim() || !canEdit || !membership?.permissions.includes(permission) || !state.readiness?.ready || state.target_invoice_baseline_stale} onClick={() => void command("promote")}>Promote reviewed invoice data</button></>}
        {receipt && <div className={styles.receipt}><h3>Promoted</h3><p>Receipt {receipt.id}</p>
          <Link href={`/invoices/${receipt.invoice_id}`}>Open Invoice</Link><p>Authoritative version {receipt.invoice_version_id}</p>
          {state.can_reopen && <button disabled={busy || !canEdit || !membership?.permissions.includes("invoice.read")} onClick={() => void command("reopen")}>Reopen for a versioned correction</button>}</div>}
        <button disabled={busy} onClick={() => void loadHistory()}>View review and promotion history</button>
        <ol>{history.map((item) => <li key={item.id}>Revision {item.number} · {words(item.operation)} · {item.created_at} · human {item.actor_user_id}
          <button onClick={() => void api.fetch<{ snapshot: Snapshot }>(`${path}/revisions/${item.id}`, { cache: "no-store" }).then((r) => setHistoryDetail(r.snapshot)).catch(() => setMessage("Historical revision unavailable."))}>Read snapshot</button>
          {item.promotion && <span> · Promoted version {item.promotion.invoice_version_id}</span>}</li>)}</ol>
        {historyDetail && <details open><summary>Historical reviewed snapshot</summary><pre>{JSON.stringify(historyDetail, null, 2)}</pre></details>}
      </section>}
    </>}
  </main></AppShell>;
}
