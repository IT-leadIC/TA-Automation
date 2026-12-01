import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { visibleNav } from "./layout/navigation";
import { ME, mockApi, renderAt } from "./test/render";

const RECRUITER = { ...ME, mfa_enabled: true, permissions: [...ME.permissions, "report.view_own"] };
const MANAGER = { ...ME, mfa_enabled: true, roles: ["manager"], permissions: [...ME.permissions, "report.view_own", "report.view_team", "report.view_all", "requirement.assign"] };
const FUNNEL = { added: 12, contacted: 8, screened: 6, shortlisted: 4, submitted: 3, client_shortlisted: 2, interviewed: 2, selected: 1, offered: 1, accepted: 1, joined: 0 };
const PROGRESS = {
  id: "q1", code: "REQ-2026-0001", title: "Senior STA Engineer", client: "Acme Silicon", status: "active", priority: "high", vacancies: 2,
  sourcing_target: 40, sourced: 12, submitted: 3, interviewed: 2, offered: 1, joined: 0, age_days: 9, deadline: "2026-11-20", overdue: true,
};
const ME_DASH = {
  month: "2026-12-01",
  targets: [{ key: "monthly_sourced", label: "Sourced this month", done: 12, target: 150 }],
  this_month: { sourced: 12, matched: 5, shortlisted: 4, contacted: 7, interviews: 2, offers: 1, accepted: 1, joined: 0 },
  requirements: [PROGRESS],
  pending: { drafts: 2, returned_messages: 0, awaiting_approval: 1, feedback_missing: 0, offers_unanswered: 0, joining_overdue: 0, unread_notifications: 0 },
};
const TEAM = {
  requirements: [PROGRESS], funnel_30d: FUNNEL,
  workload: [{ id: "u1", recruiter: "Ravi Recruiter", requirements: 3, open_candidates: 27, interviews_next_7d: 2, awaiting_approval: 1 }],
  recruiter_kpis: [{ id: "u1", recruiter: "Ravi Recruiter", ...FUNNEL }],
};
const REPORT = {
  key: "clients", title: "Client-wise hiring report", start: "2026-11-02", end: "2026-12-01", scope: "All recruiters",
  columns: [{ key: "client", label: "Client", kind: "text" }, { key: "added", label: "Added to pipeline", kind: "int" },
    { key: "join_rate", label: "Joined ÷ added", kind: "pct" }],
  rows: [{ id: "c1", client: "Acme Silicon", added: 1200, join_rate: 2.5 }, { id: "c2", client: "Beta Chips", added: 0, join_rate: null }],
  notes: ["A note about the report."],
};

describe("dashboard", () => {
  it("shows a recruiter their month, targets and pending work", async () => {
    mockApi((_, path) => {
      if (path === "/auth/me") return { status: 200, body: RECRUITER };
      if (path === "/dashboard/me") return { status: 200, body: ME_DASH };
      if (path === "/interviews/upcoming") return { status: 200, body: [] };
      if (path === "/notifications/unread") return { status: 200, body: { unread: 0 } };
      return { status: 404 };
    });
    renderAt("/");
    expect(await screen.findByText("Strong AI matches")).toBeInTheDocument();
    expect(screen.queryByRole("tab")).not.toBeInTheDocument(); // one view only: no tabs
    expect(screen.getByLabelText("Sourced this month: 12 of 150")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Message drafts" })).toBeInTheDocument();
    expect(screen.queryByText("Messages returned to you")).not.toBeInTheDocument(); // zero counts are hidden
    expect(screen.getByText("Overdue")).toBeInTheDocument();
  });

  it("opens managers on the team view", async () => {
    mockApi((_, path) => {
      if (path === "/auth/me") return { status: 200, body: MANAGER };
      if (path === "/dashboard/manager") return { status: 200, body: TEAM };
      if (path === "/report-targets") return { status: 200, body: { default: { daily_sourced: 10, monthly_sourced: 150, monthly_submissions: 10, monthly_joins: 1 }, people: {} } };
      if (path === "/notifications/unread") return { status: 200, body: { unread: 0 } };
      return { status: 404 };
    });
    renderAt("/");
    expect(await screen.findByRole("tab", { name: "Team", selected: true })).toBeInTheDocument();
    const workload = (await screen.findByText("Recruiter workload")).closest(".mantine-Card-root") as HTMLElement;
    expect(within(workload).getByText("27")).toBeInTheDocument();
    expect(await screen.findByText("Recruiter targets")).toBeInTheDocument();
  });
});

describe("reports", () => {
  it("is in the navigation for people with report access", () => {
    const labels = (me: typeof ME) => visibleNav(me).flatMap((s) => s.items.map((i) => i.label));
    expect(labels(RECRUITER)).toContain("Reports");
    expect(labels(ME)).not.toContain("Reports");
  });

  it("shows a report, changes the period and offers downloads", async () => {
    const calls = mockApi((_, path) => {
      if (path === "/auth/me") return { status: 200, body: MANAGER };
      if (path === "/reports") return { status: 200, body: [{ key: "clients", title: "Client-wise hiring", description: "Per client." }, { key: "requirements", title: "Requirement-wise", description: "Per requirement." }] };
      if (path.startsWith("/reports/clients?")) return { status: 200, body: REPORT };
      if (path.startsWith("/clients")) return { status: 200, body: [] };
      if (path === "/notifications/unread") return { status: 200, body: { unread: 0 } };
      return { status: 404 };
    });
    renderAt("/reports?report=clients&start=2026-11-02&end=2026-12-01");
    expect(await screen.findByText("Acme Silicon")).toBeInTheDocument();
    expect(screen.getByText("1,200")).toBeInTheDocument();
    expect(screen.getByText("2.5%")).toBeInTheDocument();
    expect(screen.getByText("A note about the report.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Excel" })).toHaveAttribute("href", "/api/v1/reports/clients/export?format=xlsx&start=2026-11-02&end=2026-12-01");
    expect(screen.getByRole("link", { name: "CSV" }).getAttribute("href")).toContain("format=csv");

    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-10-01" } });
    await waitFor(() => expect(calls.some((c) => c.path.startsWith("/reports/clients?start=2026-10-01"))).toBe(true));
  });
});
