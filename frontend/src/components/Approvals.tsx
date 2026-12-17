import { useState } from "react";
import { api } from "../lib/api";
import { dateTime, label } from "../lib/format";
import { useAction, useApi } from "../lib/hooks";
import { AiNote, Citations, Empty, Feedback, PageHead, Pill } from "./ui";

/** Human-approval inbox (L2): review, edit, approve or reject agent drafts. */
export default function Approvals() {
  const [status, setStatus] = useState("pending");
  const { data, error, loading, reload } = useApi<any[]>("/agents/v1/approvals", { status });
  return (
    <>
      <PageHead title="Approvals" intro="Drafts prepared by the AI agents. Nothing is saved, released or submitted until you approve it."
        actions={<label>Show<select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="pending">Waiting for me</option><option value="approved,rejected,expired,failed">Decided</option></select></label>} />
      <Feedback error={error} loading={loading} />
      {data && !data.length && <Empty>Nothing is waiting for your approval.</Empty>}
      {data?.map((a) => <ApprovalItem key={a.id} a={a} onDone={reload} />)}
    </>
  );
}

function ApprovalItem({ a, onDone }: { a: any; onDone: () => void }) {
  const [draft, setDraft] = useState(a.draft ?? "");
  const [reason, setReason] = useState("");
  const act = useAction();
  async function decide(decision: "approve" | "reject") {
    const r = await act.run(() => api(`/agents/v1/approvals/${a.id}/decide`, {
      body: { decision, reason: reason || undefined, edited_content: a.editable_field && decision === "approve" ? draft : undefined } }));
    if (r) onDone();
  }
  return (
    <div className="section">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h3>{a.summary}</h3><Pill value={a.status} />
      </div>
      <p className="small muted">{label(a.kind)} from the {label(a.agent)} agent, requested {dateTime(a.created_at)}
        {a.status === "pending" && <>, expires {dateTime(a.expires_at)}</>}</p>
      {a.draft && (a.status === "pending" && a.editable_field
        ? <label>Draft (you can edit before approving)<textarea value={draft} onChange={(e) => setDraft(e.target.value)} rows={10} /></label>
        : <pre style={{ whiteSpace: "pre-wrap", font: "inherit" }}>{a.draft}</pre>)}
      <Citations items={a.citations} />
      <AiNote />
      {a.status === "pending" ? (
        <div className="row" style={{ marginTop: 12 }}>
          <label style={{ flex: 1 }}>Reason (needed when rejecting)<input value={reason} onChange={(e) => setReason(e.target.value)} /></label>
          <button disabled={act.busy} onClick={() => decide("approve")}>Approve</button>
          <button className="secondary" disabled={act.busy || !reason} onClick={() => decide("reject")}>Reject</button>
        </div>
      ) : a.outcome && <p className="small">Outcome: {a.outcome.executed ? "carried out" : "not carried out"}
        {a.edited ? " (edited by the approver)" : ""}{a.decision_reason ? ` - ${a.decision_reason}` : ""}</p>}
      <Feedback error={act.error} />
    </div>
  );
}
