"use client";

import { useState } from "react";
import {
  ArrowSquareOut,
  ArrowsClockwise,
  CheckCircle,
  Quotes,
  Star,
  X,
} from "@phosphor-icons/react";
import { rescoreLead } from "@/lib/api";
import {
  formatHeadcountSource,
  formatMatchMethod,
  formatMoneyFull,
  formatPct,
  formatTierLabel,
} from "@/lib/format";
import type { LeadDetailResponse } from "@/lib/types";
import { OutreachActivationTab } from "./OutreachActivationTab";
import { ScoreBreakdownPanel } from "./ScoreBreakdownPanel";

interface Props {
  detail: LeadDetailResponse | null;
  loading: boolean;
  onClose: () => void;
  onRefresh: () => Promise<void>;
}

type DrawerTab = "overview" | "evidence" | "outreach";

export function EvidenceDrawer({ detail, loading, onClose, onRefresh }: Props) {
  const [tab, setTab] = useState<DrawerTab>("overview");
  const [rescoring, setRescoring] = useState(false);

  if (!detail && !loading) return null;

  async function handleRescore() {
    if (!detail) return;
    setRescoring(true);
    try {
      await rescoreLead(detail.lead.canonical_entity_id);
      await onRefresh();
    } finally {
      setRescoring(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-slate-900/35 backdrop-blur-[1px]"
      role="dialog"
      aria-modal="true"
      aria-label="Company Evidence and Activation Drawer"
    >
      <div className="flex h-full w-full max-w-3xl flex-col border-l border-[#E2E8F0] bg-white shadow-2xl">
        {/* Header */}
        <div className="flex items-start justify-between border-b border-[#E2E8F0] px-6 py-4">
          <div className="min-w-0 pr-4">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="truncate text-lg font-semibold text-[#0F172A]">
                {detail ? detail.lead.display_name : "Loading dossier..."}
              </h2>
              {detail?.lead.acquisition_tier && (
                <span className="rounded bg-blue-50 px-2 py-0.5 text-[11px] font-medium text-blue-800 ring-1 ring-blue-200">
                  {formatTierLabel(detail.lead.acquisition_tier)}
                </span>
              )}
            </div>
            {detail && (
              <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-[#64748B]">
                <span>
                  {detail.lead.city}, {detail.lead.state} {detail.lead.zip5}
                </span>
                <span className="font-mono text-[11px]">{detail.lead.canonical_entity_id}</span>
                {detail.lead.website_url && (
                  <a
                    href={detail.lead.website_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-[#1D4ED8] hover:underline"
                  >
                    Website <ArrowSquareOut size={12} />
                  </a>
                )}
                {detail.lead.bbb_url && (
                  <a
                    href={detail.lead.bbb_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-[#1D4ED8] hover:underline"
                  >
                    BBB Profile <ArrowSquareOut size={12} />
                  </a>
                )}
              </div>
            )}
          </div>

          <div className="flex items-center gap-2">
            {detail && (
              <button
                type="button"
                disabled={rescoring}
                onClick={handleRescore}
                className="inline-flex items-center gap-1 rounded-md border border-[#E2E8F0] bg-white px-2.5 py-1.5 text-xs font-medium text-[#0F172A] hover:bg-[#F8FAFC] disabled:opacity-50"
              >
                <ArrowsClockwise size={13} className={rescoring ? "animate-spin" : ""} />
                {rescoring ? "Scoring..." : "Crawl & Re-Score"}
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              aria-label="Close drawer"
              className="rounded-md border border-[#E2E8F0] p-1.5 text-[#475569] hover:bg-[#F8FAFC] hover:text-[#0F172A]"
            >
              <X size={16} />
            </button>
          </div>
        </div>

        {/* Tabs */}
        <div className="flex gap-1 border-b border-[#E2E8F0] bg-[#F8FAFC] px-6 pt-2">
          {(
            [
              { id: "overview", label: "Overview & ER Audit" },
              {
                id: "evidence",
                label: `Verbatim Evidence (${detail ? detail.snippets.length : 0})`,
              },
              { id: "outreach", label: "Outreach & Activation" },
            ] as const
          ).map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`border-b-2 px-3 py-2 text-xs font-medium transition-colors ${
                tab === t.id
                  ? "border-[#1D4ED8] text-[#0F172A]"
                  : "border-transparent text-[#64748B] hover:text-[#0F172A]"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-6">
          {loading && !detail ? (
            <div className="py-12 text-center text-sm text-[#64748B]">
              Loading audit trail & citations...
            </div>
          ) : detail ? (
            <>
              {tab === "overview" && (
                <div className="space-y-5">
                  <ScoreBreakdownPanel lead={detail.lead} />

                  {/* Financial & Unforgiven PPP Underwriting */}
                  <div className="rounded-lg border border-[#E2E8F0] bg-white p-4">
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-[#0F172A]">
                      Financial & PPP Distress Underwriting
                    </h3>
                    <div className="mt-3 grid grid-cols-2 gap-3 text-xs sm:grid-cols-3">
                      <div className="rounded border border-[#E2E8F0] bg-[#F8FAFC] p-2.5">
                        <div className="text-[11px] text-[#64748B]">Est. Annual Payroll</div>
                        <div className="mt-0.5 font-mono font-semibold text-[#0F172A] tabular-nums">
                          {formatMoneyFull(detail.lead.estimated_annual_payroll)}
                        </div>
                      </div>
                      <div className="rounded border border-[#E2E8F0] bg-[#F8FAFC] p-2.5">
                        <div className="text-[11px] text-[#64748B]">Implied Revenue Band</div>
                        <div className="mt-0.5 font-mono font-semibold text-[#0F172A] tabular-nums">
                          {formatMoneyFull(detail.lead.implied_revenue_low)} –{" "}
                          {formatMoneyFull(detail.lead.implied_revenue_high)}
                        </div>
                      </div>
                      <div className="rounded border border-[#E2E8F0] bg-[#F8FAFC] p-2.5">
                        <div className="text-[11px] text-[#64748B]">
                          Headcount ({formatHeadcountSource(detail.lead.headcount_source)})
                        </div>
                        <div className="mt-0.5 font-mono font-semibold text-[#0F172A] tabular-nums">
                          {detail.lead.resolved_headcount ?? "—"}
                          {detail.dol_prior_year_headcount !== null && (
                            <span className="ml-1 text-[11px] font-normal text-[#64748B]">
                              (prior: {detail.dol_prior_year_headcount})
                            </span>
                          )}
                        </div>
                      </div>
                      <div className="rounded border border-[#E2E8F0] bg-[#F8FAFC] p-2.5">
                        <div className="text-[11px] text-[#64748B]">
                          PPP Approved ({detail.lead.ppp_loan_count} draw
                          {detail.lead.ppp_loan_count > 1 ? "s" : ""})
                        </div>
                        <div className="mt-0.5 font-mono font-semibold text-[#0F172A] tabular-nums">
                          {formatMoneyFull(detail.lead.ppp_total_approved)}
                        </div>
                      </div>
                      <div className="rounded border border-[#E2E8F0] bg-[#F8FAFC] p-2.5">
                        <div className="text-[11px] text-[#64748B]">PPP Forgiven</div>
                        <div className="mt-0.5 font-mono font-semibold text-[#0F172A] tabular-nums">
                          {formatMoneyFull(detail.lead.ppp_total_forgiven)}
                        </div>
                      </div>
                      <div
                        className={`rounded border p-2.5 ${
                          detail.lead.ppp_distress_flag
                            ? "border-amber-200 bg-amber-50"
                            : "border-[#E2E8F0] bg-[#F8FAFC]"
                        }`}
                      >
                        <div className="text-[11px] text-[#64748B]">Unforgiven Balance</div>
                        <div className="mt-0.5 font-mono font-semibold text-[#0F172A] tabular-nums">
                          {formatMoneyFull(detail.lead.unforgiven_balance)} (
                          {formatPct(detail.lead.unforgiven_ratio)})
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Multi-Source Entity Resolution Audit Trail */}
                  <div className="rounded-lg border border-[#E2E8F0] bg-white p-4">
                    <div className="flex items-center justify-between">
                      <h3 className="text-xs font-semibold uppercase tracking-wider text-[#0F172A]">
                        Multi-Source Entity Resolution Audit
                      </h3>
                      <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px] text-[#0F172A]">
                        {formatMatchMethod(detail.lead.match_method)} ·{" "}
                        {detail.lead.match_confidence
                          ? `${(detail.lead.match_confidence * 100).toFixed(1)}% conf`
                          : "—"}
                      </span>
                    </div>

                    <div className="mt-3 overflow-x-auto">
                      <table className="w-full border-collapse text-left text-xs">
                        <thead>
                          <tr className="border-b border-[#E2E8F0] text-[11px] text-[#64748B]">
                            <th className="py-1.5 pr-3">Source Registry</th>
                            <th className="py-1.5 pr-3">Legal / Sponsor Name</th>
                            <th className="py-1.5 pr-3">Address</th>
                            <th className="py-1.5">Key / Filing</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-[#E2E8F0]">
                          <tr>
                            <td className="py-2 pr-3 font-medium text-[#0F172A]">SBA PPP FOIA</td>
                            <td className="py-2 pr-3">{detail.lead.ppp_borrower_name || "—"}</td>
                            <td className="py-2 pr-3 text-[#475569]">{detail.ppp_address || "—"}</td>
                            <td className="py-2 font-mono text-[11px] text-[#64748B]">
                              NAICS {detail.lead.naics_code}
                            </td>
                          </tr>
                          <tr>
                            <td className="py-2 pr-3 font-medium text-[#0F172A]">TX Comptroller</td>
                            <td className="py-2 pr-3">{detail.lead.tx_taxpayer_name || "—"}</td>
                            <td className="py-2 pr-3 text-[#475569]">{detail.tx_address || "—"}</td>
                            <td className="py-2 font-mono text-[11px] text-[#64748B]">
                              Charter {detail.lead.tx_charter_date || "—"} (TP#{" "}
                              {detail.tx_taxpayer_number || "—"})
                            </td>
                          </tr>
                          <tr>
                            <td className="py-2 pr-3 font-medium text-[#0F172A]">
                              DOL Form 5500 / SF
                            </td>
                            <td className="py-2 pr-3">{detail.dol_sponsor_name || "No DOL filing matched"}</td>
                            <td className="py-2 pr-3 text-[#475569]">{detail.dol_plan_name || "—"}</td>
                            <td className="py-2 font-mono text-[11px] text-[#64748B]">
                              {detail.dol_ein
                                ? `EIN ${detail.dol_ein} · ${detail.dol_latest_year}`
                                : "Fallback: PPP jobs"}
                            </td>
                          </tr>
                        </tbody>
                      </table>
                    </div>
                  </div>

                  {/* Drex Calibrated Probability Vector & Audit */}
                  <div className="rounded-lg border border-[#E2E8F0] bg-white p-4">
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-[#0F172A]">
                      Nace.AI Drex Calibrated Decision Vector
                    </h3>
                    <div className="mt-3 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                      {[
                        { label: "Mentions Retiring", val: detail.lead.p_mentions_retiring },
                        { label: "Owner Still Works", val: detail.lead.p_owner_still_works },
                        { label: "Named Successor", val: detail.lead.p_named_successor },
                        { label: "Operational Strain", val: detail.lead.p_operational_strain },
                      ].map((item) => (
                        <div
                          key={item.label}
                          className="rounded border border-[#E2E8F0] bg-[#F8FAFC] p-2.5 text-center"
                        >
                          <div className="text-[11px] text-[#64748B]">{item.label}</div>
                          <div className="mt-1 font-mono text-base font-semibold text-[#0F172A] tabular-nums">
                            {item.val !== null && item.val !== undefined
                              ? `${(item.val * 100).toFixed(1)}%`
                              : "—"}
                          </div>
                        </div>
                      ))}
                    </div>

                    {Object.keys(detail.acquisition_tier_probs).length > 0 && (
                      <div className="mt-3 flex flex-wrap gap-2 text-[11px]">
                        {Object.entries(detail.acquisition_tier_probs).map(([k, v]) => (
                          <span
                            key={k}
                            className="rounded border border-[#E2E8F0] bg-[#F8FAFC] px-2 py-0.5 font-mono text-[#334155]"
                          >
                            {k}: {(v * 100).toFixed(1)}%
                          </span>
                        ))}
                      </div>
                    )}

                    {detail.drex_audit_entries.length > 0 && (
                      <div className="mt-3 border-t border-[#E2E8F0] pt-3">
                        <div className="text-[10px] font-semibold uppercase tracking-wider text-[#64748B]">
                          Recent Drex Request Audit IDs
                        </div>
                        <div className="mt-1.5 space-y-1">
                          {detail.drex_audit_entries.slice(0, 4).map((a) => (
                            <div
                              key={a.audit_id}
                              className="flex flex-wrap items-center justify-between font-mono text-[10px] text-[#475569]"
                            >
                              <span>
                                {a.request_id || a.audit_id} · {a.call_purpose} ({a.model})
                              </span>
                              <span>
                                {a.input_tokens} tok · {a.evaluation_time_ms.toFixed(0)}ms
                              </span>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              )}

              {tab === "evidence" && (
                <div className="space-y-3">
                  {detail.snippets.length === 0 ? (
                    <div className="rounded-lg border border-dashed border-[#CBD5E1] bg-[#F8FAFC] p-8 text-center">
                      <p className="text-sm font-medium text-[#0F172A]">
                        No public web or review snippets crawled for this entity yet.
                      </p>
                      <p className="mt-1 text-xs text-[#64748B]">
                        Click &ldquo;Crawl & Re-Score&rdquo; above to run Crawl4AI + BBB/Brave
                        discovery and score evidence with Nace.AI Drex.
                      </p>
                    </div>
                  ) : (
                    detail.snippets.map((snip) => (
                      <article
                        key={snip.snippet_id}
                        className={`rounded-lg border p-4 ${
                          snip.is_top_citation
                            ? "border-blue-200 bg-blue-50/30"
                            : "border-[#E2E8F0] bg-white"
                        }`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-2 text-xs">
                            {snip.is_top_citation && (
                              <span className="inline-flex items-center gap-1 rounded bg-blue-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                                <CheckCircle size={11} weight="fill" />
                                Top Drex Citation
                              </span>
                            )}
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] uppercase text-[#334155]">
                              {snip.source_type}
                            </span>
                            {snip.author && (
                              <span className="font-medium text-[#0F172A]">{snip.author}</span>
                            )}
                            {snip.published_at && (
                              <span className="font-mono text-[11px] text-[#64748B]">
                                {snip.published_at}
                              </span>
                            )}
                            {snip.star_rating !== null && (
                              <span className="inline-flex items-center gap-0.5 font-mono text-[11px] text-amber-700">
                                <Star size={11} weight="fill" />
                                {snip.star_rating.toFixed(1)}
                              </span>
                            )}
                          </div>

                          <a
                            href={snip.source_url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 text-[11px] font-medium text-[#1D4ED8] hover:underline"
                          >
                            Verify Source <ArrowSquareOut size={12} />
                          </a>
                        </div>

                        <blockquote className="mt-2.5 flex gap-2 text-xs leading-relaxed text-[#0F172A]">
                          <Quotes size={16} className="mt-0.5 shrink-0 text-[#94A3B8]" />
                          <span>{snip.text}</span>
                        </blockquote>

                        {snip.drex_scored_at && (
                          <div className="mt-3 flex flex-wrap gap-3 border-t border-[#E2E8F0] pt-2 font-mono text-[10px] text-[#475569] tabular-nums">
                            <span>
                              P(retiring): {formatPct(snip.p_mentions_retiring)}
                            </span>
                            <span>
                              P(owner_op): {formatPct(snip.p_owner_still_works)}
                            </span>
                            <span>
                              P(successor): {formatPct(snip.p_named_successor)}
                            </span>
                            <span>
                              P(strain): {formatPct(snip.p_operational_strain)}
                            </span>
                          </div>
                        )}
                      </article>
                    ))
                  )}
                </div>
              )}

              {tab === "outreach" && (
                <OutreachActivationTab
                  key={`${detail.lead.canonical_entity_id}:${detail.lead.workflow_status}:${detail.outreach_draft?.updated_at ?? ""}`}
                  detail={detail}
                  onUpdated={onRefresh}
                />
              )}
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
}
