import { render } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { vi } from "vitest";
import { createQueryClient, Providers } from "../providers";
import { routes } from "../router";

type Handler = (method: string, path: string, body: unknown) => { status: number; body?: unknown };

/** Replace fetch with a handler keyed on method + API path (no network in unit tests). */
export function mockApi(handler: Handler) {
  const calls: { method: string; path: string; headers: Record<string, string>; body: unknown }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const path = url.replace(/^.*\/api\/v1/, "");
    const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(init.body as string) : undefined;
    calls.push({ method, path, headers: (init?.headers ?? {}) as Record<string, string>, body });
    if (path === "/auth/csrf") {
      document.cookie = "lr_csrf=test.token; path=/";
      return new Response(null, { status: 204 });
    }
    const res = handler(method, path, body);
    return new Response(res.body === undefined ? null : JSON.stringify(res.body), {
      status: res.status,
      headers: { "Content-Type": res.status >= 400 ? "application/problem+json" : "application/json" },
    });
  });
  return calls;
}

export function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const client = createQueryClient();
  const utils = render(
    <Providers client={client}>
      <RouterProvider router={router} />
    </Providers>,
  );
  return { ...utils, router };
}

export const ME = {
  id: "0192f0f0-0000-7000-8000-000000000001",
  email: "asha.rao@leadic.example",
  full_name: "Asha Rao",
  stage: "active",
  roles: ["recruiter"],
  permissions: ["candidate.view", "requirement.view_assigned"],
  must_change_password: false,
  mfa_enabled: false,
};

export const problem = (status: number, code: string, title: string, extra: object = {}) => ({
  status,
  body: { status, code, title, correlation_id: "abc123", ...extra },
});
