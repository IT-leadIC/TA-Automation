import { type ComponentType, lazy, type ReactNode, Suspense } from "react";
import { createBrowserRouter, type RouteObject } from "react-router";
import { FullPageLoader, RequirePermission, RequireSignedIn } from "./auth/guards";
import { AppLayout } from "./layout/AppLayout";
import { AccountPage } from "./pages/AccountPage";
import { ForgotPasswordPage } from "./pages/auth/ForgotPasswordPage";
import { LoginPage } from "./pages/auth/LoginPage";
import { SetPasswordPage } from "./pages/auth/SetPasswordPage";
import { SetupMfaPage } from "./pages/auth/SetupMfaPage";
import { VerifyMfaPage } from "./pages/auth/VerifyMfaPage";
import { DashboardPage } from "./pages/DashboardPage";
import { NotFoundPage } from "./pages/NotFoundPage";

/** Work areas load on first use, so sign-in and the dashboard stay fast. */
function page<K extends string>(load: () => Promise<Record<K, ComponentType>>, name: K) {
  const Component = lazy(async (): Promise<{ default: ComponentType }> => ({ default: (await load())[name] }));
  return (
    <Suspense fallback={<FullPageLoader />}>
      <Component />
    </Suspense>
  );
}

const requirements = () => import("./pages/requirements/RequirementsPage");
const requirementDetail = () => import("./pages/requirements/RequirementDetailPage");
const requirementForm = () => import("./pages/requirements/RequirementFormPage");
const candidates = () => import("./pages/candidates/CandidatesPage");
const candidateDetail = () => import("./pages/candidates/CandidateDetailPage");
const candidateForm = () => import("./pages/candidates/CandidateFormPage");
const clients = () => import("./pages/clients/ClientsPage");
const clientDetail = () => import("./pages/clients/ClientDetailPage");
const users = () => import("./pages/admin/UsersPage");
const audit = () => import("./pages/admin/AuditPage");
const aiSettings = () => import("./pages/admin/AISettingsPage");
const integrations = () => import("./pages/admin/IntegrationsPage");
const messagingAdmin = () => import("./pages/admin/MessagingPage");
const notificationsAdmin = () => import("./pages/admin/NotificationSettingsPage");
const notificationsPage = () => import("./pages/notifications/NotificationsPage");
const reports = () => import("./pages/reports/ReportsPage");
const rolesAdmin = () => import("./pages/admin/RolesPage");
const securityAdmin = () => import("./pages/admin/SecurityPage");
const privacyAdmin = () => import("./pages/admin/PrivacyPage");
const messages = () => import("./pages/messages/MessagesPage");
const approvals = () => import("./pages/hiring/ApprovalsPage");
const imports = () => import("./pages/imports/ImportsPage");
const importNew = () => import("./pages/imports/ImportNewPage");
const importDetail = () => import("./pages/imports/ImportPage");
const duplicates = () => import("./pages/duplicates/DuplicatesPage");
const duplicateCase = () => import("./pages/duplicates/DuplicateCasePage");

const guard = (permission: string, element: ReactNode) => (
  <RequirePermission permission={permission}>{element}</RequirePermission>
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
      { path: "notifications", element: page(notificationsPage, "NotificationsPage") },
      { path: "reports", element: <RequirePermission anyOf={["report.view_own", "report.view_team", "report.view_all"]}>{page(reports, "ReportsPage")}</RequirePermission> },
      { path: "requirements", element: guard("requirement.view_assigned", page(requirements, "RequirementsPage")) },
      { path: "requirements/new", element: guard("requirement.manage", page(requirementForm, "RequirementFormPage")) },
      { path: "requirements/:requirementId", element: guard("requirement.view_assigned", page(requirementDetail, "RequirementDetailPage")) },
      { path: "requirements/:requirementId/edit", element: guard("requirement.manage", page(requirementForm, "RequirementFormPage")) },
      { path: "candidates", element: guard("candidate.view", page(candidates, "CandidatesPage")) },
      { path: "candidates/new", element: guard("candidate.edit", page(candidateForm, "CandidateFormPage")) },
      { path: "candidates/:candidateId", element: guard("candidate.view", page(candidateDetail, "CandidateDetailPage")) },
      { path: "candidates/:candidateId/edit", element: guard("candidate.edit", page(candidateForm, "CandidateFormPage")) },
      { path: "duplicates", element: guard("duplicate.review", page(duplicates, "DuplicatesPage")) },
      { path: "duplicates/:caseId", element: guard("duplicate.review", page(duplicateCase, "DuplicateCasePage")) },
      { path: "approvals", element: <RequirePermission anyOf={["shortlist.approve", "submission.approve", "offer.approve"]}>{page(approvals, "ApprovalsPage")}</RequirePermission> },
      { path: "messages", element: guard("message.draft", page(messages, "MessagesPage")) },
      { path: "imports", element: guard("sourcing.run", page(imports, "ImportsPage")) },
      { path: "imports/new", element: guard("sourcing.run", page(importNew, "ImportNewPage")) },
      { path: "imports/:importId", element: guard("sourcing.run", page(importDetail, "ImportPage")) },
      { path: "clients", element: guard("client.view", page(clients, "ClientsPage")) },
      { path: "clients/:clientId", element: guard("client.view", page(clientDetail, "ClientDetailPage")) },
      { path: "admin/users", element: guard("user.view", page(users, "UsersPage")) },
      { path: "admin/audit", element: guard("audit.view", page(audit, "AuditPage")) },
      { path: "admin/roles", element: guard("role.manage", page(rolesAdmin, "RolesPage")) },
      { path: "admin/security", element: guard("settings.manage", page(securityAdmin, "SecurityPage")) },
      { path: "admin/privacy", element: guard("privacy.manage", page(privacyAdmin, "PrivacyPage")) },
      { path: "admin/messaging", element: guard("message.approve", page(messagingAdmin, "MessagingPage")) },
      { path: "admin/integrations", element: guard("integration.manage", page(integrations, "IntegrationsPage")) },
      { path: "admin/ai", element: guard("ai.manage", page(aiSettings, "AISettingsPage")) },
      { path: "admin/notifications", element: guard("settings.manage", page(notificationsAdmin, "NotificationSettingsPage")) },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
];

export const createRouter = () => createBrowserRouter(routes);
