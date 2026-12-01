import {
  IconBell, IconBriefcase, IconChartBar, IconLock, IconShieldLock, IconUserShield, IconBuildingSkyscraper, IconChecklist, IconFileImport, IconMail, IconMessages, IconPlugConnected, IconSparkles, IconCopy, IconHistory, IconLayoutDashboard, IconUserSearch, IconUsers, type Icon,
} from "@tabler/icons-react";
import { can, type Me } from "../auth/session";

export type NavItem = { label: string; to: string; icon: Icon; permission?: string; anyOf?: string[] };
export type NavSection = { label: string; items: NavItem[] };

/**
 * Navigation is declared once and filtered by permission. Hiding items is only a
 * convenience: the API enforces every permission on the server.
 * Modules are added here as each phase delivers them (no placeholder links).
 */
export const NAV: NavSection[] = [
  { label: "Overview", items: [{ label: "Dashboard", to: "/", icon: IconLayoutDashboard }] },
  {
    label: "Recruitment",
    items: [
      { label: "Requirements", to: "/requirements", icon: IconBriefcase, permission: "requirement.view_assigned" },
      { label: "Candidates", to: "/candidates", icon: IconUserSearch, permission: "candidate.view" },
      { label: "Approvals", to: "/approvals", icon: IconChecklist, anyOf: ["shortlist.approve", "submission.approve", "offer.approve"] },
      { label: "Messages", to: "/messages", icon: IconMail, permission: "message.draft" },
      { label: "Imports", to: "/imports", icon: IconFileImport, permission: "sourcing.run" },
      { label: "Duplicates", to: "/duplicates", icon: IconCopy, permission: "duplicate.review" },
      { label: "Clients", to: "/clients", icon: IconBuildingSkyscraper, permission: "client.view" },
      { label: "Reports", to: "/reports", icon: IconChartBar, anyOf: ["report.view_own", "report.view_team", "report.view_all"] },
    ],
  },
  {
    label: "Administration",
    items: [
      { label: "Users", to: "/admin/users", icon: IconUsers, permission: "user.view" },
      { label: "Roles and permissions", to: "/admin/roles", icon: IconUserShield, permission: "role.manage" },
      { label: "Audit log", to: "/admin/audit", icon: IconHistory, permission: "audit.view" },
      { label: "Security", to: "/admin/security", icon: IconLock, permission: "settings.manage" },
      { label: "Privacy", to: "/admin/privacy", icon: IconShieldLock, permission: "privacy.manage" },
      { label: "Message templates", to: "/admin/messaging", icon: IconMessages, permission: "message.approve" },
      { label: "Sourcing platforms", to: "/admin/integrations", icon: IconPlugConnected, permission: "integration.manage" },
      { label: "AI and matching", to: "/admin/ai", icon: IconSparkles, permission: "ai.manage" },
      { label: "Notification rules", to: "/admin/notifications", icon: IconBell, permission: "settings.manage" },
    ],
  },
];

export function visibleNav(me: Me | null | undefined): NavSection[] {
  return NAV.map((section) => ({
    ...section,
    items: section.items.filter((item) => (item.anyOf ? item.anyOf.some((c) => can(me, c)) : !item.permission || can(me, item.permission))),
  })).filter((section) => section.items.length > 0);
}
