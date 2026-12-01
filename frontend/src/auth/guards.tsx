import { Center, Loader } from "@mantine/core";
import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";
import { ErrorState } from "../components/ErrorState";
import { can, pathForStage, useMe } from "./session";

export function FullPageLoader() {
  return (
    <Center h="100vh">
      <Loader aria-label="Loading" />
    </Center>
  );
}

/** Renders children only for a fully signed-in user; otherwise redirects to the right step. */
export function RequireSignedIn({ children }: { children: ReactNode }) {
  const { data: me, isPending, error, refetch } = useMe();
  const location = useLocation();
  if (isPending) return <FullPageLoader />;
  if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
  const target = pathForStage(me);
  const allowPasswordChange = target?.startsWith("/account") && location.pathname === "/account";
  if (target && !allowPasswordChange) {
    return <Navigate to={target} replace state={{ from: location.pathname }} />;
  }
  return <>{children}</>;
}

/** Shows a 403 message instead of the page when the user lacks the permission. */
export function RequirePermission({ permission, anyOf, children }: {
  permission?: string; anyOf?: string[]; children: ReactNode;
}) {
  const { data: me } = useMe();
  const codes = anyOf ?? (permission ? [permission] : []);
  if (!codes.some((c) => can(me, c))) {
    return <ErrorState title="Not available" message="Your role does not include access to this page." />;
  }
  return <>{children}</>;
}
