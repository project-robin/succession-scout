"use client";

import { ArrowDown, ArrowUp, ArrowUpRight, CheckCircle, WarningCircle } from "@phosphor-icons/react";
import {
  formatHeadcountSource,
  formatMatchMethod,
  formatMoneyCompact,
  formatPct,
  formatTierLabel,
} from "@/lib/format";
import type { LeadSummary } from "@/lib/types";

interface Props {
  leads: LeadSummary[];
  loading: boolean;
  selectedId: string | null;
  onSelect: (lead: LeadSummary) => void;
}

const TIER_STYLES: Record<string, string> = {
  prime_succession: "bg-blue-50 text-blue-800 ring-blue-200",
  distressed_turnaround: "bg-amber-50 text-amber-800 ring-amber-200",
  already_transitioned: "bg-slate-100 text-slate-700 ring-slate-200",
  insufficient_signal: "bg-slate-50 text-slate-600 ring-slate-200",
};

const STATUS_STYLES: Record<string, string> = {
  new: "bg-slate-100 text-slate-700",
  reviewed: "bg-sky-50 text-sky-700 ring-1 ring-sky-200",
  approved: "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200",
  pushed_to_crm: "bg-indigo-50 text-indigo-700 ring-1 ring-indigo-200",
  disqualified: "bg-rose-50 text-rose-700 ring-1 ring-rose-200",
};

function ProbBar({ label, value, invert }: { label: string; value: number | null; invert?: boolean }) {
  if (value === null || value === undefined) {
    return (
      <div className="flex items-center justify-between gap-2 text-[10px] text-[#94A3B8]">
        <span>{label}</span>
        <span>—</span>
      </div>
    );
  }
  const displayVal = invert ? 1 - value : value;
  const pct = Math.max(0, Math.min(100, Math.round(displayVal * 100)));
  const barColor =
    pct >= 70 ? "bg-emerald-600" : pct >= 40 ? "bg-blue-600" : "bg-slate-400";

  return (
    <div className="flex items-center gap-1.5 text-[10px]">
      <span className="w-12 shrink-0 text-[#64748B]">{label}</span>
      <div className="h-1.5 w-12 overflow-hidden rounded-full bg-[#E2E8F0]">
        <div className={`h-full rounded-full ${barColor}`} style={{ width: `${pct}%` }} />
      </div>
      <span className="w-7 text-right font-mono text-[#0F172A] tabular-nums">{pct}%</span>
    </div>
  );
}

export function DealRadarTable({ leads, loading, selectedId, onSelect }: Props) {
  if (loading && leads.length === 0) {
    return (
      <div className="rounded-lg border border-[#E2E8F0] bg-white p-8 text-center text-sm text-[#64748B]">
        Loading SuccessionScout Deal Radar...
      </div>
    );
  }

  if (!loading && leads.length === 0) {
    return (
      <div className="rounded-lg border border-[#E2E8F0] bg-white p-10 text-center">
        <p className="text-sm font-medium text-[#0F172A]">No targets match the active filters.</p>
        <p className="mt-1 text-xs text-[#64748B]">
          Try switching to &ldquo;Full 30+ Yr Funnel&rdquo; or clearing the search/tier filter.
        </p>
      </div>
    );
  }

  return (
    <div className="overflow-hidden rounded-lg border border-[#E2E8F0] bg-white shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-[#E2E8F0] bg-[#F8FAFC] text-[11px] font-semibold uppercase tracking-wider text-[#475569]">
              <th className="px-4 py-2.5">Company & Market</th>
              <th className="px-3 py-2.5">Tenure</th>
              <th className="px-3 py-2.5">Est. Payroll & Rev</th>
              <th className="px-3 py-2.5">Headcount</th>
              <th className="px-3 py-2.5">PPP Distress</th>
              <th className="px-3 py-2.5">Drex Signals</th>
              <th className="px-3 py-2.5 text-right">Readiness</th>
              <th className="px-4 py-2.5 text-right">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#E2E8F0]">
            {leads.map((lead) => {
              const isSelected = lead.canonical_entity_id === selectedId;
              const tierStyle =
                TIER_STYLES[lead.acquisition_tier || ""] ||
                "bg-slate-50 text-slate-500 ring-slate-200";
              const statusStyle =
                STATUS_STYLES[lead.workflow_status] || "bg-slate-100 text-slate-700";
              const charterYr = lead.tx_charter_date ? lead.tx_charter_date.slice(0, 4) : "—";

              return (
                <tr
                  key={lead.canonical_entity_id}
                  onClick={() => onSelect(lead)}
                  className={`cursor-pointer transition-colors hover:bg-[#F8FAFC] ${
                    isSelected ? "bg-blue-50/50" : "bg-white"
                  }`}
                >
                  <td className="px-4 py-3 align-top">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-1.5 font-semibold text-[#0F172A]">
                          <span>{lead.display_name}</span>
                          <ArrowUpRight size={13} className="text-[#94A3B8]" />
                        </div>
                        <div className="mt-0.5 text-[11px] text-[#64748B]">
                          {lead.city || "TX"}, {lead.state} {lead.zip5 || ""}
                          <span className="mx-1.5 text-[#CBD5E1]">·</span>
                          <span>{formatMatchMethod(lead.match_method)}</span>
                          {lead.snippet_count > 0 && (
                            <>
                              <span className="mx-1.5 text-[#CBD5E1]">·</span>
                              <span className="font-mono">{lead.snippet_count} snippets</span>
                            </>
                          )}
                        </div>
                        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                          <span
                            className={`inline-flex items-center rounded px-1.5 py-0.5 text-[10px] font-medium ring-1 ${tierStyle}`}
                          >
                            {formatTierLabel(lead.acquisition_tier)}
                          </span>
                        </div>
                      </div>
                    </div>
                  </td>

                  <td className="px-3 py-3 align-top tabular-nums">
                    <div className="font-mono font-semibold text-[#0F172A]">
                      {lead.company_age_years ? `${lead.company_age_years.toFixed(1)}y` : "—"}
                    </div>
                    <div className="mt-0.5 text-[11px] text-[#64748B]">Est. {charterYr}</div>
                  </td>

                  <td className="px-3 py-3 align-top tabular-nums">
                    <div className="font-mono font-semibold text-[#0F172A]">
                      {formatMoneyCompact(lead.estimated_annual_payroll)}
                    </div>
                    <div className="mt-0.5 text-[11px] text-[#64748B]">
                      {formatMoneyCompact(lead.implied_revenue_low)}–
                      {formatMoneyCompact(lead.implied_revenue_high)} rev
                    </div>
                  </td>

                  <td className="px-3 py-3 align-top tabular-nums">
                    <div className="flex items-center gap-1 font-mono font-semibold text-[#0F172A]">
                      <span>{lead.resolved_headcount ?? "—"}</span>
                      {lead.headcount_delta !== null && lead.headcount_delta !== 0 && (
                        <span
                          className={`inline-flex items-center text-[10px] ${
                            lead.headcount_delta > 0 ? "text-emerald-700" : "text-rose-700"
                          }`}
                        >
                          {lead.headcount_delta > 0 ? (
                            <ArrowUp size={10} weight="bold" />
                          ) : (
                            <ArrowDown size={10} weight="bold" />
                          )}
                          {Math.abs(lead.headcount_delta)}
                        </span>
                      )}
                    </div>
                    <span
                      className={`mt-1 inline-block rounded px-1.5 py-0.5 text-[10px] font-medium ${
                        lead.headcount_source?.startsWith("dol_")
                          ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200"
                          : "bg-slate-100 text-slate-600"
                      }`}
                    >
                      {formatHeadcountSource(lead.headcount_source)}
                    </span>
                  </td>

                  <td className="px-3 py-3 align-top tabular-nums">
                    {lead.ppp_distress_flag ? (
                      <div>
                        <span className="inline-flex items-center gap-1 rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800 ring-1 ring-amber-200">
                          <WarningCircle size={12} weight="fill" />
                          Unforgiven {formatPct(lead.unforgiven_ratio)}
                        </span>
                        <div className="mt-0.5 font-mono text-[11px] text-amber-800">
                          {formatMoneyCompact(lead.unforgiven_balance)}
                        </div>
                      </div>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-[11px] text-emerald-700">
                        <CheckCircle size={12} weight="fill" />
                        Forgiven
                      </span>
                    )}
                  </td>

                  <td className="px-3 py-3 align-top">
                    {lead.drex_scored_at ? (
                      <div className="space-y-1">
                        <ProbBar label="Retiring" value={lead.p_mentions_retiring} />
                        <ProbBar label="Owner-Op" value={lead.p_owner_still_works} />
                        <ProbBar label="No Succ." value={lead.p_named_successor} invert />
                      </div>
                    ) : (
                      <span className="text-[11px] text-[#94A3B8]">Not crawled yet</span>
                    )}
                  </td>

                  <td className="px-3 py-3 text-right align-top tabular-nums">
                    <span
                      className={`inline-flex min-w-[44px] justify-center rounded-md px-2 py-1 font-mono text-xs font-semibold ${
                        lead.readiness_score >= 65
                          ? "bg-blue-600 text-white"
                          : lead.readiness_score >= 45
                            ? "bg-slate-900 text-white"
                            : "bg-slate-100 text-slate-700"
                      }`}
                    >
                      {lead.readiness_score.toFixed(1)}
                    </span>
                  </td>

                  <td className="px-4 py-3 text-right align-top">
                    <span
                      className={`inline-block rounded px-2 py-0.5 text-[11px] font-medium capitalize ${statusStyle}`}
                    >
                      {lead.workflow_status.replace(/_/g, " ")}
                    </span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
