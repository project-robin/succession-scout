"use client";

import type { LeadSummary } from "@/lib/types";

interface Props {
  lead: LeadSummary;
}

export function ScoreBreakdownPanel({ lead }: Props) {
  const pillars = [
    {
      label: "Succession Signal",
      score: lead.score_succession,
      max: 45,
      color: "bg-[#1D4ED8]",
      formula: "45 × (0.45·P(retiring) + 0.35·P(owner_op) + 0.20·(1 - P(successor)))",
    },
    {
      label: "Tenure & Age Proxy",
      score: lead.score_tenure,
      max: 20,
      color: "bg-slate-700",
      formula: "10 + 10 × ((age_years - 30) / 40), capped at 20 pts (70+ yrs)",
    },
    {
      label: "Scale & DOL Verification",
      score: lead.score_scale,
      max: 20,
      color: "bg-emerald-600",
      formula: "Up to 15 pts payroll sweet spot ($750K–$8M) + 5 pts DOL 5500/SF match",
    },
    {
      label: "Distress & Operational Catalyst",
      score: lead.score_distress,
      max: 15,
      color: "bg-amber-600",
      formula: "8 pts unforgiven PPP flag (>=10%) + 7 × P(operational_strain)",
    },
  ];

  return (
    <div className="rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#0F172A]">
            Composite Readiness Score Breakdown
          </h3>
          <p className="mt-0.5 text-[11px] text-[#64748B]">
            Deterministic DuckDB SQL formula combining Drex probabilities & registry underwriting
          </p>
        </div>
        <div className="text-right">
          <span className="font-mono text-2xl font-semibold text-[#0F172A] tabular-nums">
            {lead.readiness_score.toFixed(1)}
          </span>
          <span className="ml-0.5 font-mono text-xs text-[#64748B]">/100</span>
        </div>
      </div>

      <div className="mt-4 space-y-3">
        {pillars.map((p) => {
          const pct = Math.max(0, Math.min(100, (p.score / p.max) * 100));
          return (
            <div key={p.label}>
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-[#0F172A]">{p.label}</span>
                <span className="font-mono text-[#0F172A] tabular-nums">
                  {p.score.toFixed(2)} / {p.max}
                </span>
              </div>
              <div className="mt-1 h-2 w-full overflow-hidden rounded-full bg-[#E2E8F0]">
                <div
                  className={`h-full rounded-full ${p.color} transition-all`}
                  style={{ width: `${pct}%` }}
                />
              </div>
              <p className="mt-0.5 font-mono text-[10px] text-[#64748B]">{p.formula}</p>
            </div>
          );
        })}
      </div>
    </div>
  );
}
