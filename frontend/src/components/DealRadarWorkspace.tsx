"use client";

import { useCallback, useEffect, useState } from "react";
import { Crosshair } from "@phosphor-icons/react";
import { fetchLeadDetail, fetchLeads, fetchMetrics } from "@/lib/api";
import type {
  LeadDetailResponse,
  LeadFilters,
  LeadSummary,
  MetricsResponse,
} from "@/lib/types";
import { DealRadarTable } from "./DealRadarTable";
import { EvidenceDrawer } from "./EvidenceDrawer";
import { FilterToolbar } from "./FilterToolbar";
import { KpiFunnelBar } from "./KpiFunnelBar";

const INITIAL_FILTERS: LeadFilters = {
  scored_only: true,
  ppp_distress_only: false,
  status: "",
  acquisition_tier: "",
  match_method: "",
  min_age: "",
  min_payroll: "",
  search: "",
  sort_by: "readiness_score",
  sort_dir: "desc",
};

export function DealRadarWorkspace() {
  const [metrics, setMetrics] = useState<MetricsResponse | null>(null);
  const [leads, setLeads] = useState<LeadSummary[]>([]);
  const [totalLeads, setTotalLeads] = useState<number>(0);
  const [filters, setFilters] = useState<LeadFilters>(INITIAL_FILTERS);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<LeadDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState<boolean>(false);

  const loadData = useCallback(async (activeFilters: LeadFilters) => {
    setLoading(true);
    setError(null);
    try {
      const [mRes, lRes] = await Promise.all([
        fetchMetrics(),
        fetchLeads(activeFilters),
      ]);
      setMetrics(mRes);
      setLeads(lRes.items);
      setTotalLeads(lRes.total);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Failed to load SuccessionScout API data",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => {
      void loadData(filters);
    }, 150);
    return () => clearTimeout(timer);
  }, [filters, loadData]);

  const openDrawer = useCallback(async (entityId: string) => {
    setSelectedId(entityId);
    setDetailLoading(true);
    try {
      const d = await fetchLeadDetail(entityId);
      setDetail(d);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load lead detail");
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const refreshSelectedAndList = useCallback(async () => {
    await loadData(filters);
    if (selectedId) {
      const d = await fetchLeadDetail(selectedId);
      setDetail(d);
    }
  }, [filters, loadData, selectedId]);

  return (
    <div className="min-h-screen bg-[#F8FAFC]">
      {/* Top Bar */}
      <header className="border-b border-[#E2E8F0] bg-white">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-4 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-[#0F172A] text-white">
              <Crosshair size={20} weight="bold" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-base font-semibold tracking-tight text-[#0F172A]">
                  SuccessionScout
                </h1>
                <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-medium text-[#475569]">
                  TX · NAICS 238220
                </span>
              </div>
              <p className="text-xs text-[#64748B]">
                Retiring-Owner Off-Market Acquisition & Signal Engine (Polars · DuckDB · Crawl4AI ·
                Nace.AI Drex)
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3 text-xs text-[#475569]">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-[#E2E8F0] bg-[#F8FAFC] px-2.5 py-1 font-mono text-[11px]">
              <span className="h-2 w-2 rounded-full bg-emerald-500" />
              drex-max-v1.2 + drex-max-finance
            </span>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1440px] space-y-4 px-6 py-5">
        {error && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800">
            {error}
          </div>
        )}

        <KpiFunnelBar metrics={metrics} loading={loading} />

        <FilterToolbar
          filters={filters}
          totalCount={totalLeads}
          onChange={setFilters}
        />

        <DealRadarTable
          leads={leads}
          loading={loading}
          selectedId={selectedId}
          onSelect={(lead) => void openDrawer(lead.canonical_entity_id)}
        />
      </main>

      {selectedId && (
        <EvidenceDrawer
          detail={detail}
          loading={detailLoading}
          onClose={() => {
            setSelectedId(null);
            setDetail(null);
          }}
          onRefresh={refreshSelectedAndList}
        />
      )}
    </div>
  );
}
