"use client";

import { useState } from "react";
import {
  Check,
  Copy,
  PaperPlaneTilt,
  Sparkle,
  XCircle,
} from "@phosphor-icons/react";
import { draftOutreach, patchLeadStatus, pushLeadToCrm } from "@/lib/api";
import type { LeadDetailResponse, WorkflowStatus } from "@/lib/types";

interface Props {
  detail: LeadDetailResponse;
  onUpdated: () => Promise<void>;
}

const STATUSES: { value: WorkflowStatus; label: string }[] = [
  { value: "new", label: "New" },
  { value: "reviewed", label: "Reviewed" },
  { value: "approved", label: "Approved" },
  { value: "pushed_to_crm", label: "Pushed to CRM" },
  { value: "disqualified", label: "Disqualified" },
];

export function OutreachActivationTab({ detail, onUpdated }: Props) {
  const { lead, outreach_draft, crm_pushes } = detail;
  const [status, setStatus] = useState<WorkflowStatus>(lead.workflow_status);
  const [notes, setNotes] = useState<string>(lead.analyst_notes || "");
  const [emailSubject, setEmailSubject] = useState<string>(
    outreach_draft?.email_subject || "",
  );
  const [emailBody, setEmailBody] = useState<string>(
    outreach_draft?.email_body || "",
  );
  const [lobJson, setLobJson] = useState<string>(
    outreach_draft?.lob_letter_json || "",
  );
  const [factsJson, setFactsJson] = useState<string>(
    outreach_draft?.facts_used_json || "",
  );
  const [busy, setBusy] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  async function handleStatusSave(nextStatus: WorkflowStatus) {
    setBusy("status");
    setFeedback(null);
    try {
      await patchLeadStatus(lead.canonical_entity_id, nextStatus, notes);
      setStatus(nextStatus);
      await onUpdated();
      setFeedback(`Status updated to ${nextStatus.replace(/_/g, " ")}.`);
    } catch (err) {
      setFeedback(err instanceof Error ? err.message : "Status update failed");
    } finally {
      setBusy(null);
    }
  }

  async function handleGenerateDraft() {
    setBusy("draft");
    setFeedback(null);
    try {
      const draft = await draftOutreach(lead.canonical_entity_id);
      setEmailSubject(draft.email_subject);
      setEmailBody(draft.email_body);
      setLobJson(draft.lob_letter_json);
      setFactsJson(draft.facts_used_json);
      await onUpdated();
      setFeedback("Citation-grounded Email + Lob physical mail payload generated.");
    } catch (err) {
      setFeedback(err instanceof Error ? err.message : "Draft generation failed");
    } finally {
      setBusy(null);
    }
  }

  async function handlePushToCrm() {
    setBusy("push");
    setFeedback(null);
    try {
      const res = await pushLeadToCrm(lead.canonical_entity_id);
      await onUpdated();
      setFeedback(
        res.deduplicated
          ? `Idempotent CRM push already logged (${res.push_id}).`
          : `Pushed to ${res.destination} (HTTP ${res.http_status ?? 200}, ${res.push_id}).`,
      );
    } catch (err) {
      setFeedback(err instanceof Error ? err.message : "CRM push failed");
    } finally {
      setBusy(null);
    }
  }

  function handleCopyLob() {
    if (!lobJson) return;
    navigator.clipboard.writeText(lobJson);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  }

  let parsedFacts: Record<string, unknown> = {};
  if (factsJson) {
    try {
      parsedFacts = JSON.parse(factsJson) as Record<string, unknown>;
    } catch {
      parsedFacts = {};
    }
  }

  return (
    <div className="space-y-5">
      {/* Workflow State & Analyst Notes */}
      <div className="rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#0F172A]">
            Human-in-the-Loop GTM Workflow
          </h3>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => handleStatusSave("approved")}
              className="inline-flex items-center gap-1 rounded-md bg-emerald-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
            >
              <Check size={13} weight="bold" />
              Approve
            </button>
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => handleStatusSave("disqualified")}
              className="inline-flex items-center gap-1 rounded-md border border-rose-200 bg-rose-50 px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-100 disabled:opacity-50"
            >
              <XCircle size={13} weight="bold" />
              Disqualify
            </button>
            <button
              type="button"
              disabled={busy !== null}
              onClick={handlePushToCrm}
              className="inline-flex items-center gap-1 rounded-md bg-[#1D4ED8] px-3 py-1 text-xs font-medium text-white hover:bg-blue-800 disabled:opacity-50"
            >
              <PaperPlaneTilt size={13} weight="bold" />
              {busy === "push" ? "Pushing..." : "Push to CRM"}
            </button>
          </div>
        </div>

        <div className="mt-3 flex flex-wrap gap-1.5">
          {STATUSES.map((s) => (
            <button
              key={s.value}
              type="button"
              disabled={busy !== null}
              onClick={() => handleStatusSave(s.value)}
              className={`rounded-md border px-2.5 py-1 text-xs font-medium transition-colors ${
                status === s.value
                  ? "border-[#0F172A] bg-[#0F172A] text-white"
                  : "border-[#E2E8F0] bg-white text-[#475569] hover:bg-slate-50"
              }`}
            >
              {s.label}
            </button>
          ))}
        </div>

        <div className="mt-3">
          <label className="block text-[11px] font-medium text-[#475569]">
            Analyst Deal Notes
          </label>
          <div className="mt-1 flex gap-2">
            <input
              type="text"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Add underwriting or outreach notes..."
              className="h-8 flex-1 rounded-md border border-[#E2E8F0] bg-white px-2.5 text-xs text-[#0F172A] focus:border-[#1D4ED8] focus:outline-none"
            />
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => handleStatusSave(status)}
              className="h-8 rounded-md border border-[#E2E8F0] bg-white px-3 text-xs font-medium text-[#0F172A] hover:bg-slate-50 disabled:opacity-50"
            >
              Save Note
            </button>
          </div>
        </div>

        {feedback && (
          <p className="mt-2.5 rounded border border-blue-200 bg-blue-50 px-2.5 py-1.5 text-xs text-blue-800">
            {feedback}
          </p>
        )}
      </div>

      {/* Outreach Draft Generator */}
      <div className="rounded-lg border border-[#E2E8F0] bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[#0F172A]">
              Citation-Grounded Outreach Draft
            </h3>
            <p className="mt-0.5 text-[11px] text-[#64748B]">
              Built strictly from verified DuckDB tenure, DOL/PPP scale, and crawled URLs
            </p>
          </div>
          <button
            type="button"
            disabled={busy !== null}
            onClick={handleGenerateDraft}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] bg-[#0F172A] px-3 py-1.5 text-xs font-medium text-white hover:bg-[#1E293B] disabled:opacity-50"
          >
            <Sparkle size={14} weight="bold" />
            {busy === "draft"
              ? "Generating..."
              : emailSubject
                ? "Regenerate Draft"
                : "Generate Draft"}
          </button>
        </div>

        {emailSubject ? (
          <div className="mt-4 space-y-3">
            <div>
              <label className="block text-[11px] font-medium text-[#475569]">
                Email Subject
              </label>
              <input
                type="text"
                value={emailSubject}
                onChange={(e) => setEmailSubject(e.target.value)}
                className="mt-1 h-8 w-full rounded-md border border-[#E2E8F0] bg-[#F8FAFC] px-2.5 text-xs font-medium text-[#0F172A] focus:border-[#1D4ED8] focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-[11px] font-medium text-[#475569]">
                Email Body (Editable)
              </label>
              <textarea
                rows={8}
                value={emailBody}
                onChange={(e) => setEmailBody(e.target.value)}
                className="mt-1 w-full rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-2.5 text-xs leading-relaxed text-[#0F172A] focus:border-[#1D4ED8] focus:outline-none"
              />
            </div>

            {Object.keys(parsedFacts).length > 0 && (
              <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-2.5">
                <div className="text-[10px] font-semibold uppercase tracking-wider text-[#64748B]">
                  Verified Grounding Facts
                </div>
                <div className="mt-1.5 flex flex-wrap gap-1.5 font-mono text-[10px] text-[#334155]">
                  <span>City: {String(parsedFacts.city || "—")}</span>
                  <span>·</span>
                  <span>Founded: {String(parsedFacts.founding_year || "—")}</span>
                  <span>·</span>
                  <span>
                    Headcount: {String(parsedFacts.resolved_headcount || "—")} (
                    {String(parsedFacts.headcount_source || "—")})
                  </span>
                  <span>·</span>
                  <span>Rev Band: {String(parsedFacts.implied_revenue_band || "—")}</span>
                </div>
              </div>
            )}

            <div>
              <div className="flex items-center justify-between">
                <label className="block text-[11px] font-medium text-[#475569]">
                  Lob.com Physical Mail v1 JSON Payload
                </label>
                <button
                  type="button"
                  onClick={handleCopyLob}
                  className="inline-flex items-center gap-1 text-[11px] font-medium text-[#1D4ED8] hover:underline"
                >
                  <Copy size={12} />
                  {copied ? "Copied!" : "Copy JSON"}
                </button>
              </div>
              <pre className="mt-1 max-h-48 overflow-auto rounded-md border border-[#E2E8F0] bg-[#0F172A] p-3 font-mono text-[11px] text-slate-100">
                {lobJson}
              </pre>
            </div>
          </div>
        ) : (
          <div className="mt-4 rounded-md border border-dashed border-[#CBD5E1] bg-[#F8FAFC] p-6 text-center text-xs text-[#64748B]">
            Click &ldquo;Generate Draft&rdquo; to build a citation-grounded email and Lob physical
            mailer from this target&apos;s verified DuckDB facts.
          </div>
        )}
      </div>

      {/* CRM Push Log */}
      <div className="rounded-lg border border-[#E2E8F0] bg-white p-4">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-[#0F172A]">
          CRM Dispatch & Idempotency Log ({crm_pushes.length})
        </h3>
        {crm_pushes.length === 0 ? (
          <p className="mt-2 text-xs text-[#64748B]">
            No CRM/webhook dispatches yet. Clicking &ldquo;Push to CRM&rdquo; logs a deduplicated
            export by canonical_entity_id.
          </p>
        ) : (
          <div className="mt-2 space-y-2">
            {crm_pushes.map((p) => (
              <div
                key={p.push_id}
                className="flex flex-wrap items-center justify-between gap-2 rounded border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-2 text-xs"
              >
                <div>
                  <span className="font-mono font-semibold text-[#0F172A]">{p.push_id}</span>
                  <span className="mx-1.5 text-[#CBD5E1]">·</span>
                  <span className="uppercase text-[#475569]">{p.destination}</span>
                  <span className="mx-1.5 text-[#CBD5E1]">·</span>
                  <span className="font-mono text-[#64748B]">key: {p.idempotency_key}</span>
                </div>
                <span className="font-mono text-[11px] text-emerald-700">
                  HTTP {p.http_status ?? 200}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
