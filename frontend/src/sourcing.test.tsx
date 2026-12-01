import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { visibleNav } from "./layout/navigation";
import { ME, mockApi, renderAt } from "./test/render";

const RECRUITER = { ...ME, roles: ["recruiter"], permissions: ["requirement.view_assigned", "candidate.view", "candidate.edit",
  "sourcing.run", "application.manage"] };
const ADMIN = { ...ME, roles: ["admin"], permissions: ["user.view", "integration.manage"] };

const BATCH = {
  id: "b1", kind: "spreadsheet", source: "naukri", status: "pending", file_name: "naukri.csv",
  requirement_id: "r1", requirement_title: "Senior STA Engineer", sourcing_run_id: null, add_to_pipeline: false,
  headers: ["Candidate Name", "Email ID", "Remarks"],
  mapping: { "Candidate Name": "full_name", "Email ID": "email", Remarks: "ignore" },
  fields: [{ key: "full_name", label: "Full name" }, { key: "email", label: "Email" }, { key: "summary", label: "Summary / notes" }],
  rows_total: 2, counts: { pending: 2 }, created_by_name: "Ravi Recruiter", created_at: "2026-12-01T05:00:00Z",
  finished_at: null,
};
const ROW = (n: number, data: Record<string, string> | null, extra: Record<string, unknown> = {}) => ({
  id: `row${n}`, row_number: n, data, file_id: null, outcome: null, message: null, candidate_id: null,
  candidate_code: null, candidate_name: null, added_to_pipeline: false, ...extra,
});

describe("navigation", () => {
  it("shows imports to recruiters and platform settings to admins", () => {
    const labels = (me: typeof ME) => visibleNav(me).flatMap((s) => s.items.map((i) => i.label));
    expect(labels(RECRUITER)).toContain("Imports");
    expect(labels(RECRUITER)).not.toContain("Sourcing platforms");
    expect(labels(ADMIN)).toContain("Sourcing platforms");
  });
});

describe("spreadsheet import", () => {
  it("needs the entitlement confirmation, then imports in chunks and shows results", async () => {
    let status = "pending";
    const calls = mockApi((method, path) => {
      if (path === "/auth/me") return { status: 200, body: RECRUITER };
      if (method === "GET" && path === "/imports/b1") return { status: 200, body: { ...BATCH, status } };
      if (method === "GET" && path.startsWith("/imports/b1/rows")) {
        return { status: 200, body: status === "pending"
          ? [ROW(2, { "Candidate Name": "Asha Rao", "Email ID": "asha@example.com", Remarks: "" })]
          : [ROW(2, null, { outcome: "created", candidate_id: "c1", candidate_code: "CAN-000001", candidate_name: "Asha Rao",
              message: "Created CAN-000001", added_to_pipeline: true }),
             ROW(3, null, { outcome: "rejected", message: "No name. Add the name and import this person by hand." })] };
      }
      if (method === "POST" && path === "/imports/b1/confirm") {
        status = "processing";
        return { status: 200, body: { ...BATCH, status, add_to_pipeline: true } };
      }
      if (method === "POST" && path === "/imports/b1/process") {
        status = "done";
        return { status: 200, body: { ...BATCH, status, counts: { created: 1, rejected: 1 } } };
      }
      return { status: 404 };
    });
    const user = userEvent.setup();
    renderAt("/imports/b1");

    expect(await screen.findByText("Match the columns")).toBeInTheDocument();
    expect(screen.getByText("asha@example.com")).toBeInTheDocument();  // example value for the column
    const start = screen.getByRole("button", { name: "Start import" });
    expect(start).toBeDisabled();
    await user.click(screen.getByRole("checkbox", { name: /I confirm LeadIC may use this data/ }));
    expect(screen.getByRole("switch", { name: /add everyone to the pipeline/i })).toBeChecked();
    await user.click(start);

    expect(await screen.findByText(/Asha Rao \(CAN-000001\)/)).toBeInTheDocument();
    expect(screen.getByText("Added to pipeline")).toBeInTheDocument();
    expect(screen.getByText(/No name/)).toBeInTheDocument();
    const confirm = calls.find((c) => c.path === "/imports/b1/confirm");
    expect(confirm?.body).toEqual({ mapping: BATCH.mapping, entitled: true, add_to_pipeline: true });
    await waitFor(() => expect(calls.filter((c) => c.path === "/imports/b1/process")).toHaveLength(1));
  });

  it("asks for a name column before importing", async () => {
    mockApi((_, path) => {
      if (path === "/auth/me") return { status: 200, body: RECRUITER };
      if (path === "/imports/b1") return { status: 200, body: { ...BATCH, mapping: { ...BATCH.mapping, "Candidate Name": "ignore" } } };
      if (path.startsWith("/imports/b1/rows")) return { status: 200, body: [] };
      return { status: 404 };
    });
    const user = userEvent.setup();
    renderAt("/imports/b1");
    await user.click(await screen.findByRole("checkbox", { name: /I confirm/ }));
    expect(screen.getByRole("button", { name: "Start import" })).toBeDisabled();
  });
});

describe("sourcing platforms", () => {
  it("offers live mode only where a connector exists", async () => {
    mockApi((_, path) => {
      if (path === "/auth/me") return { status: 200, body: ADMIN };
      if (path === "/admin/integrations") {
        return { status: 200, body: [{ key: "linkedin", label: "LinkedIn Recruiter", mode: "assisted", live_available: false,
          live_status: "LinkedIn integrations are for approved partners only.", file_hint: "Resumes", mock_allowed: false }] };
      }
      return { status: 404 };
    });
    renderAt("/admin/integrations");
    expect(await screen.findByText("LinkedIn integrations are for approved partners only.")).toBeInTheDocument();
    expect(screen.getByText("Not available")).toBeInTheDocument();
    expect(screen.getByLabelText("Mode for LinkedIn Recruiter", { selector: "input:not([type=hidden])" })).toHaveValue("Assisted");
  });
});
