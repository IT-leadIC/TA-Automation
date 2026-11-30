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
import { ClientDetailPage } from "./pages/clients/ClientDetailPage";
import { ClientsPage } from "./pages/clients/ClientsPage";
import { DashboardPage } from "./pages/DashboardPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { RequirementDetailPage } from "./pages/requirements/RequirementDetailPage";
import { RequirementFormPage } from "./pages/requirements/RequirementFormPage";
import { RequirementsPage } from "./pages/requirements/RequirementsPage";

const guard = (permission: string, page: React.ReactNode) => (
  <RequirePermission permission={permission}>{page}</RequirePermission>
);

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
      { path: "requirements", element: guard("requirement.view_assigned", <RequirementsPage />) },
      { path: "requirements/new", element: guard("requirement.manage", <RequirementFormPage />) },
      { path: "requirements/:requirementId", element: guard("requirement.view_assigned", <RequirementDetailPage />) },
      { path: "requirements/:requirementId/edit", element: guard("requirement.manage", <RequirementFormPage />) },
      { path: "clients", element: guard("client.view", <ClientsPage />) },
      { path: "clients/:clientId", element: guard("client.view", <ClientDetailPage />) },
      { path: "admin/users", element: guard("user.view", <UsersPage />) },
      { path: "admin/audit", element: guard("audit.view", <AuditPage />) },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
];

export const createRouter = () => createBrowserRouter(routes);
