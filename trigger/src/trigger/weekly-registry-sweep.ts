import { logger, schedules } from "@trigger.dev/sdk/v3";
import { apiRequest } from "../lib/api.js";

export interface WeeklySweepResult {
  run_id: string;
  resolved_30yr_count: number;
  dol_counts: {
    dol_combined_matched: number;
    dol_sf_only_matched: number;
  };
  ppp_distress_count: number;
}

export const weeklyRegistrySweep = schedules.task({
  id: "weekly-registry-sweep",
  cron: "0 6 * * 1", // Every Monday at 06:00 UTC
  maxDuration: 900,
  run: async (payload) => {
    logger.info("Starting weekly TX Comptroller + DOL 5500/5500-SF registry sweep", {
      timestamp: payload.timestamp,
      upcoming: payload.upcoming,
    });

    const summary = await apiRequest<WeeklySweepResult>("/api/pipeline/sweep", {
      method: "POST",
      body: JSON.stringify({
        state: "TX",
        naics: "238220",
        min_loan: 150000,
        min_age_years: 30,
        crawl_limit: 15,
        skip_download: false,
        only_stale: true,
      }),
    });

    logger.info("Weekly registry sweep finished", { summary });
    return summary;
  },
});
