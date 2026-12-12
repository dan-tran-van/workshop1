import { useEffect, useState } from "react";
import type { CataloguePlan, PlanCatalogueLoader } from "../../data/plans";

export function usePlanCatalogue(loadPlans: PlanCatalogueLoader) {
  const [catalogue, setCatalogue] = useState<CataloguePlan[]>([]);

  useEffect(() => {
    const controller = new AbortController();
    loadPlans(controller.signal)
      .then(({ plans }) => {
        if (!controller.signal.aborted && Array.isArray(plans)) setCatalogue(plans);
      })
      .catch(() => {
        // The standalone demo uses its published prices if the API is unavailable.
      });
    return () => controller.abort();
  }, [loadPlans]);

  return catalogue;
}
