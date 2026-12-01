import { idempotencyKeys, logger, task } from "@trigger.dev/sdk/v3";
import { apiRequest, type CrmPushResponse, type LeadListResponse } from "../lib/api.js";

export interface PushApprovedPayload {
  canonical_entity_id?: string;
  limit?: number;
}

export const pushApprovedLeads = task({
  id: "push-approved-leads",
  retry: {
    maxAttempts: 4,
    minTimeoutInMs: 1500,
    maxTimeoutInMs: 30000,
    factor: 2,
  },
  run: async (payload: PushApprovedPayload) => {
    const targetIds: string[] = [];

    if (payload.canonical_entity_id) {
      targetIds.push(payload.canonical_entity_id);
    } else {
      const approved = await apiRequest<LeadListResponse>(
        `/api/leads?status=approved&limit=${payload.limit ?? 50}`,
      );
      for (const item of approved.items) {
        targetIds.push(item.canonical_entity_id);
      }
    }

    const dispatches: CrmPushResponse[] = [];
    for (const entityId of targetIds) {
      const triggerIdemKey = await idempotencyKeys.create(`crm-push-${entityId}`);
      logger.info("Dispatching approved lead to CRM/Lob", {
        entityId,
        triggerIdemKey,
      });

      const res = await apiRequest<CrmPushResponse>(
        `/api/leads/${encodeURIComponent(entityId)}/push`,
        {
          method: "POST",
          body: JSON.stringify({
            idempotency_key: `push:${entityId}`,
          }),
        },
      );
      dispatches.push(res);
    }

    return {
      dispatched_count: dispatches.length,
      dispatches,
    };
  },
});
