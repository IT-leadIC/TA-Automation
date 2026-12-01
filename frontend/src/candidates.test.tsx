import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { visibleNav } from "./layout/navigation";
import { ME, mockApi, renderAt } from "./test/render";

const RECRUITER = {
  ...ME,
  permissions: ["candidate.view", "candidate.edit", "candidate.reveal_contact", "application.manage",
    "requirement.view_assigned", "client.view"],
};

const CANDIDATE = {
  id: "0192f0f0-0000-7000-8000-0000000000c1", code: "CAN-000042", status: "active", merged_into_id: null,
  full_name: "Priya Sharma", primary_email: "p••••••••••a@gmail.com", primary_phone: "+91 ••••• ••210", linkedin_url: null,
  current_location: "Bengaluru", preferred_locations: ["Hyderabad"], total_exp_years: "6.0", relevant_exp_years: "5.0",
  current_employer: "Acme Semi", current_title: "Senior STA Engineer", domain_id: null, domain_name: "Physical Design",
  subdomain_id: null, subdomain_name: null, current_ctc: null, expected_ctc: null, notice_days: 60,
  availability: "serving_notice", summary: null, owner_recruiter_id: null, owner_name: "Sana Recruiter",
  do_not_contact: false, last_verified_at: null, created_at: "2026-11-30T05:00:00Z", updated_at: "2026-11-30T05:00:00Z",
  version: 1, skills: [{ skill_id: "s1", name: "PrimeTime", category: "tool", years: "5.0" }], employments: [],
  educations: [], access: { contact: false, compensation: false, basis: "masked" },
};

function candidateApi(overrides: Record<string, unknown> = {}, onReveal?: (body: unknown) => void) {
  return mockApi((method, path, body) => {
    if (path === "/auth/me") return { status: 200, body: RECRUITER };
    if (path === `/candidates/${CANDIDATE.id}` && method === "GET") return { status: 200, body: { ...CANDIDATE, ...overrides } };
    if (path === `/candidates/${CANDIDATE.id}/reveal`) {
      onReveal?.(body);
      return { status: 200, body: { ...CANDIDATE, primary_email: "priya.sharma@gmail.com", primary_phone: "+919876543210",
        access: { contact: true, compensation: false, basis: "revealed" } } };
    }
    if (path.startsWith(`/candidates/${CANDIDATE.id}/`)) return { status: 200, body: [] };
    return { status: 404 };
  });
}

describe("candidate profile", () => {
  it("masks contact and CTC, and reveals contact only with a reason", async () => {
    let sent: unknown = null;
    candidateApi({}, (b) => { sent = b; });
    renderAt(`/candidates/${CANDIDATE.id}`);
    expect(await screen.findByRole("heading", { name: "Priya Sharma" })).toBeInTheDocument();
    expect(screen.getByText("+91 ••••• ••210")).toBeInTheDocument();
    expect(screen.getAllByText("Hidden").length).toBeGreaterThanOrEqual(2); // badge + CTC

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Show contact details" }));
    const dialog = await screen.findByRole("dialog");
    const show = within(dialog).getByRole("button", { name: "Show" });
    expect(show).toBeDisabled();
    await user.type(within(dialog).getByLabelText("Reason"), "Calling about the DFT role");
    await user.click(show);
    expect(await screen.findByText("priya.sharma@gmail.com")).toBeInTheDocument();
    expect(sent).toEqual({ reason: "Calling about the DFT role" });
  });

  it("warns when the profile has not been verified recently", async () => {
    candidateApi();
    renderAt(`/candidates/${CANDIDATE.id}`);
    expect(await screen.findByRole("button", { name: "Mark details verified" })).toBeInTheDocument();
  });
});

describe("add candidate form", () => {
  it("shows possible duplicates while typing", async () => {
    mockApi((_, path) => {
      if (path === "/auth/me") return { status: 200, body: RECRUITER };
      if (path.startsWith("/candidates/check-duplicates")) {
        return { status: 200, body: [{ candidate_id: CANDIDATE.id, code: "CAN-000042", full_name: "Priya Sharma", kind: "email" }] };
      }
      if (path === "/taxonomy/domains") return { status: 200, body: [] };
      return { status: 404 };
    });
    renderAt("/candidates/new");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Email"), "priya.sharma@gmail.com");
    await waitFor(() => expect(screen.getByText(/Possibly already in the database/)).toBeInTheDocument(), { timeout: 3000 });
    expect(screen.getByRole("link", { name: /Priya Sharma \(CAN-000042\)/ })).toBeInTheDocument();
  });
});

describe("navigation", () => {
  it("shows Candidates to users who can search the talent pool", () => {
    const items = visibleNav(RECRUITER).flatMap((s) => s.items.map((i) => i.label));
    expect(items).toContain("Candidates");
    expect(visibleNav({ ...ME, permissions: [] }).flatMap((s) => s.items.map((i) => i.label))).not.toContain("Candidates");
  });
});
