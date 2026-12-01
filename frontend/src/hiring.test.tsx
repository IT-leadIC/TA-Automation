import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { visibleNav } from "./layout/navigation";
import { ME, mockApi, renderAt } from "./test/render";

const MANAGER = { ...ME, roles: ["manager"], permissions: ["requirement.view_assigned", "candidate.view", "application.manage",
  "shortlist.approve", "submission.approve", "offer.approve", "offer.manage", "interview.manage"] };
const RECRUITER = { ...ME, permissions: ["requirement.view_assigned", "candidate.view", "application.manage", "offer.manage"] };

const APPROVAL = {
  id: "r1", kind: "offer", status: "pending", note: "Matches the budget", requested_by_name: "Ravi Recruiter",
  decided_by_name: null, decision_note: null, created_at: "2026-12-01T05:00:00Z", decided_at: null,
};
const ITEM = {
  approval: APPROVAL, application_id: "a1", candidate_id: "c1", candidate_name: "Kiran Rao", requirement_id: "q1",
  requirement_title: "Senior STA Engineer", stage_name: "Selected", match_score: "82.00",
  detail: { designation: "Senior STA Engineer", offered_ctc: "2350000.00", expected_ctc: "2400000.00", joining_date: "2027-02-01" },
};
const OVERVIEW = {
  application_id: "a1", candidate_id: "c1", candidate_name: "Kiran Rao", candidate_code: "CAN-000001", requirement_id: "q1",
  requirement_title: "Senior STA Engineer", stage_code: "selected", stage_name: "Selected", shortlist_status: "approved",
  can_see_ctc: false, screenings: [], approvals: [], submissions: [], interviews: [],
  offers: [{ id: "o1", status: "pending_approval", designation: "Senior STA Engineer", offered_ctc: null, expected_ctc: null,
    joining_date: "2027-02-01", notes: null, released_at: null, responded_at: null, decline_reason: null, joining: null }],
};

describe("navigation", () => {
  it("shows approvals only to approvers", () => {
    const labels = (me: typeof ME) => visibleNav(me).flatMap((s) => s.items.map((i) => i.label));
    expect(labels(MANAGER)).toContain("Approvals");
    expect(labels(RECRUITER)).not.toContain("Approvals");
  });
});

describe("approvals", () => {
  it("shows the offer and approves it", async () => {
    const calls = mockApi((method, path) => {
      if (path === "/auth/me") return { status: 200, body: MANAGER };
      if (path === "/approvals") return { status: 200, body: [ITEM] };
      if (method === "POST" && path === "/approvals/r1/decide") return { status: 200, body: { ...APPROVAL, status: "approved" } };
      return { status: 404 };
    });
    const user = userEvent.setup();
    renderAt("/approvals");
    expect(await screen.findByText("“Matches the budget”")).toBeInTheDocument();
    expect(screen.getByText(/₹23\.5 L/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(calls.find((c) => c.path === "/approvals/r1/decide")?.body).toEqual({ approve: true, note: null }));
  });

  it("needs a note to return a request", async () => {
    const calls = mockApi((method, path) => {
      if (path === "/auth/me") return { status: 200, body: MANAGER };
      if (path === "/approvals") return { status: 200, body: [ITEM] };
      if (method === "POST" && path === "/approvals/r1/decide") return { status: 200, body: { ...APPROVAL, status: "rejected" } };
      return { status: 404 };
    });
    const user = userEvent.setup();
    renderAt("/approvals");
    await user.click(await screen.findByRole("button", { name: "Return" }));
    const dialog = await screen.findByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: "Return" });
    expect(confirm).toBeDisabled();
    await user.type(screen.getByLabelText("What should change?"), "Lower the CTC");
    await user.click(confirm);
    await waitFor(() => expect(calls.find((c) => c.path === "/approvals/r1/decide")?.body)
      .toEqual({ approve: false, note: "Lower the CTC" }));
  });

  it("opens the application and hides CTC from people without access", async () => {
    mockApi((_, path) => {
      if (path === "/auth/me") return { status: 200, body: MANAGER };
      if (path === "/approvals") return { status: 200, body: [ITEM] };
      if (path === "/applications/a1/overview") return { status: 200, body: OVERVIEW };
      return { status: 404 };
    });
    const user = userEvent.setup();
    renderAt("/approvals");
    await user.click(await screen.findByText("Kiran Rao"));
    await user.click(await screen.findByRole("tab", { name: "Offer" }));
    expect(await screen.findByText("CTC amounts are hidden from you for this candidate.")).toBeInTheDocument();
    expect(screen.getByText("Pending approval")).toBeInTheDocument();
  });
});
