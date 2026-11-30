import { useQuery } from "@tanstack/react-query";
import { api, type Schemas } from "../../api/client";
import { keys } from "../../api/queries";
import { can, useMe } from "../../auth/session";

/**
 * Account owners are chosen from people who can work on requirements. The list comes from an
 * endpoint that needs requirement.assign; users without it simply see no options.
 */
export function useOwnerOptions(enabled: boolean): { value: string; label: string }[] {
  const { data: me } = useMe();
  const users = useQuery({
    queryKey: keys.assignable,
    queryFn: () => api<Schemas["AssignableUserOut"][]>("GET", "/requirements/assignable-users"),
    enabled: enabled && can(me, "requirement.assign"),
    staleTime: 60_000,
  });
  return (users.data ?? []).map((u) => ({ value: u.id, label: u.full_name }));
}
