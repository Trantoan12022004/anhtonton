import { useCallback, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { fetchLicenseStatus } from "./api";
import type { LicenseStatus } from "./types";

export function useLicenseGate() {
  const queryClient = useQueryClient();
  const [isManualRefreshing, setIsManualRefreshing] = useState(false);

  const query = useQuery<LicenseStatus, Error>({
    queryKey: ["license-status"],
    queryFn: () => fetchLicenseStatus(false),
    staleTime: 0,
    refetchOnWindowFocus: true,
    retry: 1,
    refetchInterval: (q) => {
      const data = q.state.data;
      if (!data) return false;
      if (data.status === "pending" || Boolean(data.pending_renewal_plan)) {
        return 15_000;
      }
      if (data.status === "active") {
        return 15 * 60_000;
      }
      return false;
    },
  });

  const refreshStatus = useCallback(async () => {
    setIsManualRefreshing(true);
    try {
      const fresh = await fetchLicenseStatus(true);
      queryClient.setQueryData(["license-status"], fresh);
      return fresh;
    } finally {
      setIsManualRefreshing(false);
    }
  }, [queryClient]);

  const setLicenseData = useCallback(
    (next: LicenseStatus) => {
      queryClient.setQueryData(["license-status"], next);
    },
    [queryClient],
  );

  const statusData = query.data ?? null;
  const isInitialLoading = query.isLoading && !statusData;
  const isUnlocked = Boolean(statusData?.is_unlocked);
  const hasFullFeatures = Boolean(
    isUnlocked &&
      (statusData?.full_features_enabled ??
        (statusData?.tier === "studio" && Boolean(statusData?.entitlements?.allow_full_features))),
  );

  return {
    statusData,
    isInitialLoading,
    isRefreshing: isManualRefreshing || query.isFetching,
    isUnlocked,
    hasFullFeatures,
    error: query.error?.message ?? null,
    refreshStatus,
    setLicenseData,
  };
}
