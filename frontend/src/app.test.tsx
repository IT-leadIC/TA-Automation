import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { ApiError, api } from "./api/client";
import { visibleNav } from "./layout/navigation";
import { readAndClearToken } from "./pages/auth/SetPasswordPage";
import { ME, mockApi, problem, renderAt } from "./test/render";

describe("api client", () => {
  it("fetches a CSRF token and sends it on state-changing requests", async () => {
    const calls = mockApi(() => ({ status: 204 }));
    await api("POST", "/auth/logout");
    const post = calls.find((c) => c.method === "POST");
    expect(calls[0]?.path).toBe("/auth/csrf");
    expect(post?.headers["X-CSRF-Token"]).toBe("test.token");
  });

  it("raises problem+json errors as ApiError with the user message", async () => {
    mockApi(() => problem(422, "weak_password", "Password does not meet the policy", {
      detail: "Use at least 12 characters.", problems: ["Use at least 12 characters."],
    }));
    const error = await api("POST", "/auth/password/reset", {}).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).problems).toEqual(["Use at least 12 characters."]);
    expect((error as ApiError).userMessage).toBe("Use at least 12 characters.");
  });
});

describe("navigation", () => {
  it("shows administration only to users with the permissions", () => {
    const recruiter = visibleNav({ ...ME });
    expect(recruiter.map((s) => s.label)).toEqual(["Overview", "Recruitment"]);
    const admin = visibleNav({ ...ME, permissions: ["user.view", "audit.view"] });
    expect(admin.flatMap((s) => s.items.map((i) => i.label))).toContain("Audit log");
  });

  it("hides permissioned items during a half-finished sign-in", () => {
    const pending = visibleNav({ ...ME, stage: "mfa_pending", permissions: ["user.view"] });
    expect(pending.flatMap((s) => s.items.map((i) => i.label))).not.toContain("Users");
  });
});

describe("sign-in flow", () => {
  it("redirects an anonymous visitor to the sign-in page", async () => {
    mockApi(() => problem(401, "not_authenticated", "Sign-in required"));
    const { router } = renderAt("/admin/users");
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });

  it("shows the server's generic message on a failed sign-in and clears the password", async () => {
    mockApi((method, path) => {
      if (path === "/auth/me") return problem(401, "not_authenticated", "Sign-in required");
      if (method === "POST" && path === "/auth/login") {
        return problem(401, "invalid_credentials", "Email or password is incorrect, or the account is temporarily locked");
      }
      return { status: 404 };
    });
    renderAt("/login");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText(/work email/i), "asha.rao@leadic.example");
    await user.type(screen.getByLabelText(/^password/i), "Wrong-Password-1");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Email or password is incorrect");
    expect(screen.getByLabelText(/^password/i)).toHaveValue("");
  });

  it("sends an administrator without MFA to set it up", async () => {
    let signedIn = false;
    mockApi((method, path) => {
      if (path === "/auth/me") {
        return signedIn
          ? { status: 200, body: { ...ME, roles: ["admin"], stage: "mfa_enrol", permissions: [] } }
          : problem(401, "not_authenticated", "Sign-in required");
      }
      if (method === "POST" && path === "/auth/login") {
        signedIn = true;
        return { status: 200, body: { stage: "mfa_enrol" } };
      }
      return { status: 404 };
    });
    const { router } = renderAt("/login");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText(/work email/i), "admin@leadic.example");
    await user.type(screen.getByLabelText(/^password/i), "Tiger-Lantern-Sail-7");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/login/setup-mfa"));
    expect(await screen.findByText(/install an authenticator app/i)).toBeInTheDocument();
  });

  it("shows the dashboard and the user's name when signed in", async () => {
    mockApi((_, path) => (path === "/auth/me" ? { status: 200, body: ME } : { status: 404 }));
    renderAt("/");
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Asha");
    expect(screen.queryByRole("link", { name: "Users" })).not.toBeInTheDocument();
  });

  it("blocks an admin page for a recruiter even when opened directly", async () => {
    mockApi((_, path) => (path === "/auth/me" ? { status: 200, body: ME } : { status: 404 }));
    renderAt("/admin/audit");
    expect(await screen.findByText(/does not include access/i)).toBeInTheDocument();
  });
});

describe("set-password link", () => {
  it("reads the token from the fragment and removes it from the address bar", () => {
    window.history.replaceState(null, "", "/set-password#token=abcDEF123_-xyz");
    expect(readAndClearToken()).toBe("abcDEF123_-xyz");
    expect(window.location.hash).toBe("");
    expect(window.location.pathname).toBe("/set-password");
  });
});
