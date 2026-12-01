import { logger, schedules } from "@trigger.dev/sdk/v3";
import { apiRequest, type LeadListResponse } from "../lib/api.js";

interface RescoreResult {
  canonical_entity_id: string;
  crawl_stats: { crawled: number; new_snippets: number };
  score_stats: { entities_scored: number; snippets_scored: number };
}

export const incrementalReviewMonitor = schedules.task({
  id: "incremental-review-monitor",
  cron: "0 8 * * 3", // Every Wednesday at 08:00 UTC
  maxDuration: 600,
  run: async (payload) => {
    logger.info("Scanning for stale leads (>7 days since last crawl)", {
      timestamp: payload.timestamp,
    });

    const staleLeads = await apiRequest<LeadListResponse>(
      "/api/leads?stale_days=7&limit=25&sort_by=readiness_score&sort_dir=desc",
    );

    const results: RescoreResult[] = [];
    for (const lead of staleLeads.items) {
      // Diffs new snippets and runs Drex ONLY on unscored new snippets
      const res = await apiRequest<RescoreResult>(
        `/api/leads/${encodeURIComponent(lead.canonical_entity_id)}/rescore`,
        {
          method: "POST",
          body: JSON.stringify({
            recrawl: true,
            only_new_snippets: true,
          }),
        },
      );
      results.push(res);
    }

    const totalNewSnippets = results.reduce((acc, r) => acc + r.crawl_stats.new_snippets, 0);
    const totalDrexRescored = results.reduce((acc, r) => acc + r.score_stats.entities_scored, 0);

    logger.info("Incremental review monitor complete", {
      checked: staleLeads.items.length,
      totalNewSnippets,
      totalDrexRescored,
    });

    return {
      checked: staleLeads.items.length,
      totalNewSnippets,
      totalDrexRescored,
      results,
    };
  },
});
