import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import { ApiError, api, type Schemas } from "../api/client";

export type Me = Schemas["MeOut"];

export const ME_KEY = ["auth", "me"] as const;

/** The signed-in user, or null when there is no session. */
export function useMe() {
  return useQuery({
    queryKey: ME_KEY,
    queryFn: async (): Promise<Me | null> => {
      try {
        return await api<Me>("GET", "/auth/me");
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null;
        throw e;
      }
    },
    staleTime: 60_000,
    retry: false,
  });
}

export function can(me: Me | null | undefined, permission: string): boolean {
  return !!me && me.stage === "active" && me.permissions.includes(permission);
}

/** Where a user at a given sign-in stage belongs. */
export function pathForStage(me: Me | null | undefined): string | null {
  if (!me) return "/login";
  if (me.stage === "mfa_pending") return "/login/verify";
  if (me.stage === "mfa_enrol") return "/login/setup-mfa";
  if (me.must_change_password) return "/account?change-password=required";
  return null;
}

export function useRefreshMe() {
  const qc = useQueryClient();
  return useCallback(() => qc.invalidateQueries({ queryKey: ME_KEY }), [qc]);
}

export function useSignOut() {
  const qc = useQueryClient();
  return useCallback(async () => {
    try {
      await api("POST", "/auth/logout");
    } catch {
      // Already signed out or session expired: either way, clear local state.
    }
    qc.clear();
    qc.setQueryData(ME_KEY, null);
  }, [qc]);
}
