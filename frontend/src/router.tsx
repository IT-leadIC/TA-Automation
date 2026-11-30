import { createBrowserRouter, type RouteObject } from "react-router";
import { RequirePermission, RequireSignedIn } from "./auth/guards";
import { AppLayout } from "./layout/AppLayout";
import { AccountPage } from "./pages/AccountPage";
import { AuditPage } from "./pages/admin/AuditPage";
import { UsersPage } from "./pages/admin/UsersPage";
import { ForgotPasswordPage } from "./pages/auth/ForgotPasswordPage";
import { LoginPage } from "./pages/auth/LoginPage";
import { SetPasswordPage } from "./pages/auth/SetPasswordPage";
import { SetupMfaPage } from "./pages/auth/SetupMfaPage";
import { VerifyMfaPage } from "./pages/auth/VerifyMfaPage";
import { DashboardPage } from "./pages/DashboardPage";
import { NotFoundPage } from "./pages/NotFoundPage";

export const routes: RouteObject[] = [
  { path: "/login", element: <LoginPage /> },
  { path: "/login/verify", element: <VerifyMfaPage /> },
  { path: "/login/setup-mfa", element: <SetupMfaPage /> },
  { path: "/forgot-password", element: <ForgotPasswordPage /> },
  { path: "/set-password", element: <SetPasswordPage /> },
  {
    element: (
      <RequireSignedIn>
        <AppLayout />
      </RequireSignedIn>
    ),
    children: [
      { index: true, element: <DashboardPage /> },
      { path: "account", element: <AccountPage /> },
      { path: "admin/users", element: <RequirePermission permission="user.view"><UsersPage /></RequirePermission> },
      { path: "admin/audit", element: <RequirePermission permission="audit.view"><AuditPage /></RequirePermission> },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
];

export const createRouter = () => createBrowserRouter(routes);
