import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { visibleNav } from "./layout/navigation";
import { ME, mockApi, renderAt } from "./test/render";

const MANAGER = {
  ...ME, roles: ["manager"],
  permissions: ["requirement.view_assigned", "requirement.view_all", "requirement.manage", "client.view", "candidate.view"],
};
const ADMIN = { ...ME, roles: ["admin"], permissions: ["user.view", "audit.view", "ai.manage", "candidate.view"] };

const PD = { id: "d-pd", code: "physical-design", name: "Physical Design", subdomains: [{ id: "d-sta", code: "sta", name: "STA" }] };

const REQUIREMENT = {
  id: "0192f0f0-0000-7000-8000-0000000000aa", code: "REQ-2026-0007", title: "Draft",
  client_id: "0192f0f0-0000-7000-8000-0000000000cc", client_name: "Acme Silicon", status: "draft", priority: "medium",
  domain_id: null, domain_name: null, subdomain_id: null, subdomain_name: null,
  exp_min: null, exp_max: null, ctc_min: null, ctc_max: null, currency: "INR",
  locations: [], work_mode: "onsite", employment_type: "full_time", vacancies: 1, notice_max_days: null,
  education: null, deadline: null, sourcing_target: null, jd_text: "Senior STA Engineer, 4-8 years, PrimeTime and Tcl.",
  internal_notes: null, skills: [], assignments: [], documents: [], created_by_name: "Meera Manager",
  created_at: "2026-11-30T05:00:00Z", activated_at: null, closed_at: null, version: 3,
};

const JD_SUGGESTION = {
  ai: { provider: "mock", model: "rules", live: false, prompt_version: "jd.parse/v1", cost_usd: "0" },
  extraction: {
    title: "Senior STA Engineer", exp_min_years: 4, exp_max_years: 8, ctc_min_lakh: null, ctc_max_lakh: null,
    locations: ["Bengaluru"], work_mode: "hybrid", education: null, notice_max_days: null, domain: "Physical Design",
    subdomain: "STA", skills: [], summary: "",
  },
  skills: [
    { skill_id: "s-pt", name: "PrimeTime", category: "tool", importance: "mandatory", years: 3 },
    { skill_id: "s-tcl", name: "Tcl", category: "language", importance: "mandatory", years: null },
  ],
  unknown_skills: ["QuantumFlux"], domain_id: "d-pd", subdomain_id: "d-sta",
};

describe("navigation", () => {
  it("shows AI settings only to people who can manage AI", () => {
    const labels = (me: typeof ME) => visibleNav(me).flatMap((s) => s.items.map((i) => i.label));
    expect(labels(ADMIN)).toContain("AI and matching");
    expect(labels(MANAGER)).not.toContain("AI and matching");
  });
});

describe("AI suggestions on the requirement form", () => {
  it("applies only the suggestions the user keeps, and saves nothing by itself", async () => {
    const calls = mockApi((method, path) => {
      if (path === "/auth/me") return { status: 200, body: MANAGER };
      if (path === `/requirements/${REQUIREMENT.id}`) return { status: 200, body: REQUIREMENT };
      if (path === "/taxonomy/domains") return { status: 200, body: [PD] };
      if (path.startsWith("/clients")) return { status: 200, body: [{ id: REQUIREMENT.client_id, name: "Acme Silicon" }] };
      if (method === "POST" && path.endsWith("/ai/parse-jd")) return { status: 200, body: JD_SUGGESTION };
      return { status: 404 };
    });
    const user = userEvent.setup();
    renderAt(`/requirements/${REQUIREMENT.id}/edit`);

    await user.click(await screen.findByRole("button", { name: /suggest from jd/i }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/built-in rules were used/i)).toBeInTheDocument();
    expect(within(dialog).getByText("QuantumFlux")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("checkbox", { name: /use work mode/i }));
    await user.click(within(dialog).getByRole("button", { name: /apply \d+ to the form/i }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByLabelText(/job title/i)).toHaveValue("Senior STA Engineer");
    expect(screen.getByText("PrimeTime")).toBeInTheDocument();
    expect(screen.getByLabelText("Work mode", { selector: "input:not([type=hidden])" })).toHaveValue("On-site");  // unticked: not applied
    expect(calls.filter((c) => c.method === "PATCH")).toEqual([]);     // nothing saved until the form is saved
  });

  it("is disabled until the requirement has a saved JD", async () => {
    mockApi((_, path) => {
      if (path === "/auth/me") return { status: 200, body: MANAGER };
      if (path === `/requirements/${REQUIREMENT.id}`) return { status: 200, body: { ...REQUIREMENT, jd_text: null } };
      if (path === "/taxonomy/domains") return { status: 200, body: [PD] };
      if (path.startsWith("/clients")) return { status: 200, body: [] };
      return { status: 404 };
    });
    renderAt(`/requirements/${REQUIREMENT.id}/edit`);
    expect(await screen.findByRole("button", { name: /suggest from jd/i })).toBeDisabled();
  });
});

describe("AI and matching settings", () => {
  it("shows the provider status and refuses weights that do not add up to 100", async () => {
    const calls = mockApi((method, path) => {
      if (path === "/auth/me") return { status: 200, body: ADMIN };
      if (path === "/admin/ai/settings") {
        return { status: 200, body: {
          monthly_budget_usd: 50, live_provider: false, spent_this_month_usd: 0,
          models: [{ id: "claude-opus-5-5", input_per_million_usd: 4, output_per_million_usd: 20 }],
          tasks: { "jd.parse": { enabled: true, model: "claude-opus-5-5", effort: "low" } },
        } };
      }
      if (path === "/admin/ai/usage") return { status: 200, body: { month_start: "2026-12-01", spent_usd: 0, by_task: {} } };
      if (method === "GET" && path === "/admin/scoring-profile") {
        return { status: 200, body: { version: 1, weights: { mandatory_skills: 40, experience: 60 },
          labels: { mandatory_skills: "Mandatory skills", experience: "Experience" } } };
      }
      return { status: 404 };
    });
    renderAt("/admin/ai");

    expect(await screen.findByText("Built-in rules only")).toBeInTheDocument();
    expect(screen.getByText("No AI calls this month.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Experience"), { target: { value: "50" } });
    expect(screen.getByText("Total: 90%")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save weights" })).toBeDisabled();
    expect(calls.filter((c) => c.method === "PUT")).toEqual([]);
  });
});
