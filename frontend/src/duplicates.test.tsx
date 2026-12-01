import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { ME, mockApi, renderAt } from "./test/render";

const MANAGER = { ...ME, roles: ["manager"], permissions: ["candidate.view", "duplicate.review", "duplicate.merge"] };

const person = (id: string, name: string, extra: Record<string, unknown> = {}) => ({
  id, code: `CAN-0000${id.slice(-2)}`, status: "active", merged_into_id: null, full_name: name,
  primary_email: `${id}@example.com`, primary_phone: "+919876543210", linkedin_url: null, current_location: "Bengaluru",
  preferred_locations: [], total_exp_years: "6.0", relevant_exp_years: null, current_employer: "Acme Semi",
  current_title: "STA Engineer", domain_id: null, domain_name: null, subdomain_id: null, subdomain_name: null,
  current_ctc: "2400000", expected_ctc: null, notice_days: 60, availability: "unknown", summary: null,
  owner_recruiter_id: null, owner_name: null, do_not_contact: false, last_verified_at: null,
  created_at: "2026-11-30T05:00:00Z", updated_at: "2026-11-30T05:00:00Z", version: 1, skills: [], employments: [],
  educations: [], access: { contact: true, compensation: true, basis: "permission" }, ...extra,
});

const A = person("0192f0f0-0000-7000-8000-0000000000a1", "Priya Sharma");
const B = person("0192f0f0-0000-7000-8000-0000000000b2", "P. Sharma", { total_exp_years: "6.5" });
const CASE_ID = "0192f0f0-0000-7000-8000-00000000ca5e";
const summary = (p: typeof A) => ({ id: p.id, code: p.code, full_name: p.full_name, current_title: p.current_title,
  current_employer: p.current_employer, current_location: p.current_location, status: "active" });

describe("duplicate review", () => {
  it("explains the match and merges with the chosen values", async () => {
    let mergeBody: unknown = null;
    mockApi((method, path, body) => {
      if (path === "/auth/me") return { status: 200, body: MANAGER };
      if (path === `/duplicates/${CASE_ID}`) {
        return { status: 200, body: {
          case: { id: CASE_ID, classification: "high", confidence: "80.00", status: "open", review_note: null,
            reviewed_by_name: null, reviewed_at: null, created_at: "2026-12-01T05:00:00Z", a: summary(A), b: summary(B),
            reasons: [{ signal: "same_phone", detail: "Same phone number", points: 45 },
              { signal: "name", detail: "Very similar names (88%)", points: 20 }] },
          a: A, b: B, a_stats: { applications: 1, resumes: 1, notes: 0 }, b_stats: { applications: 2, resumes: 1, notes: 1 },
          mergeable_fields: ["full_name", "total_exp_years"] } };
      }
      if (method === "POST" && path === `/duplicates/${CASE_ID}/merge`) {
        mergeBody = body;
        return { status: 200, body: { id: "m1", master_id: A.id, master_code: A.code, merged_id: B.id, merged_code: B.code,
          merged_name: B.full_name, merged_by_name: "Asha Rao", merged_at: "2026-12-01T06:00:00Z", unmerged_at: null,
          unmerged_by_name: null, conflicts: [], note: null } };
      }
      if (path.startsWith(`/candidates/${A.id}`)) return { status: 200, body: path.endsWith("/duplicates") ? { open_cases: [], merges: [] } : A };
      return { status: 200, body: [] };
    });
    renderAt(`/duplicates/${CASE_ID}`);
    expect(await screen.findByText("Same phone number")).toBeInTheDocument();
    expect(screen.getByText("Very similar names (88%)")).toBeInTheDocument();

    const user = userEvent.setup();
    // Experience differs (6 vs 6.5 yrs): take the value from profile B, keep profile A as master.
    await user.click(screen.getByRole("radio", { name: "6.5 yrs" }));
    await user.click(screen.getByRole("button", { name: "Merge…" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/will be retired/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Merge" }));
    await screen.findByRole("heading", { name: "Priya Sharma" });
    expect(mergeBody).toEqual({ master_id: A.id, field_choices: { total_exp_years: "merged" }, note: null });
  });
});
