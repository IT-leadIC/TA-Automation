import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { visibleNav } from "./layout/navigation";
import { ME, mockApi, renderAt } from "./test/render";

const RECRUITER = { ...ME, permissions: ["candidate.view", "message.draft", "message.send"] };
const MANAGER = { ...ME, roles: ["manager"], permissions: ["candidate.view", "message.draft", "message.send", "message.approve"] };

const MESSAGE = {
  id: "m1", candidate_id: "c1", candidate_name: "Kiran Rao", candidate_code: "CAN-000007", requirement_id: null,
  requirement_title: null, channel: "email", direction: "outbound", purpose: "follow_up", status: "pending_approval",
  subject: "Following up", body: "Hi Kiran, still interested?", ai_drafted: true, to_address: "kiran@example.com",
  from_address: null, invite: null, opt_out: false, scheduled_for: null, sent_at: null, error: null, review_note: null,
  created_by_name: "Ravi Recruiter", approved_by_name: null, created_at: "2026-12-01T05:00:00Z",
};

describe("navigation", () => {
  it("shows messages to recruiters and templates to approvers", () => {
    const labels = (me: typeof ME) => visibleNav(me).flatMap((s) => s.items.map((i) => i.label));
    expect(labels(RECRUITER)).toContain("Messages");
    expect(labels(RECRUITER)).not.toContain("Message templates");
    expect(labels(MANAGER)).toContain("Message templates");
  });
});

describe("messages page", () => {
  it("lets a recruiter edit and resend a returned message", async () => {
    const calls = mockApi((method, path) => {
      if (path === "/auth/me") return { status: 200, body: RECRUITER };
      if (method === "GET" && path.startsWith("/communications")) {
        return { status: 200, body: [{ ...MESSAGE, status: "rejected", review_note: "Mention the location" }] };
      }
      if (method === "PATCH" && path === "/communications/m1") return { status: 200, body: MESSAGE };
      if (method === "POST" && path === "/communications/m1/send") return { status: 200, body: { ...MESSAGE, status: "sent" } };
      return { status: 404 };
    });
    const user = userEvent.setup();
    renderAt("/messages");
    expect(await screen.findByText("Returned: Mention the location")).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Approvals" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Edit and send" }));
    const body = await screen.findByLabelText("Message");
    await user.clear(body);
    await user.type(body, "Hi Kiran, the role is in Bengaluru.");
    await user.click(screen.getByRole("button", { name: "Save and send" }));
    await waitFor(() => expect(calls.some((c) => c.path === "/communications/m1/send")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ subject: "Following up", body: "Hi Kiran, the role is in Bengaluru." });
  });

  it("lets a manager approve messages waiting for approval", async () => {
    const calls = mockApi((method, path) => {
      if (path === "/auth/me") return { status: 200, body: MANAGER };
      if (path === "/communications/approvals") return { status: 200, body: [MESSAGE] };
      if (method === "GET" && path.startsWith("/communications")) return { status: 200, body: [] };
      if (method === "POST" && path === "/communications/m1/approve") return { status: 200, body: { ...MESSAGE, status: "sent" } };
      return { status: 404 };
    });
    const user = userEvent.setup();
    renderAt("/messages");
    await user.click(await screen.findByRole("tab", { name: "Approvals" }));
    expect(await screen.findByText("Hi Kiran, still interested?")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Approve and send" }));
    await waitFor(() => expect(calls.some((c) => c.path === "/communications/m1/approve")).toBe(true));
  });
});

describe("my mailbox", () => {
  it("connects a GoDaddy mailbox and tests it", async () => {
    let connected = false;
    const calls = mockApi((method, path) => {
      if (path === "/auth/me") return { status: 200, body: RECRUITER };
      if (method === "GET" && path === "/me/mailbox") {
        return { status: 200, body: { company_mailbox: true, mailbox: connected ? {
          email: ME.email, display_name: ME.full_name, smtp_host: "smtpout.secureserver.net", smtp_port: 465,
          smtp_security: "ssl", imap_host: "imap.secureserver.net", imap_port: 993, username: ME.email, status: "ok",
          last_error: null, verified_at: "2026-12-01T05:00:00Z", last_polled_at: null } : null } };
      }
      if (method === "PUT" && path === "/me/mailbox") return { status: 200, body: {} };
      if (method === "POST" && path === "/me/mailbox/verify") { connected = true; return { status: 200, body: { status: "ok" } }; }
      return { status: 404 };
    });
    const user = userEvent.setup();
    renderAt("/account");
    expect(await screen.findByText(/go from the company mailbox/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Connect my mailbox" }));
    expect(screen.getByLabelText("Sending server (SMTP)")).toHaveValue("smtpout.secureserver.net");
    await user.type(screen.getByLabelText("Password"), "app-password");
    await user.click(screen.getByRole("button", { name: "Save and test" }));
    expect(await screen.findByText("Connected")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "PUT")?.body).toMatchObject({ password: "app-password", smtp_port: 465 });
  });
});
