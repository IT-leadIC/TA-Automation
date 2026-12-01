import {
  Alert, Anchor, Button, Card, Grid, Group, NumberInput, Select, Skeleton, Stack, TagsInput, Text, Textarea,
  TextInput, Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconAlertCircle, IconArrowLeft } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { ApiError, api, type Schemas } from "../../api/client";
import { AISuggestButton, SkillChips, type SuggestionRow } from "../../components/AISuggestions";
import { keys, type Requirement, useClientOptions, useDomains } from "../../api/queries";
import { can, useMe } from "../../auth/session";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { EMPLOYMENT, num, options, PRIORITY, WORK_MODE } from "../../lib/labels";
import { SkillPicker, type SkillRow } from "./SkillPicker";

type Form = {
  title: string;
  client_id: string | null;
  priority: string;
  domain_id: string | null;
  subdomain_id: string | null;
  exp_min: number | null;
  exp_max: number | null;
  ctc_min_lakh: number | null; // entered in lakhs, stored in rupees
  ctc_max_lakh: number | null;
  locations: string[];
  work_mode: string;
  employment_type: string;
  vacancies: number;
  notice_max_days: number | null;
  education: string;
  deadline: string;
  sourcing_target: number | null;
  jd_text: string;
  internal_notes: string;
  skills: SkillRow[];
};

const LAKH = 100_000;

function emptyForm(clientId: string | null): Form {
  return {
    title: "", client_id: clientId, priority: "medium", domain_id: null, subdomain_id: null, exp_min: null,
    exp_max: null, ctc_min_lakh: null, ctc_max_lakh: null, locations: [], work_mode: "onsite",
    employment_type: "full_time", vacancies: 1, notice_max_days: null, education: "", deadline: "",
    sourcing_target: null, jd_text: "", internal_notes: "", skills: [],
  };
}

function fromRequirement(r: Requirement): Form {
  const lakh = (v: string | null) => (num(v) === null ? null : num(v)! / LAKH);
  return {
    title: r.title, client_id: r.client_id, priority: r.priority, domain_id: r.domain_id, subdomain_id: r.subdomain_id,
    exp_min: num(r.exp_min), exp_max: num(r.exp_max), ctc_min_lakh: lakh(r.ctc_min), ctc_max_lakh: lakh(r.ctc_max),
    locations: r.locations, work_mode: r.work_mode, employment_type: r.employment_type, vacancies: r.vacancies,
    notice_max_days: r.notice_max_days, education: r.education ?? "", deadline: r.deadline ?? "",
    sourcing_target: r.sourcing_target, jd_text: r.jd_text ?? "", internal_notes: r.internal_notes ?? "",
    skills: r.skills.map((s) => ({ skill_id: s.skill_id, name: s.name, category: s.category,
      importance: s.importance as SkillRow["importance"], min_years: num(s.min_years) })),
  };
}

function toBody(f: Form) {
  const rupees = (lakh: number | null) => (lakh === null ? null : Math.round(lakh * LAKH));
  return {
    title: f.title, client_id: f.client_id, priority: f.priority, domain_id: f.domain_id, subdomain_id: f.subdomain_id,
    exp_min: f.exp_min, exp_max: f.exp_max, ctc_min: rupees(f.ctc_min_lakh), ctc_max: rupees(f.ctc_max_lakh),
    locations: f.locations, work_mode: f.work_mode, employment_type: f.employment_type, vacancies: f.vacancies,
    notice_max_days: f.notice_max_days, education: f.education || null, deadline: f.deadline || null,
    sourcing_target: f.sourcing_target, jd_text: f.jd_text || null, internal_notes: f.internal_notes || null,
    skills: f.skills.map(({ skill_id, importance, min_years }) => ({ skill_id, importance, min_years })),
  };
}

const numberOrNull = (v: string | number) => (v === "" ? null : Number(v));

function FormBody({ initial, existing }: { initial: Form; existing?: Requirement }) {
  const { data: me } = useMe();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [form, setForm] = useState<Form>(initial);
  const [error, setError] = useState<ApiError | Error | null>(null);
  const domains = useDomains();
  const clients = useClientOptions();
  const set = <K extends keyof Form>(key: K, value: Form[K]) => setForm((f) => ({ ...f, [key]: value }));

  const subdomains = domains.data?.find((d) => d.id === form.domain_id)?.subdomains ?? [];
  const clientOptions = (clients.data ?? []).map((c) => ({ value: c.id, label: c.name }));
  if (existing && !clientOptions.some((o) => o.value === existing.client_id)) {
    clientOptions.push({ value: existing.client_id, label: existing.client_name });
  }

  const save = useMutation({
    mutationFn: () =>
      existing
        ? api<Requirement>("PATCH", `/requirements/${existing.id}`, { ...toBody(form), version: existing.version })
        : api<Requirement>("POST", "/requirements", toBody(form)),
    onSuccess: async (saved) => {
      await qc.invalidateQueries({ queryKey: ["requirements"] });
      notifications.show({ color: "teal", message: existing ? "Requirement saved." : `Draft ${saved.code} created.` });
      navigate(`/requirements/${saved.id}`);
    },
    onError: (err) => setError(err),
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    save.mutate();
  }

  const conflict = error instanceof ApiError && error.code === "edit_conflict";

  return (
    <form onSubmit={submit}>
      <Stack gap="lg">
        {error && (
          <Alert color={conflict ? "orange" : "red"} icon={<IconAlertCircle size={18} />} role="alert"
            title={conflict ? "Changed by someone else" : undefined}>
            {errorMessage(error)}
            {error instanceof ApiError && error.problems.length > 0 && (
              <ul style={{ margin: "4px 0 0" }}>{error.problems.map((p) => <li key={p}>{p}</li>)}</ul>
            )}
            {conflict && existing && (
              <Button size="xs" mt="sm" variant="light" component={Link} to={`/requirements/${existing.id}`}>
                Open the latest version (your edits here will be lost)
              </Button>
            )}
          </Alert>
        )}

        {existing && (
          <Group justify="space-between" wrap="wrap">
            <Text size="sm" c="dimmed">
              Read the saved job description and suggest the fields below. You choose what to keep.
            </Text>
            <AISuggestButton<Schemas["JdSuggestionOut"]>
              label="Suggest from JD"
              path={`/requirements/${existing.id}/ai/parse-jd`}
              disabledReason={existing.jd_text ? undefined : "Save a job description (or upload the JD) first"}
              rows={(s) => jdRows(s, form, domains.data ?? [])}
              onApply={(s, keep) => setForm((f) => applyJd(f, s, keep))} />
          </Group>
        )}

        <Card withBorder padding="lg">
          <Title order={2} size="h5" mb="md">Role</Title>
          <Grid>
            <Grid.Col span={{ base: 12, md: 8 }}>
              <TextInput label="Job title" placeholder="e.g. Senior Physical Design Engineer" value={form.title}
                onChange={(e) => set("title", e.currentTarget.value)} required data-autofocus />
            </Grid.Col>
            <Grid.Col span={{ base: 12, md: 4 }}>
              <Select label="Client" data={clientOptions} value={form.client_id} searchable required
                onChange={(v) => set("client_id", v)} nothingFoundMessage="No active client with that name" />
            </Grid.Col>
            <Grid.Col span={{ base: 12, md: 4 }}>
              <Select label="VLSI domain" data={(domains.data ?? []).map((d) => ({ value: d.id, label: d.name }))}
                value={form.domain_id} searchable clearable
                onChange={(v) => setForm((f) => ({ ...f, domain_id: v, subdomain_id: null }))} />
            </Grid.Col>
            <Grid.Col span={{ base: 12, md: 4 }}>
              <Select label="Subdomain" data={subdomains.map((s) => ({ value: s.id, label: s.name }))}
                value={form.subdomain_id} onChange={(v) => set("subdomain_id", v)} clearable searchable
                disabled={!form.domain_id} placeholder={form.domain_id ? "Optional" : "Choose a domain first"} />
            </Grid.Col>
            <Grid.Col span={{ base: 6, md: 2 }}>
              <Select label="Priority" data={options(PRIORITY)} value={form.priority} allowDeselect={false}
                onChange={(v) => set("priority", v ?? "medium")} />
            </Grid.Col>
            <Grid.Col span={{ base: 6, md: 2 }}>
              <NumberInput label="Openings" min={1} max={500} value={form.vacancies} allowDecimal={false}
                onChange={(v) => set("vacancies", Number(v) || 1)} />
            </Grid.Col>
          </Grid>
        </Card>

        <Card withBorder padding="lg">
          <Title order={2} size="h5" mb="md">Candidate profile</Title>
          <Grid>
            <Grid.Col span={{ base: 6, md: 3 }}>
              <NumberInput label="Experience from (years)" min={0} max={50} decimalScale={1} value={form.exp_min ?? ""}
                onChange={(v) => set("exp_min", numberOrNull(v))} />
            </Grid.Col>
            <Grid.Col span={{ base: 6, md: 3 }}>
              <NumberInput label="to (years)" min={0} max={50} decimalScale={1} value={form.exp_max ?? ""}
                onChange={(v) => set("exp_max", numberOrNull(v))} />
            </Grid.Col>
            <Grid.Col span={{ base: 6, md: 3 }}>
              <NumberInput label="CTC from (₹ lakh / year)" min={0} max={1000} decimalScale={2}
                value={form.ctc_min_lakh ?? ""} onChange={(v) => set("ctc_min_lakh", numberOrNull(v))} />
            </Grid.Col>
            <Grid.Col span={{ base: 6, md: 3 }}>
              <NumberInput label="to (₹ lakh / year)" min={0} max={1000} decimalScale={2}
                value={form.ctc_max_lakh ?? ""} onChange={(v) => set("ctc_max_lakh", numberOrNull(v))} />
            </Grid.Col>
            <Grid.Col span={{ base: 12, md: 6 }}>
              <TagsInput label="Locations" placeholder="Type a city and press Enter" value={form.locations}
                onChange={(v) => set("locations", v)} maxTags={15}
                data={["Bengaluru", "Hyderabad", "Chennai", "Pune", "Noida", "Ahmedabad", "Kochi"]} />
            </Grid.Col>
            <Grid.Col span={{ base: 6, md: 3 }}>
              <Select label="Work mode" data={options(WORK_MODE)} value={form.work_mode} allowDeselect={false}
                onChange={(v) => set("work_mode", v ?? "onsite")} />
            </Grid.Col>
            <Grid.Col span={{ base: 6, md: 3 }}>
              <Select label="Employment" data={options(EMPLOYMENT)} value={form.employment_type} allowDeselect={false}
                onChange={(v) => set("employment_type", v ?? "full_time")} />
            </Grid.Col>
            <Grid.Col span={{ base: 6, md: 3 }}>
              <NumberInput label="Max. notice period (days)" min={0} max={365} allowDecimal={false}
                value={form.notice_max_days ?? ""} onChange={(v) => set("notice_max_days", numberOrNull(v))} />
            </Grid.Col>
            <Grid.Col span={{ base: 12, md: 9 }}>
              <TextInput label="Education" placeholder="e.g. B.E./B.Tech or M.Tech in ECE / EEE" value={form.education}
                onChange={(e) => set("education", e.currentTarget.value)} />
            </Grid.Col>
            <Grid.Col span={12}>
              <SkillPicker value={form.skills} onChange={(v) => set("skills", v)}
                canAddSkills={can(me, "requirement.manage")} />
            </Grid.Col>
          </Grid>
        </Card>

        <Card withBorder padding="lg">
          <Title order={2} size="h5" mb="md">Plan and description</Title>
          <Grid>
            <Grid.Col span={{ base: 6, md: 3 }}>
              <TextInput label="Deadline" type="date" value={form.deadline}
                onChange={(e) => set("deadline", e.currentTarget.value)} />
            </Grid.Col>
            <Grid.Col span={{ base: 6, md: 3 }}>
              <NumberInput label="Sourcing target (profiles)" min={0} max={10000} allowDecimal={false}
                value={form.sourcing_target ?? ""} onChange={(v) => set("sourcing_target", numberOrNull(v))} />
            </Grid.Col>
            <Grid.Col span={12}>
              <Textarea label="Job description" description="Paste it here, or upload the JD file on the requirement page after saving."
                autosize minRows={6} maxRows={20} value={form.jd_text} onChange={(e) => set("jd_text", e.currentTarget.value)} />
            </Grid.Col>
            <Grid.Col span={12}>
              <Textarea label="Internal notes" description="Visible to LeadIC staff only, never shared with candidates or the client."
                autosize minRows={2} maxRows={8} value={form.internal_notes}
                onChange={(e) => set("internal_notes", e.currentTarget.value)} />
            </Grid.Col>
          </Grid>
        </Card>

        <Group justify="flex-end">
          <Button variant="default" component={Link} to={existing ? `/requirements/${existing.id}` : "/requirements"}>
            Cancel
          </Button>
          <Button type="submit" loading={save.isPending} disabled={form.title.trim().length < 3 || !form.client_id}>
            {existing ? "Save changes" : "Save as draft"}
          </Button>
        </Group>
      </Stack>
    </form>
  );
}

export function RequirementFormPage() {
  const { requirementId } = useParams();
  const [params] = useSearchParams();
  const existing = useQuery({
    queryKey: keys.requirement(requirementId ?? ""),
    queryFn: () => api<Requirement>("GET", `/requirements/${requirementId}`),
    enabled: !!requirementId,
  });

  const header = (
    <>
      <Anchor component={Link} to={requirementId ? `/requirements/${requirementId}` : "/requirements"} size="sm" c="dimmed">
        <Group gap={4}><IconArrowLeft size={14} /> {requirementId ? "Back to requirement" : "Requirements"}</Group>
      </Anchor>
      <Title order={1} size="h2" my="md">
        {requirementId ? `Edit ${existing.data?.code ?? "requirement"}` : "New requirement"}
      </Title>
      {!requirementId && (
        <Text c="dimmed" mb="lg" mt={-8}>It is saved as a draft. You activate it once recruiters are assigned.</Text>
      )}
    </>
  );

  if (!requirementId) {
    return <>{header}<FormBody initial={emptyForm(params.get("client"))} /></>;
  }
  if (existing.isPending) return <>{header}<Skeleton h={400} /></>;
  if (existing.error) return <ErrorState error={existing.error} onRetry={() => void existing.refetch()} />;
  return (
    <>
      {header}
      <FormBody key={existing.data.version} initial={fromRequirement(existing.data)} existing={existing.data} />
    </>
  );
}

// --- AI suggestions from the JD ------------------------------------------------------------------
type JdSuggestion = Schemas["JdSuggestionOut"];

function jdRows(s: JdSuggestion, f: Form, domains: { id: string; name: string; subdomains: { id: string; name: string }[] }[]): SuggestionRow[] {
  const e = s.extraction;
  const rows: SuggestionRow[] = [];
  const domainName = (id: string | null) =>
    domains.flatMap((d) => [d, ...d.subdomains]).find((d) => d.id === id)?.name;
  if (e.title) rows.push({ key: "title", label: "Job title", value: e.title, current: f.title });
  if (e.exp_min_years !== null || e.exp_max_years !== null) {
    rows.push({ key: "exp", label: "Experience", value: `${e.exp_min_years ?? "?"}–${e.exp_max_years ?? "?"} yrs`,
      current: f.exp_min !== null ? `${f.exp_min}–${f.exp_max ?? "?"} yrs` : undefined });
  }
  if (e.ctc_min_lakh !== null || e.ctc_max_lakh !== null) {
    rows.push({ key: "ctc", label: "CTC (₹ lakh)", value: `${e.ctc_min_lakh ?? "?"}–${e.ctc_max_lakh ?? "?"}`,
      current: f.ctc_min_lakh !== null ? `${f.ctc_min_lakh}–${f.ctc_max_lakh ?? "?"}` : undefined });
  }
  if (e.locations.length) rows.push({ key: "locations", label: "Locations", value: e.locations.join(", "), current: f.locations.join(", ") });
  if (e.work_mode) rows.push({ key: "work_mode", label: "Work mode", value: WORK_MODE[e.work_mode], current: WORK_MODE[f.work_mode] });
  if (e.education) rows.push({ key: "education", label: "Education", value: e.education, current: f.education });
  if (e.notice_max_days !== null) rows.push({ key: "notice", label: "Max. notice (days)", value: e.notice_max_days, current: f.notice_max_days });
  if (s.domain_id) {
    rows.push({ key: "domain", label: "VLSI domain", value: [domainName(s.domain_id), domainName(s.subdomain_id)].filter(Boolean).join(" · "),
      current: domainName(f.domain_id) });
  }
  if (s.skills.length) {
    rows.push({ key: "skills", label: "Skills (added to the list)", value: <SkillChips items={s.skills} />,
      current: f.skills.length ? `${f.skills.length} already listed` : undefined });
  }
  if (s.unknown_skills.length) {
    rows.push({ key: "unknown", label: "Not in the skill list", value: s.unknown_skills.join(", "),
      current: "A manager can add them with 'New skill'" });
  }
  return rows;
}

function applyJd(f: Form, s: JdSuggestion, keep: Set<string>): Form {
  const e = s.extraction;
  const next = { ...f };
  if (keep.has("title") && e.title) next.title = e.title;
  if (keep.has("exp")) { next.exp_min = e.exp_min_years; next.exp_max = e.exp_max_years; }
  if (keep.has("ctc")) { next.ctc_min_lakh = e.ctc_min_lakh; next.ctc_max_lakh = e.ctc_max_lakh; }
  if (keep.has("locations")) next.locations = Array.from(new Set([...f.locations, ...e.locations]));
  if (keep.has("work_mode") && e.work_mode) next.work_mode = e.work_mode;
  if (keep.has("education") && e.education) next.education = e.education;
  if (keep.has("notice")) next.notice_max_days = e.notice_max_days;
  if (keep.has("domain") && s.domain_id) { next.domain_id = s.domain_id; next.subdomain_id = s.subdomain_id; }
  if (keep.has("skills")) {
    const have = new Set(f.skills.map((x) => x.skill_id));
    next.skills = [...f.skills, ...s.skills.filter((x) => !have.has(x.skill_id)).map((x) => ({
      skill_id: x.skill_id, name: x.name, category: x.category,
      importance: (x.importance === "preferred" ? "preferred" : "mandatory") as SkillRow["importance"],
      min_years: x.years }))];
  }
  return next;
}
