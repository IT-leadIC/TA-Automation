import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { visibleNav } from "./layout/navigation";
import { ME, mockApi, renderAt } from "./test/render";

const ADMIN = { ...ME, mfa_enabled: true, roles: ["admin"], permissions: [...ME.permissions, "role.manage", "settings.manage", "privacy.manage", "candidate.erase", "audit.view"] };
const PERMS = [
  { code: "candidate.view", description: "Search and view candidate profiles" },
  { code: "sourcing.run", description: "Run sourcing searches and imports" },
];
const ROLES = [
  { code: "admin", name: "Administrator", is_system: true, permissions: ["candidate.view", "sourcing.run"] },
  { code: "recruiter", name: "Recruiter", is_system: true, permissions: ["candidate.view"] },
];
const ERASURE = {
  id: "d1", candidate_id: "c1", candidate_name: "Priya Sharma", candidate_code: "CAN-000001", kind: "erasure", status: "open",
  received_on: "2026-11-20", due_on: "2026-12-20", overdue: false, channel: "email to careers@", details: "Please delete my data",
  outcome: null, assigned_to_name: "Asha Rao", closed_at: null, created_at: "2026-11-20T05:00:00Z",
};

const base = (path: string) => {
  if (path === "/auth/me") return { status: 200, body: ADMIN };
  if (path === "/notifications/unread") return { status: 200, body: { unread: 0 } };
  return null;
};

describe("administration navigation", () => {
  it("shows security, privacy and roles only to people who manage them", () => {
    const labels = (me: typeof ME) => visibleNav(me).flatMap((s) => s.items.map((i) => i.label));
    expect(labels(ADMIN)).toEqual(expect.arrayContaining(["Roles and permissions", "Security", "Privacy"]));
    expect(labels(ME)).not.toContain("Privacy");
  });
});

describe("roles", () => {
  it("keeps the Administrator role fixed and creates a new role", async () => {
    const calls = mockApi((method, path) => {
      const b = base(path);
      if (b) return b;
      if (path === "/admin/roles" && method === "GET") return { status: 200, body: ROLES };
      if (path === "/admin/permissions") return { status: 200, body: PERMS };
      if (path === "/admin/roles" && method === "POST") return { status: 201, body: {} };
      return { status: 404 };
    });
    const user = userEvent.setup();
    renderAt("/admin/roles");
    await user.click(await screen.findByRole("heading", { name: "Administrator" }));
    let dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByLabelText("Run sourcing searches and imports")).toBeDisabled();
    expect(within(dialog).queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));

    await user.click(screen.getByRole("button", { name: "New role" }));
    dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Name"), "Sourcer");
    await user.type(within(dialog).getByLabelText(/^Code/), "sourcer");
    await user.click(within(dialog).getByLabelText("Run sourcing searches and imports"));
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.find((c) => c.method === "POST" && c.path === "/admin/roles")?.body)
      .toEqual({ code: "sourcer", name: "Sourcer", permissions: ["sourcing.run"] }));
  }, 20_000); // two modals with many inputs are slow to drive in jsdom
});

describe("privacy", () => {
  it("erases only after the candidate code is typed", async () => {
    const calls = mockApi((method, path) => {
      const b = base(path);
      if (b) return b;
      if (path.startsWith("/privacy/requests?")) return { status: 200, body: [ERASURE] };
      if (method === "POST" && path === "/privacy/requests/d1/erase") return { status: 200, body: { ...ERASURE, status: "completed" } };
      return { status: 404 };
    });
    const user = userEvent.setup();
    renderAt("/admin/privacy");
    await user.click(await screen.findByText("Priya Sharma"));
    const dialog = await screen.findByRole("dialog");
    const erase = within(dialog).getByRole("button", { name: "Erase" });
    expect(erase).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText("Type CAN-000001 to confirm"), { target: { value: "CAN-000001" } });
    await user.click(erase);
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/privacy/requests/d1/erase")).toBe(true));
  });

  it("explains that retention is off until it is switched on", async () => {
    mockApi((_, path) => {
      const b = base(path);
      if (b) return b;
      if (path.startsWith("/privacy/requests?")) return { status: 200, body: [] };
      if (path === "/privacy/retention") return { status: 200, body: {
        settings: { mfa_for_everyone: false, dsr_due_days: 30, retention_enabled: false, retention_inactive_months: 24, retention_grace_days: 30 },
        renewal_due: 3, anonymise_due: 0, renewal_sample: [], anonymise_sample: [] } };
      return { status: 404 };
    });
    const user = userEvent.setup();
    renderAt("/admin/privacy");
    await user.click(await screen.findByRole("tab", { name: "Retention" }));
    expect(await screen.findByText("Retention is switched off")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Prepare renewal emails (up to 200)" })).toBeDisabled();
  });
});

describe("security settings", () => {
  it("turns on two-step verification for everyone", async () => {
    const calls = mockApi((method, path, body) => {
      const b = base(path);
      if (b) return b;
      if (path === "/admin/security") return { status: 200, body: method === "PUT" ? body : {
        mfa_for_everyone: false, dsr_due_days: 30, retention_enabled: false, retention_inactive_months: 24, retention_grace_days: 30 } };
      return { status: 404 };
    });
    const user = userEvent.setup();
    renderAt("/admin/security");
    await user.click(await screen.findByRole("switch", { name: /Require two-step verification for everyone/ }));
    await user.click(screen.getAllByRole("button", { name: "Save" }).at(0) as HTMLElement);
    await waitFor(() => expect((calls.find((c) => c.method === "PUT")?.body as { mfa_for_everyone: boolean }).mfa_for_everyone).toBe(true));
  });
});
