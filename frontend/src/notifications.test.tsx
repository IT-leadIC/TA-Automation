import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { visibleNav } from "./layout/navigation";
import { ME, mockApi, renderAt } from "./test/render";

const ADMIN = { ...ME, roles: ["admin"], permissions: [...ME.permissions, "settings.manage"] };
const NOTICE = {
  id: "n1", type: "approval", title: "Shortlist approved: Kiran Rao for Senior STA Engineer", body: "By Meera Manager.",
  link: "/notifications", read_at: null, created_at: "2026-12-01T05:00:00Z",
};
const CHOICES = [
  { code: "approval", label: "Manager approval", description: "Needs your decision.", enabled: true, email_allowed: true, in_app: true, email: true },
  { code: "sourcing.progress", label: "Candidate sourcing progress", description: "Imports.", enabled: true, email_allowed: false, in_app: true, email: true },
  { code: "duplicate.review", label: "Duplicate review", description: "Daily.", enabled: false, email_allowed: false, in_app: true, email: true },
];
const TYPES = [
  { code: "approval", label: "Manager approval", description: "Needs your decision." },
  { code: "sourcing.progress", label: "Candidate sourcing progress", description: "Imports." },
];
const SETTINGS = {
  types: { approval: { enabled: true, email: true }, "sourcing.progress": { enabled: true, email: false } },
  interview_reminder_hours: 24, candidate_interview_reminder: true, feedback_pending_hours: 24, client_feedback_days: 5,
  offer_followup_days: 3, joining_reminder_days: 3, deadline_warning_days: 3, idle_days: 3,
};

describe("notification bell", () => {
  it("shows the unread count, lists notices and opens one", async () => {
    const calls = mockApi((method, path) => {
      if (path === "/auth/me") return { status: 200, body: ME };
      if (path === "/notifications/unread") return { status: 200, body: { unread: 1 } };
      if (path.startsWith("/notifications?")) return { status: 200, body: { items: [NOTICE], unread: 1 } };
      if (path === "/notifications/preferences") return { status: 200, body: CHOICES };
      if (method === "POST" && path === "/notifications/n1/read") return { status: 200, body: { ...NOTICE, read_at: "2026-12-01T06:00:00Z" } };
      return { status: 404 };
    });
    const user = userEvent.setup();
    renderAt("/");
    const bell = await screen.findByRole("button", { name: "Notifications, 1 unread" });
    await user.click(bell);
    await user.click(await screen.findByText(NOTICE.title));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/notifications/n1/read")).toBe(true));
    expect(await screen.findByText("What you receive")).toBeInTheDocument();
  });
});

describe("my notification choices", () => {
  it("offers email only where the administrator allowed it", async () => {
    const calls = mockApi((_, path) => {
      if (path === "/auth/me") return { status: 200, body: ME };
      if (path === "/notifications/unread") return { status: 200, body: { unread: 0 } };
      if (path.startsWith("/notifications?")) return { status: 200, body: { items: [], unread: 0 } };
      if (path === "/notifications/preferences") return { status: 200, body: CHOICES };
      return { status: 404 };
    });
    const user = userEvent.setup();
    renderAt("/notifications");
    expect(await screen.findByText("No notifications yet.")).toBeInTheDocument();
    expect(await screen.findByRole("switch", { name: "Candidate sourcing progress by email" })).toBeDisabled();
    expect(screen.getByRole("switch", { name: "Duplicate review in the app" })).toBeDisabled();
    expect(screen.getByText("Switched off for everyone by your administrator.")).toBeInTheDocument();
    await user.click(screen.getByRole("switch", { name: "Manager approval in the app" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body)
      .toEqual([{ code: "approval", in_app: false, email: true }]));
  });
});

describe("notification rules (administrator)", () => {
  it("is in the navigation only for people who manage settings", () => {
    const labels = (me: typeof ME) => visibleNav(me).flatMap((s) => s.items.map((i) => i.label));
    expect(labels(ADMIN)).toContain("Notification rules");
    expect(labels(ME)).not.toContain("Notification rules");
  });

  it("approves email for a kind and saves", async () => {
    const calls = mockApi((method, path, body) => {
      if (path === "/auth/me") return { status: 200, body: ADMIN };
      if (path === "/notifications/unread") return { status: 200, body: { unread: 0 } };
      if (path === "/admin/notifications") return { status: 200, body: { settings: method === "PUT" ? body : SETTINGS, types: TYPES } };
      return { status: 404 };
    });
    const user = userEvent.setup();
    renderAt("/admin/notifications");
    const row = (await screen.findByText("Candidate sourcing progress")).closest("tr") as HTMLElement;
    await user.click(within(row).getByRole("switch", { name: "Candidate sourcing progress email allowed" }));
    await user.click(screen.getAllByRole("button", { name: "Save" }).at(0) as HTMLElement);
    await waitFor(() => {
      const put = calls.find((c) => c.method === "PUT" && c.path === "/admin/notifications");
      expect((put?.body as typeof SETTINGS).types["sourcing.progress"]).toEqual({ enabled: true, email: true });
    });
  });
});
