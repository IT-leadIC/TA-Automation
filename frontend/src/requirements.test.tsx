import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { visibleNav } from "./layout/navigation";
import { ctcRange, daysUntil, experienceRange, formatDate, inr } from "./lib/labels";
import { actionsFor } from "./pages/requirements/RequirementActions";
import { ME, mockApi, problem, renderAt } from "./test/render";

const MANAGER = {
  ...ME, roles: ["manager"],
  permissions: ["requirement.view_assigned", "requirement.view_all", "requirement.manage", "requirement.assign",
    "client.view", "client.manage"],
};

const REQUIREMENT = {
  id: "0192f0f0-0000-7000-8000-0000000000aa", code: "REQ-2026-0007", title: "Senior STA Engineer",
  client_id: "0192f0f0-0000-7000-8000-0000000000cc", client_name: "Acme Silicon", status: "draft", priority: "high",
  domain_id: null, domain_name: "Physical Design", subdomain_id: null, subdomain_name: "STA",
  exp_min: "4.0", exp_max: "8.0", ctc_min: "1800000", ctc_max: "3200000", currency: "INR",
  locations: ["Bengaluru"], work_mode: "hybrid", employment_type: "full_time", vacancies: 2, notice_max_days: 60,
  education: null, deadline: null, sourcing_target: 40, jd_text: null, internal_notes: null,
  skills: [{ skill_id: "s1", name: "PrimeTime", category: "tool", importance: "mandatory", min_years: "3.0" }],
  assignments: [], documents: [], created_by_name: "Meera Manager", created_at: "2026-11-30T05:00:00Z",
  activated_at: null, closed_at: null, version: 1,
};

describe("formatting", () => {
  it("shows CTC in lakhs and crores", () => {
    expect(inr("1800000")).toBe("₹18 L");
    expect(inr(12_500_000)).toBe("₹1.3 Cr");
    expect(ctcRange("1800000", "3200000")).toBe("₹18 L – ₹32 L");
    expect(ctcRange(null, null)).toBe("—");
  });

  it("formats experience ranges from API decimals", () => {
    expect(experienceRange("4.0", "8.5")).toBe("4–8.5 yrs");
    expect(experienceRange("3.0", null)).toBe("3+ yrs");
  });

  it("counts days to a deadline in India time", () => {
    const evening = new Date("2026-11-30T20:00:00Z"); // already 1 December in India
    expect(daysUntil("2026-12-01", evening)).toBe(0);
    expect(daysUntil("2026-11-30", evening)).toBe(-1);
    expect(formatDate("2026-12-01")).toBe("01 Dec 2026");
  });
});

describe("workflow buttons", () => {
  it("match the server's transitions", () => {
    expect(actionsFor("draft").map((a) => a.to)).toEqual(["active", "cancelled"]);
    expect(actionsFor("active").map((a) => a.to)).toEqual(["on_hold", "closed", "cancelled"]);
    expect(actionsFor("closed").map((a) => [a.to, a.needsReason])).toEqual([["active", true]]);
    expect(actionsFor("cancelled")).toEqual([]);
  });
});

describe("navigation", () => {
  it("shows recruitment pages by permission", () => {
    const recruiter = visibleNav({ ...ME, permissions: ["requirement.view_assigned", "client.view"] });
    expect(recruiter.flatMap((s) => s.items.map((i) => i.label))).toEqual(["Dashboard", "Requirements", "Clients"]);
  });
});

describe("requirements pages", () => {
  it("lists only what the API returns and offers no create button to recruiters", async () => {
    const recruiter = { ...ME, permissions: ["requirement.view_assigned", "client.view"] };
    mockApi((_, path) => {
      if (path === "/auth/me") return { status: 200, body: recruiter };
      if (path.startsWith("/requirements?")) {
        return { status: 200, body: { total: 1, items: [{
          id: REQUIREMENT.id, code: REQUIREMENT.code, title: REQUIREMENT.title, client_id: REQUIREMENT.client_id,
          client_name: "Acme Silicon", status: "active", priority: "high", domain_name: "Physical Design",
          vacancies: 2, deadline: null, recruiters: ["Asha Rao"], created_at: REQUIREMENT.created_at,
          activated_at: REQUIREMENT.created_at }] } };
      }
      return { status: 404 };
    });
    renderAt("/requirements");
    expect(await screen.findByText("Senior STA Engineer")).toBeInTheDocument();
    expect(screen.getByText("Requirements assigned to you.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /new requirement/i })).not.toBeInTheDocument();
  });

  it("explains what is missing when activation is refused", async () => {
    mockApi((method, path) => {
      if (path === "/auth/me") return { status: 200, body: MANAGER };
      if (path === `/requirements/${REQUIREMENT.id}`) return { status: 200, body: REQUIREMENT };
      if (path === `/requirements/${REQUIREMENT.id}/history`) return { status: 200, body: [] };
      if (method === "POST" && path.endsWith("/status")) {
        return problem(422, "rule_violation", "This cannot be done yet", {
          detail: "Assign at least one recruiter.", problems: ["Assign at least one recruiter."] });
      }
      return { status: 404 };
    });
    renderAt(`/requirements/${REQUIREMENT.id}`);
    expect(await screen.findByRole("heading", { name: "Senior STA Engineer" })).toBeInTheDocument();
    expect(screen.getByText("₹18 L – ₹32 L")).toBeInTheDocument();
    expect(screen.getByText(/No recruiter assigned/)).toBeInTheDocument();

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Activate" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Activate" }));
    await waitFor(() => expect(within(dialog).getByRole("alert")).toHaveTextContent("Assign at least one recruiter."));
  });

  it("asks for a reason before putting a requirement on hold", async () => {
    mockApi((_, path) => {
      if (path === "/auth/me") return { status: 200, body: MANAGER };
      if (path === `/requirements/${REQUIREMENT.id}`) return { status: 200, body: { ...REQUIREMENT, status: "active" } };
      if (path === `/requirements/${REQUIREMENT.id}/history`) return { status: 200, body: [] };
      return { status: 404 };
    });
    renderAt(`/requirements/${REQUIREMENT.id}`);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Put on hold" }));
    const dialog = await screen.findByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: "Put on hold" });
    expect(confirm).toBeDisabled();
    await user.type(within(dialog).getByLabelText(/reason/i), "Client paused hiring");
    expect(confirm).toBeEnabled();
  });
});
