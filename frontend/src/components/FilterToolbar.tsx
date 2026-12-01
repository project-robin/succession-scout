"use client";

import { DownloadSimple, MagnifyingGlass, Warning } from "@phosphor-icons/react";
import { buildLeadsQuery } from "@/lib/api";
import type { LeadFilters } from "@/lib/types";

interface Props {
  filters: LeadFilters;
  totalCount: number;
  onChange: (next: LeadFilters) => void;
}

export function FilterToolbar({ filters, totalCount, onChange }: Props) {
  const exportHref = `/api/leads/export.csv?${buildLeadsQuery(filters, 500, 0)}`;

  return (
    <div className="rounded-lg border border-[#E2E8F0] bg-white p-3 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {/* Cohort View Toggle + Search */}
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-0.5 text-xs font-medium">
            <button
              type="button"
              onClick={() => onChange({ ...filters, scored_only: true })}
              className={`rounded px-2.5 py-1 transition-colors ${
                filters.scored_only
                  ? "bg-white text-[#0F172A] shadow-xs"
                  : "text-[#64748B] hover:text-[#0F172A]"
              }`}
            >
              Drex Scored
            </button>
            <button
              type="button"
              onClick={() => onChange({ ...filters, scored_only: false })}
              className={`rounded px-2.5 py-1 transition-colors ${
                !filters.scored_only
                  ? "bg-white text-[#0F172A] shadow-xs"
                  : "text-[#64748B] hover:text-[#0F172A]"
              }`}
            >
              Full 30+ Yr Funnel
            </button>
          </div>

          <div className="relative">
            <MagnifyingGlass
              size={15}
              className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-[#64748B]"
            />
            <input
              type="text"
              value={filters.search}
              onChange={(e) => onChange({ ...filters, search: e.target.value })}
              placeholder="Search company or TX city..."
              aria-label="Search company or city"
              className="h-8 w-56 rounded-md border border-[#E2E8F0] bg-white pr-3 pl-8 text-xs text-[#0F172A] placeholder:text-[#94A3B8] focus:border-[#1D4ED8] focus:outline-none"
            />
          </div>

          <button
            type="button"
            onClick={() =>
              onChange({ ...filters, ppp_distress_only: !filters.ppp_distress_only })
            }
            className={`inline-flex h-8 items-center gap-1.5 rounded-md border px-2.5 text-xs font-medium transition-colors ${
              filters.ppp_distress_only
                ? "border-amber-300 bg-amber-50 text-amber-800"
                : "border-[#E2E8F0] bg-white text-[#475569] hover:bg-[#F8FAFC]"
            }`}
          >
            <Warning size={14} weight="duotone" />
            PPP Distress Only
          </button>
        </div>

        {/* Facet Selects + Export */}
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Filter by workflow status"
            value={filters.status}
            onChange={(e) => onChange({ ...filters, status: e.target.value })}
            className="h-8 rounded-md border border-[#E2E8F0] bg-white px-2 text-xs text-[#0F172A] focus:border-[#1D4ED8] focus:outline-none"
          >
            <option value="">All Statuses</option>
            <option value="new">New</option>
            <option value="reviewed">Reviewed</option>
            <option value="approved">Approved</option>
            <option value="pushed_to_crm">Pushed to CRM</option>
            <option value="disqualified">Disqualified</option>
          </select>

          <select
            aria-label="Filter by acquisition tier"
            value={filters.acquisition_tier}
            onChange={(e) => onChange({ ...filters, acquisition_tier: e.target.value })}
            className="h-8 rounded-md border border-[#E2E8F0] bg-white px-2 text-xs text-[#0F172A] focus:border-[#1D4ED8] focus:outline-none"
          >
            <option value="">All Drex Tiers</option>
            <option value="prime_succession">Prime Succession</option>
            <option value="distressed_turnaround">Distressed Turnaround</option>
            <option value="already_transitioned">Already Transitioned</option>
            <option value="insufficient_signal">Insufficient Signal</option>
          </select>

          <select
            aria-label="Filter by entity resolution match method"
            value={filters.match_method}
            onChange={(e) => onChange({ ...filters, match_method: e.target.value })}
            className="h-8 rounded-md border border-[#E2E8F0] bg-white px-2 text-xs text-[#0F172A] focus:border-[#1D4ED8] focus:outline-none"
          >
            <option value="">All ER Methods</option>
            <option value="exact_name_state">Exact Name+State</option>
            <option value="fuzzy_zip_address">Fuzzy ZIP+Addr</option>
            <option value="drex_arbiter">Drex Arbiter</option>
          </select>

          <select
            aria-label="Sort leads"
            value={filters.sort_by}
            onChange={(e) => onChange({ ...filters, sort_by: e.target.value })}
            className="h-8 rounded-md border border-[#E2E8F0] bg-white px-2 text-xs text-[#0F172A] focus:border-[#1D4ED8] focus:outline-none"
          >
            <option value="readiness_score">Sort: Readiness Score</option>
            <option value="estimated_annual_payroll">Sort: Est. Payroll</option>
            <option value="company_age_years">Sort: Company Age</option>
            <option value="p_mentions_retiring">Sort: P(Retiring)</option>
            <option value="resolved_headcount">Sort: Headcount</option>
          </select>

          <span className="px-1 font-mono text-xs text-[#64748B] tabular-nums">
            {totalCount} targets
          </span>

          <a
            href={exportHref}
            className="inline-flex h-8 items-center gap-1.5 rounded-md border border-[#E2E8F0] bg-[#0F172A] px-3 text-xs font-medium text-white transition-colors hover:bg-[#1E293B]"
          >
            <DownloadSimple size={14} weight="bold" />
            Export CSV
          </a>
        </div>
      </div>
    </div>
  );
}
