"use client";

import {
  Buildings,
  Cpu,
  Funnel,
  UsersThree,
  WarningDiamond,
} from "@phosphor-icons/react";
import { formatMoneyCompact } from "@/lib/format";
import type { MetricsResponse } from "@/lib/types";

interface Props {
  metrics: MetricsResponse | null;
  loading: boolean;
}

export function KpiFunnelBar({ metrics, loading }: Props) {
  if (!metrics && loading) {
    return (
      <section className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-5">
        {Array.from({ length: 5 }).map((_, i) => (
          <div
            key={i}
            className="h-28 animate-pulse rounded-lg border border-[#E2E8F0] bg-white p-4"
          />
        ))}
      </section>
    );
  }

  const m = metrics;
  const baselineLift = m
    ? (m.dol_headcount_coverage_pct - m.baseline_headcount_coverage_pct).toFixed(1)
    : "0.0";
  const approvedOrPushed = m
    ? (m.workflow_counts.approved || 0) + (m.workflow_counts.pushed_to_crm || 0)
    : 0;

  return (
    <section
      aria-label="Pipeline Funnel KPIs"
      className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-5"
    >
      {/* Card 1: Universe -> 30+ Yr Resolved */}
      <div className="rounded-lg border border-[#E2E8F0] bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div className="flex items-center justify-between text-xs font-medium uppercase tracking-wider text-[#64748B]">
          <span>TX 238220 Funnel</span>
          <Funnel size={16} weight="duotone" className="text-[#1D4ED8]" />
        </div>
        <div className="mt-2 flex items-baseline gap-2">
          <span className="font-mono text-2xl font-semibold tracking-tight text-[#0F172A] tabular-nums">
            {m ? m.resolved_30yr_count.toLocaleString() : "—"}
          </span>
          <span className="text-xs text-[#64748B] tabular-nums">
            30+ yr resolved
          </span>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-[#475569] tabular-nums">
          <span>{m ? m.ppp_dedup_count.toLocaleString() : "—"} PPP borrowers</span>
          <span className="text-[#CBD5E1]">|</span>
          <span>
            {m
              ? `${m.er_breakdown.exact_name_state} exact · ${m.er_breakdown.fuzzy_zip_address} fuzzy · ${m.er_breakdown.drex_arbiter} Drex`
              : "—"}
          </span>
        </div>
      </div>

      {/* Card 2: DOL 5500 + 5500-SF Headcount Coverage */}
      <div className="rounded-lg border border-[#E2E8F0] bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div className="flex items-center justify-between text-xs font-medium uppercase tracking-wider text-[#64748B]">
          <span>DOL Headcount</span>
          <UsersThree size={16} weight="duotone" className="text-[#059669]" />
        </div>
        <div className="mt-2 flex items-baseline gap-2">
          <span className="font-mono text-2xl font-semibold tracking-tight text-[#0F172A] tabular-nums">
            {m ? `${m.dol_headcount_coverage_pct.toFixed(1)}%` : "—"}
          </span>
          {m && (
            <span className="inline-flex items-center rounded bg-emerald-50 px-1.5 py-0.5 font-mono text-[11px] font-medium text-emerald-700 ring-1 ring-emerald-200 tabular-nums">
              {Number(baselineLift) >= 0 ? "+" : ""}
              {baselineLift}pp vs 31.4%
            </span>
          )}
        </div>
        <div className="mt-2 text-[11px] text-[#475569] tabular-nums">
          {m
            ? `${m.dol_combined_matched} matched (5500 + 5500-SF) vs ${m.dol_sf_only_matched} SF-only`
            : "Form 5500 + 5500-SF active plans"}
        </div>
      </div>

      {/* Card 3: Unforgiven PPP Distress */}
      <div className="rounded-lg border border-[#E2E8F0] bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div className="flex items-center justify-between text-xs font-medium uppercase tracking-wider text-[#64748B]">
          <span>PPP Distress Flags</span>
          <WarningDiamond size={16} weight="duotone" className="text-amber-600" />
        </div>
        <div className="mt-2 flex items-baseline gap-2">
          <span className="font-mono text-2xl font-semibold tracking-tight text-[#0F172A] tabular-nums">
            {m ? m.ppp_distress_count.toLocaleString() : "—"}
          </span>
          <span className="text-xs text-[#64748B]">
            {"≥10% unforgiven"}
          </span>
        </div>
        <div className="mt-2 text-[11px] text-[#475569] tabular-nums">
          {m
            ? `${formatMoneyCompact(m.ppp_total_unforgiven_balance)} total unforgiven balance`
            : "Unforgiven PPP exposure"}
        </div>
      </div>

      {/* Card 4: Crawled & Drex Scored */}
      <div className="rounded-lg border border-[#E2E8F0] bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div className="flex items-center justify-between text-xs font-medium uppercase tracking-wider text-[#64748B]">
          <span>Scored Dossiers</span>
          <Buildings size={16} weight="duotone" className="text-[#1D4ED8]" />
        </div>
        <div className="mt-2 flex items-baseline gap-2">
          <span className="font-mono text-2xl font-semibold tracking-tight text-[#0F172A] tabular-nums">
            {m ? m.drex_scored_count.toLocaleString() : "—"}
          </span>
          <span className="text-xs text-[#64748B] tabular-nums">
            / {m ? m.crawled_count.toLocaleString() : "—"} crawled
          </span>
        </div>
        <div className="mt-2 text-[11px] text-[#475569] tabular-nums">
          {m
            ? `${approvedOrPushed} approved or pushed to CRM`
            : "Human-in-the-loop queue"}
        </div>
      </div>

      {/* Card 5: Nace.AI Drex Telemetry */}
      <div className="rounded-lg border border-[#E2E8F0] bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div className="flex items-center justify-between text-xs font-medium uppercase tracking-wider text-[#64748B]">
          <span>Drex System One</span>
          <Cpu size={16} weight="duotone" className="text-[#0F172A]" />
        </div>
        <div className="mt-2 flex items-baseline gap-2">
          <span className="font-mono text-2xl font-semibold tracking-tight text-[#0F172A] tabular-nums">
            {m ? `${m.drex_avg_latency_ms.toFixed(0)}ms` : "—"}
          </span>
          <span className="text-xs text-[#64748B]">avg eval</span>
        </div>
        <div className="mt-2 text-[11px] text-[#475569] tabular-nums">
          {m
            ? `${m.drex_total_input_tokens.toLocaleString()} input tokens (${m.drex_total_calls} calls)`
            : "Calibrated forward-pass calls"}
        </div>
      </div>
    </section>
  );
}
