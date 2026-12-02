import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import type { Requirement } from "./api/queries";
import { SourcingCard } from "./pages/requirements/SourcingCard";
import { createQueryClient, Providers } from "./providers";
import { mockApi } from "./test/render";

const REQ = { id: "q1", version: 1 } as unknown as Requirement;
const SEARCH = {
  boolean: '("PrimeTime" OR "PT") AND STA', broad: "PrimeTime", keywords: ["PrimeTime"], filters: {},
  connectors: [
    { key: "naukri", label: "Naukri", mode: "file_import", file_hint: "Excel export" },
    { key: "linkedin", label: "LinkedIn", mode: "file_import", file_hint: "PDF resumes" },
  ],
};
const PLAN = {
  provider: "gemini", model: "gemini-3.5-flash-lite", created_at: "2026-12-02T05:00:00Z",
  strategy: {
    summary: "A senior STA engineer with hands-on PrimeTime sign-off experience.",
    title_variants: ["STA Engineer", "Timing Engineer"], must_have: ["PrimeTime", "STA"], nice_to_have: ["Tempus"],
    related_terms: ["PT"], exclude_terms: ["Intern"], target_companies: ["Semiconductor design services firms"],
    filters: [{ name: "Experience", value: "4–8 years" }],
    queries: [
      { platform: "naukri", query: 'naukri: "PrimeTime" AND "STA"', how_to_use: "Paste into Resdex keywords." },
      { platform: "linkedin", query: 'linkedin: PrimeTime AND ("STA" OR "Static Timing")', how_to_use: "Use the Keywords box." },
      { platform: "weekday", query: "PrimeTime AND STA", how_to_use: "Share with Weekday." },
    ],
    review_tips: ["Check PrimeTime appears in recent projects."],
  },
};

function renderCard() {
  return render(
    <Providers client={createQueryClient()}>
      <MemoryRouter><SourcingCard requirement={REQ} /></MemoryRouter>
    </Providers>,
  );
}

describe("AI sourcing assistant", () => {
  it("explains itself, then shows the plan with a search per platform", async () => {
    let saved: typeof PLAN | null = null;
    const calls = mockApi((method, path) => {
      if (path === "/requirements/q1/sourcing/search") return { status: 200, body: SEARCH };
      if (path === "/requirements/q1/sourcing/runs") return { status: 200, body: [] };
      if (path === "/requirements/q1/sourcing/assistant") {
        if (method === "POST") saved = PLAN;
        return { status: 200, body: saved };
      }
      return { status: 404 };
    });
    const user = userEvent.setup();
    renderCard();
    expect(await screen.findByText(/never candidates' details or the client's name/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Plan the search" }));

    expect(await screen.findByText(PLAN.strategy.summary)).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST" && c.path === "/requirements/q1/sourcing/assistant")).toBe(true);
    expect(screen.getByText(/Google Gemini/)).toBeInTheDocument();
    expect(screen.getByText("Tempus")).toBeInTheDocument();
    expect(screen.getByText(PLAN.strategy.queries[0]!.query)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open Naukri Resdex/ })).toHaveAttribute("href", "https://resdex.naukri.com/");
    expect(screen.getByRole("link", { name: /Import results/ })).toHaveAttribute("href", "/imports/new?requirement=q1&source=naukri");

    await user.click(screen.getByRole("tab", { name: "LinkedIn" }));
    expect(await screen.findByText(PLAN.strategy.queries[1]!.query)).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Weekday" })).not.toBeInTheDocument(); // switched off by the administrator
    expect(within(screen.getByText("When reviewing profiles").parentElement as HTMLElement)
      .getByText("Check PrimeTime appears in recent projects.")).toBeInTheDocument();
  });

  it("explains a failure in plain words", async () => {
    mockApi((method, path) => {
      if (path === "/requirements/q1/sourcing/search") return { status: 200, body: SEARCH };
      if (path === "/requirements/q1/sourcing/runs") return { status: 200, body: [] };
      if (path === "/requirements/q1/sourcing/assistant" && method === "GET") return { status: 200, body: null };
      return { status: 503, body: { status: 503, code: "ai_unavailable", title: "The AI service is busy right now. Try again in a few minutes." } };
    });
    const user = userEvent.setup();
    renderCard();
    await user.click(await screen.findByRole("button", { name: "Plan the search" }));
    await waitFor(() => expect(screen.getByText(/busy right now/)).toBeInTheDocument());
  });
});
