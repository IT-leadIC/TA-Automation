/** Display labels, colours and formatting for recruitment values (one place to change wording). */

export const STATUS: Record<string, { label: string; color: string }> = {
  draft: { label: "Draft", color: "gray" },
  active: { label: "Active", color: "teal" },
  on_hold: { label: "On hold", color: "yellow" },
  closed: { label: "Closed", color: "blue" },
  cancelled: { label: "Cancelled", color: "red" },
};

export const PRIORITY: Record<string, { label: string; color: string }> = {
  critical: { label: "Critical", color: "red" },
  high: { label: "High", color: "orange" },
  medium: { label: "Medium", color: "blue" },
  low: { label: "Low", color: "gray" },
};

export const WORK_MODE: Record<string, string> = { onsite: "On-site", hybrid: "Hybrid", remote: "Remote" };

export const EMPLOYMENT: Record<string, string> = {
  full_time: "Full-time",
  contract: "Contract",
  contract_to_hire: "Contract to hire",
};

export const SKILL_CATEGORY: Record<string, string> = {
  skill: "Skill",
  tool: "Tool",
  language: "Language",
  methodology: "Methodology",
  protocol: "Protocol / standard",
};

export const options = (map: Record<string, string | { label: string }>) =>
  Object.entries(map).map(([value, v]) => ({ value, label: typeof v === "string" ? v : v.label }));

/** API decimals arrive as strings ("4.0"); inputs accept numbers. */
export function num(value: string | number | null | undefined): number | null {
  if (value === null || value === undefined || value === "") return null;
  const n = typeof value === "number" ? value : Number(value);
  return Number.isFinite(n) ? n : null;
}

const trim = (n: number) => (Number.isInteger(n) ? String(n) : n.toFixed(1));

export function experienceRange(min: string | number | null, max: string | number | null): string {
  const lo = num(min);
  const hi = num(max);
  if (lo === null && hi === null) return "—";
  if (lo !== null && hi !== null) return `${trim(lo)}–${trim(hi)} yrs`;
  return lo !== null ? `${trim(lo)}+ yrs` : `up to ${trim(hi!)} yrs`;
}

/** Annual CTC in rupees, shown the Indian way: lakhs (L) or crores (Cr). */
export function inr(rupees: string | number | null): string {
  const n = num(rupees);
  if (n === null) return "—";
  if (n >= 1e7) return `₹${trim(n / 1e7)} Cr`;
  if (n >= 1e5) return `₹${trim(n / 1e5)} L`;
  return `₹${n.toLocaleString("en-IN")}`;
}

export function ctcRange(min: string | number | null, max: string | number | null): string {
  if (num(min) === null && num(max) === null) return "—";
  if (num(min) !== null && num(max) !== null) return `${inr(min)} – ${inr(max)}`;
  return num(min) !== null ? `from ${inr(min)}` : `up to ${inr(max)}`;
}

const DATE = new Intl.DateTimeFormat("en-IN", { day: "2-digit", month: "short", year: "numeric" });

/** Calendar dates (YYYY-MM-DD) are shown as written, without time-zone shifting. */
export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const [y, m, d] = iso.split("-").map(Number);
  return DATE.format(new Date(y!, (m ?? 1) - 1, d ?? 1));
}

/** Whole days from today (India) to a calendar date; negative when overdue. */
export function daysUntil(iso: string | null | undefined, now: Date = new Date()): number | null {
  if (!iso) return null;
  const todayIst = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(now);
  const toUtc = (s: string) => {
    const [y, m, d] = s.split("-").map(Number);
    return Date.UTC(y!, (m ?? 1) - 1, d ?? 1);
  };
  return Math.round((toUtc(iso) - toUtc(todayIst)) / 86_400_000);
}

export function fileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export const AVAILABILITY: Record<string, { label: string; color: string }> = {
  immediate: { label: "Immediate joiner", color: "teal" },
  serving_notice: { label: "Serving notice", color: "blue" },
  open: { label: "Open to offers", color: "cyan" },
  not_looking: { label: "Not looking", color: "gray" },
  unknown: { label: "Availability unknown", color: "gray" },
};

export const SOURCE: Record<string, string> = {
  naukri: "Naukri",
  linkedin: "LinkedIn",
  weekday: "Weekday",
  referral: "Employee referral",
  internal: "LeadIC database",
  direct: "Direct application",
  other: "Other",
};

/** Pipeline stage colours by category (stage names come from the server and can be renamed). */
export const STAGE_COLOR: Record<string, string> = {
  open: "gray",
  active: "blue",
  success: "teal",
  closed_negative: "red",
  closed_neutral: "orange",
};

export function noticeText(days: number | null | undefined): string {
  if (days === null || days === undefined) return "—";
  return days === 0 ? "Immediate" : `${days} days`;
}
