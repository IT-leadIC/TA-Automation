import {
  Alert, Anchor, Button, Card, FileButton, Grid, Group, List, NumberInput, Select, Skeleton, Stack, Switch, TagsInput,
  Text, Textarea, TextInput, Title,
} from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { IconAlertCircle, IconArrowLeft, IconFileCv, IconLock, IconUsers } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { ApiError, api, apiUpload, type Schemas } from "../../api/client";
import { type Candidate, candidateKeys, useDomains } from "../../api/queries";
import { AISuggestButton, SkillChips, type SuggestionRow } from "../../components/AISuggestions";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { AVAILABILITY, num, options, SOURCE } from "../../lib/labels";
import {
  CandidateSkillsEditor, type Education, EducationEditor, type Employment, EmploymentEditor, type SkillYears,
} from "./ProfileListEditors";

const LAKH = 100_000;

type Form = {
  full_name: string; primary_email: string; primary_phone: string; linkedin_url: string;
  current_location: string; preferred_locations: string[]; total_exp_years: number | null;
  relevant_exp_years: number | null; current_employer: string; current_title: string;
  domain_id: string | null; subdomain_id: string | null; current_ctc_lakh: number | null; expected_ctc_lakh: number | null;
  notice_days: number | null; availability: string; summary: string; do_not_contact: boolean;
  skills: SkillYears[]; employments: Employment[]; educations: Education[];
  source: string | null; external_id: string; external_url: string;
};

const EMPTY: Form = {
  full_name: "", primary_email: "", primary_phone: "", linkedin_url: "", current_location: "", preferred_locations: [],
  total_exp_years: null, relevant_exp_years: null, current_employer: "", current_title: "", domain_id: null,
  subdomain_id: null, current_ctc_lakh: null, expected_ctc_lakh: null, notice_days: null, availability: "unknown",
  summary: "", do_not_contact: false, skills: [], employments: [], educations: [], source: "naukri", external_id: "",
  external_url: "",
};

function fromCandidate(c: Candidate): Form {
  const lakh = (v: string | null) => (num(v) === null ? null : num(v)! / LAKH);
  return {
    ...EMPTY,
    full_name: c.full_name, primary_email: c.primary_email ?? "", primary_phone: c.primary_phone ?? "",
    linkedin_url: c.linkedin_url ?? "", current_location: c.current_location ?? "",
    preferred_locations: c.preferred_locations, total_exp_years: num(c.total_exp_years),
    relevant_exp_years: num(c.relevant_exp_years), current_employer: c.current_employer ?? "",
    current_title: c.current_title ?? "", domain_id: c.domain_id, subdomain_id: c.subdomain_id,
    current_ctc_lakh: lakh(c.current_ctc), expected_ctc_lakh: lakh(c.expected_ctc), notice_days: c.notice_days,
    availability: c.availability, summary: c.summary ?? "", do_not_contact: c.do_not_contact,
    skills: c.skills.map((s) => ({ skill_id: s.skill_id, name: s.name, category: s.category, years: num(s.years) })),
    employments: c.employments.map((e) => ({ employer: e.employer, title: e.title ?? "", start_date: e.start_date ?? "",
      end_date: e.end_date ?? "", summary: e.summary ?? "" })),
    educations: c.educations.map((e) => ({ degree: e.degree, specialisation: e.specialisation ?? "",
      institute: e.institute ?? "", grad_year: e.grad_year })),
    source: null,
  };
}

const orNull = (s: string) => (s.trim() ? s.trim() : null);
const rupees = (lakh: number | null) => (lakh === null ? null : Math.round(lakh * LAKH));

function toBody(f: Form, existing?: Candidate) {
  const body: Record<string, unknown> = {
    full_name: f.full_name, current_location: orNull(f.current_location), preferred_locations: f.preferred_locations,
    total_exp_years: f.total_exp_years, relevant_exp_years: f.relevant_exp_years,
    current_employer: orNull(f.current_employer), current_title: orNull(f.current_title), domain_id: f.domain_id,
    subdomain_id: f.subdomain_id, notice_days: f.notice_days, availability: f.availability, summary: orNull(f.summary),
    do_not_contact: f.do_not_contact,
    skills: f.skills.map((s) => ({ skill_id: s.skill_id, years: s.years })),
    employments: f.employments.filter((e) => e.employer.trim()).map((e) => ({
      employer: e.employer.trim(), title: orNull(e.title), start_date: e.start_date || null, end_date: e.end_date || null,
      summary: orNull(e.summary) })),
    educations: f.educations.filter((e) => e.degree.trim()).map((e) => ({
      degree: e.degree.trim(), specialisation: orNull(e.specialisation), institute: orNull(e.institute),
      grad_year: e.grad_year })),
  };
  // Never send masked values back: the server refuses changes to fields the user cannot see.
  if (!existing || existing.access.contact) {
    Object.assign(body, { primary_email: orNull(f.primary_email), primary_phone: orNull(f.primary_phone),
      linkedin_url: orNull(f.linkedin_url) });
  }
  if (!existing || existing.access.compensation) {
    Object.assign(body, { current_ctc: rupees(f.current_ctc_lakh), expected_ctc: rupees(f.expected_ctc_lakh) });
  }
  if (!existing && f.source) {
    body.source = { source: f.source, external_id: orNull(f.external_id), external_url: orNull(f.external_url) };
  }
  return body;
}

function useDuplicateCheck(f: Form, exclude?: string) {
  const [email] = useDebouncedValue(f.primary_email.trim(), 400);
  const [phone] = useDebouncedValue(f.primary_phone.trim(), 400);
  const [linkedin] = useDebouncedValue(f.linkedin_url.trim(), 400);
  const params = new URLSearchParams({ ...(email && { email }), ...(phone && { phone }), ...(linkedin && { linkedin }),
    ...(exclude && { exclude }) });
  return useQuery({
    queryKey: ["candidates", "duplicates", params.toString()],
    queryFn: () => api<Schemas["DuplicateOut"][]>("GET", `/candidates/check-duplicates?${params}`),
    enabled: !!(email || phone || linkedin),
    staleTime: 30_000,
  });
}

function FormBody({ existing }: { existing?: Candidate }) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const domains = useDomains();
  const [form, setForm] = useState<Form>(existing ? fromCandidate(existing) : EMPTY);
  const [resume, setResume] = useState<File | null>(null);
  const [excerpt, setExcerpt] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | Error | null>(null);
  const [allowPhone, setAllowPhone] = useState(false);
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setForm((f) => ({ ...f, [k]: v }));
  const dupes = useDuplicateCheck(form, existing?.id);
  const contactLocked = !!existing && !existing.access.contact;
  const ctcLocked = !!existing && !existing.access.compensation;
  const subdomains = domains.data?.find((d) => d.id === form.domain_id)?.subdomains ?? [];

  const preview = useMutation({
    mutationFn: (file: File) => apiUpload<Schemas["ResumePreviewOut"]>("/candidates/resume-preview", file),
    onSuccess: (res, file) => {
      setResume(file);
      setExcerpt(res.text_found ? res.text_excerpt : null);
      setForm((f) => ({
        ...f,
        primary_email: f.primary_email || res.suggestions.emails[0] || "",
        primary_phone: f.primary_phone || res.suggestions.phones[0] || "",
        linkedin_url: f.linkedin_url || (res.suggestions.linkedin_urls[0] ? `https://www.${res.suggestions.linkedin_urls[0]}` : ""),
      }));
      notifications.show({ color: "teal", message: res.text_found
        ? "Contact details found in the resume were filled in. Check them before saving."
        : "No text could be read from this file (it may be a scanned image). Fill the details in by hand." });
    },
    onError: (err) => notifications.show({ color: "red", title: "Resume not accepted", message: errorMessage(err) }),
  });

  const save = useMutation({
    mutationFn: async () => {
      const body = { ...toBody(form, existing), allow_phone_match: allowPhone };
      const saved = existing
        ? await api<Candidate>("PATCH", `/candidates/${existing.id}`, { ...body, version: existing.version })
        : await api<Candidate>("POST", "/candidates", body);
      if (!existing && resume) {
        try {
          await apiUpload(`/candidates/${saved.id}/resumes`, resume);
        } catch (err) {
          notifications.show({ color: "orange", title: "Candidate saved, resume not attached", message: errorMessage(err) });
        }
      }
      return saved;
    },
    onSuccess: async (saved) => {
      await qc.invalidateQueries({ queryKey: candidateKeys.all });
      notifications.show({ color: "teal", message: existing ? "Profile saved." : `${saved.code} added to the database.` });
      navigate(`/candidates/${saved.id}`);
    },
    onError: (err) => setError(err),
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    save.mutate();
  }

  const duplicate = error instanceof ApiError && error.code === "duplicate_candidate" ? error : null;
  const matches = (duplicate?.body.matches as Schemas["DuplicateOut"][] | undefined) ?? [];
  const phoneOnly = duplicate?.body.phone_only === true;

  return (
    <form onSubmit={submit}>
      <Stack gap="lg">
        {!existing && (
          <Card withBorder padding="lg" bg="var(--mantine-color-gray-0)">
            <Group justify="space-between" wrap="wrap">
              <Group gap="sm" wrap="nowrap">
                <IconFileCv size={28} />
                <div>
                  <Text fw={500}>Start from the resume</Text>
                  <Text size="sm" c="dimmed">
                    {resume ? `${resume.name} will be attached when you save.` : "PDF, Word (.docx) or text. Contact details are read from it to fill the form."}
                  </Text>
                </div>
              </Group>
              <FileButton onChange={(f) => f && preview.mutate(f)} accept=".pdf,.docx,.txt">
                {(props) => <Button {...props} variant="default" loading={preview.isPending}>{resume ? "Choose another" : "Upload resume"}</Button>}
              </FileButton>
            </Group>
            {excerpt && (
              <Text size="xs" c="dimmed" mt="sm" lineClamp={4} style={{ whiteSpace: "pre-wrap" }}>{excerpt}</Text>
            )}
          </Card>
        )}

        {(dupes.data?.length ?? 0) > 0 && (
          <Alert color="orange" icon={<IconUsers size={18} />} title="Possibly already in the database">
            <List size="sm">
              {dupes.data!.map((m) => (
                <List.Item key={`${m.candidate_id}-${m.kind}`}>
                  <Anchor component={Link} to={`/candidates/${m.candidate_id}`} target="_blank">{m.full_name} ({m.code})</Anchor>
                  {" "}has the same {m.kind}.
                </List.Item>
              ))}
            </List>
            <Text size="xs" mt={4}>Open the existing profile and update it instead of creating a second one.</Text>
          </Alert>
        )}

        {error && (
          <Alert color="red" icon={<IconAlertCircle size={18} />} role="alert">
            {errorMessage(error)}
            {matches.length > 0 && (
              <List size="sm" mt={4}>
                {matches.map((m) => (
                  <List.Item key={`${m.candidate_id}-${m.kind}`}>
                    <Anchor component={Link} to={`/candidates/${m.candidate_id}`}>{m.full_name} ({m.code})</Anchor>
                  </List.Item>
                ))}
              </List>
            )}
            {phoneOnly && (
              <Switch mt="sm" checked={allowPhone} onChange={(e) => setAllowPhone(e.currentTarget.checked)}
                label="This is a different person who shares the phone number. Save anyway." />
            )}
          </Alert>
        )}

        {existing && (
          <Group justify="space-between" wrap="wrap">
            <Text size="sm" c="dimmed">
              Read the current resume and suggest profile details. Contact details are removed before it is read.
            </Text>
            <AISuggestButton<Schemas["ResumeSuggestionOut"]>
              label="Suggest from resume"
              path={`/candidates/${existing.id}/ai/parse-resume`}
              rows={(s) => resumeRows(s, form, domains.data ?? [])}
              onApply={(s, keep) => setForm((f) => applyResume(f, s, keep))} />
          </Group>
        )}

        <Card withBorder padding="lg">
          <Title order={2} size="h5" mb="md">Contact</Title>
          {contactLocked && (
            <Alert color="gray" icon={<IconLock size={16} />} mb="md">
              Contact details are hidden from you for this candidate, so they cannot be edited here.
            </Alert>
          )}
          <Grid>
            <Grid.Col span={{ base: 12, md: 6 }}>
              <TextInput label="Full name" value={form.full_name} onChange={(e) => set("full_name", e.currentTarget.value)}
                required data-autofocus />
            </Grid.Col>
            <Grid.Col span={{ base: 12, md: 6 }}>
              <TextInput label="Email" type="email" value={form.primary_email} disabled={contactLocked}
                onChange={(e) => set("primary_email", e.currentTarget.value)} />
            </Grid.Col>
            <Grid.Col span={{ base: 12, md: 6 }}>
              <TextInput label="Mobile" placeholder="98765 43210" value={form.primary_phone} disabled={contactLocked}
                description="Indian numbers can be typed without +91." onChange={(e) => set("primary_phone", e.currentTarget.value)} />
            </Grid.Col>
            <Grid.Col span={{ base: 12, md: 6 }}>
              <TextInput label="LinkedIn profile" placeholder="https://www.linkedin.com/in/…" value={form.linkedin_url}
                disabled={contactLocked} onChange={(e) => set("linkedin_url", e.currentTarget.value)} />
            </Grid.Col>
          </Grid>
        </Card>

        <Card withBorder padding="lg">
          <Title order={2} size="h5" mb="md">Profile</Title>
          <Grid>
            <Grid.Col span={{ base: 12, md: 6 }}>
              <TextInput label="Current title" value={form.current_title} onChange={(e) => set("current_title", e.currentTarget.value)} />
            </Grid.Col>
            <Grid.Col span={{ base: 12, md: 6 }}>
              <TextInput label="Current employer" value={form.current_employer}
                onChange={(e) => set("current_employer", e.currentTarget.value)} />
            </Grid.Col>
            <Grid.Col span={{ base: 6, md: 3 }}>
              <NumberInput label="Total experience (yrs)" min={0} max={50} decimalScale={1} value={form.total_exp_years ?? ""}
                onChange={(v) => set("total_exp_years", v === "" ? null : Number(v))} />
            </Grid.Col>
            <Grid.Col span={{ base: 6, md: 3 }}>
              <NumberInput label="Relevant experience (yrs)" min={0} max={50} decimalScale={1} value={form.relevant_exp_years ?? ""}
                onChange={(v) => set("relevant_exp_years", v === "" ? null : Number(v))} />
            </Grid.Col>
            <Grid.Col span={{ base: 12, md: 3 }}>
              <Select label="VLSI domain" clearable searchable value={form.domain_id}
                data={(domains.data ?? []).map((d) => ({ value: d.id, label: d.name }))}
                onChange={(v) => setForm((f) => ({ ...f, domain_id: v, subdomain_id: null }))} />
            </Grid.Col>
            <Grid.Col span={{ base: 12, md: 3 }}>
              <Select label="Subdomain" clearable searchable disabled={!form.domain_id} value={form.subdomain_id}
                data={subdomains.map((s) => ({ value: s.id, label: s.name }))} onChange={(v) => set("subdomain_id", v)} />
            </Grid.Col>
            <Grid.Col span={12}>
              <CandidateSkillsEditor value={form.skills} onChange={(v) => set("skills", v)} />
            </Grid.Col>
            <Grid.Col span={12}>
              <Textarea label="Recruiter summary" description="Your assessment in a few lines (not shared with the candidate)."
                autosize minRows={2} maxRows={6} value={form.summary} onChange={(e) => set("summary", e.currentTarget.value)} />
            </Grid.Col>
          </Grid>
        </Card>

        <Card withBorder padding="lg">
          <Title order={2} size="h5" mb="md">Availability and compensation</Title>
          <Grid>
            <Grid.Col span={{ base: 12, md: 4 }}>
              <TextInput label="Current location" value={form.current_location}
                onChange={(e) => set("current_location", e.currentTarget.value)} />
            </Grid.Col>
            <Grid.Col span={{ base: 12, md: 8 }}>
              <TagsInput label="Preferred locations" value={form.preferred_locations} maxTags={10}
                data={["Bengaluru", "Hyderabad", "Chennai", "Pune", "Noida", "Ahmedabad", "Kochi"]}
                onChange={(v) => set("preferred_locations", v)} />
            </Grid.Col>
            <Grid.Col span={{ base: 6, md: 3 }}>
              <Select label="Availability" data={options(AVAILABILITY)} value={form.availability} allowDeselect={false}
                onChange={(v) => set("availability", v ?? "unknown")} />
            </Grid.Col>
            <Grid.Col span={{ base: 6, md: 3 }}>
              <NumberInput label="Notice period (days)" min={0} max={365} allowDecimal={false} value={form.notice_days ?? ""}
                onChange={(v) => set("notice_days", v === "" ? null : Number(v))} />
            </Grid.Col>
            <Grid.Col span={{ base: 6, md: 3 }}>
              <NumberInput label="Current CTC (₹ lakh)" min={0} max={1000} decimalScale={2} disabled={ctcLocked}
                value={form.current_ctc_lakh ?? ""} onChange={(v) => set("current_ctc_lakh", v === "" ? null : Number(v))} />
            </Grid.Col>
            <Grid.Col span={{ base: 6, md: 3 }}>
              <NumberInput label="Expected CTC (₹ lakh)" min={0} max={1000} decimalScale={2} disabled={ctcLocked}
                value={form.expected_ctc_lakh ?? ""} onChange={(v) => set("expected_ctc_lakh", v === "" ? null : Number(v))} />
            </Grid.Col>
            <Grid.Col span={12}>
              <Switch label="Do not contact (the candidate asked not to be approached)" checked={form.do_not_contact}
                onChange={(e) => set("do_not_contact", e.currentTarget.checked)} />
            </Grid.Col>
          </Grid>
        </Card>

        <Card withBorder padding="lg">
          <Title order={2} size="h5" mb="md">Employment history</Title>
          <EmploymentEditor value={form.employments} onChange={(v) => set("employments", v)} />
          <Title order={2} size="h5" mt="lg" mb="md">Education</Title>
          <EducationEditor value={form.educations} onChange={(v) => set("educations", v)} />
        </Card>

        {!existing && (
          <Card withBorder padding="lg">
            <Title order={2} size="h5" mb="md">Where did this candidate come from?</Title>
            <Grid>
              <Grid.Col span={{ base: 12, md: 4 }}>
                <Select label="Source" data={options(SOURCE)} value={form.source} onChange={(v) => set("source", v)} clearable />
              </Grid.Col>
              <Grid.Col span={{ base: 12, md: 4 }}>
                <TextInput label="Profile ID on that platform" value={form.external_id}
                  onChange={(e) => set("external_id", e.currentTarget.value)} />
              </Grid.Col>
              <Grid.Col span={{ base: 12, md: 4 }}>
                <TextInput label="Profile link" placeholder="https://" value={form.external_url}
                  onChange={(e) => set("external_url", e.currentTarget.value)} />
              </Grid.Col>
            </Grid>
          </Card>
        )}

        <Group justify="flex-end">
          <Button variant="default" component={Link} to={existing ? `/candidates/${existing.id}` : "/candidates"}>Cancel</Button>
          <Button type="submit" loading={save.isPending} disabled={form.full_name.trim().length < 2}>
            {existing ? "Save changes" : "Add candidate"}
          </Button>
        </Group>
      </Stack>
    </form>
  );
}

export function CandidateFormPage() {
  const { candidateId } = useParams();
  const existing = useQuery({
    queryKey: candidateKeys.detail(candidateId ?? ""),
    queryFn: () => api<Candidate>("GET", `/candidates/${candidateId}`),
    enabled: !!candidateId,
  });
  const back = candidateId ? `/candidates/${candidateId}` : "/candidates";
  const header = (
    <>
      <Anchor component={Link} to={back} size="sm" c="dimmed">
        <Group gap={4}><IconArrowLeft size={14} /> {candidateId ? "Back to profile" : "Candidates"}</Group>
      </Anchor>
      <Title order={1} size="h2" my="md">{candidateId ? `Edit ${existing.data?.full_name ?? "candidate"}` : "Add a candidate"}</Title>
    </>
  );
  if (!candidateId) return <>{header}<FormBody /></>;
  if (existing.isPending) return <>{header}<Skeleton h={400} /></>;
  if (existing.error) return <ErrorState error={existing.error} onRetry={() => void existing.refetch()} />;
  return <>{header}<FormBody key={existing.data.version} existing={existing.data} /></>;
}

// --- AI suggestions from the resume --------------------------------------------------------------
type ResumeSuggestion = Schemas["ResumeSuggestionOut"];
type DomainOption = { id: string; name: string; subdomains: { id: string; name: string }[] };

const monthToDate = (m: string | null) => (m && /^\d{4}-\d{2}$/.test(m) ? `${m}-01` : "");

function resumeRows(s: ResumeSuggestion, f: Form, domains: DomainOption[]): SuggestionRow[] {
  const e = s.extraction;
  const rows: SuggestionRow[] = [];
  const domainName = (id: string | null) => domains.flatMap((d) => [d, ...d.subdomains]).find((d) => d.id === id)?.name;
  if (e.current_title) rows.push({ key: "title", label: "Current title", value: e.current_title, current: f.current_title });
  if (e.current_employer) rows.push({ key: "employer", label: "Current employer", value: e.current_employer, current: f.current_employer });
  if (e.total_exp_years !== null || e.relevant_exp_years !== null) {
    rows.push({ key: "exp", label: "Experience (total / VLSI)", value: `${e.total_exp_years ?? "?"} / ${e.relevant_exp_years ?? "?"} yrs`,
      current: f.total_exp_years !== null ? `${f.total_exp_years} / ${f.relevant_exp_years ?? "?"} yrs` : undefined });
  }
  if (s.domain_id) {
    rows.push({ key: "domain", label: "VLSI domain", value: [domainName(s.domain_id), domainName(s.subdomain_id)].filter(Boolean).join(" · "),
      current: domainName(f.domain_id) });
  }
  if (e.notice_days !== null) rows.push({ key: "notice", label: "Notice (days)", value: e.notice_days, current: f.notice_days });
  if (s.skills.length) {
    rows.push({ key: "skills", label: "Skills (added or years updated)", value: <SkillChips items={s.skills} />,
      current: f.skills.length ? `${f.skills.length} already listed` : undefined });
  }
  if (e.employments.length) {
    rows.push({ key: "employments", label: "Employment history", current: f.employments.length ? `${f.employments.length} entries` : undefined,
      value: e.employments.map((x) => `${x.title ? `${x.title}, ` : ""}${x.employer} (${x.start ?? "?"} – ${x.end ?? "now"})`).join("; ") });
  }
  if (e.educations.length) {
    rows.push({ key: "educations", label: "Education", current: f.educations.length ? `${f.educations.length} entries` : undefined,
      value: e.educations.map((x) => [x.degree, x.specialisation, x.institute, x.grad_year].filter(Boolean).join(", ")).join("; ") });
  }
  if (e.summary) rows.push({ key: "summary", label: "Summary", value: e.summary, current: f.summary || undefined });
  if (s.unknown_skills.length) {
    rows.push({ key: "unknown", label: "Not in the skill list", value: s.unknown_skills.join(", "),
      current: "A manager can add them to the skill list" });
  }
  return rows;
}

function applyResume(f: Form, s: ResumeSuggestion, keep: Set<string>): Form {
  const e = s.extraction;
  const next = { ...f };
  if (keep.has("title") && e.current_title) next.current_title = e.current_title;
  if (keep.has("employer") && e.current_employer) next.current_employer = e.current_employer;
  if (keep.has("exp")) { next.total_exp_years = e.total_exp_years; next.relevant_exp_years = e.relevant_exp_years; }
  if (keep.has("domain") && s.domain_id) { next.domain_id = s.domain_id; next.subdomain_id = s.subdomain_id; }
  if (keep.has("notice")) next.notice_days = e.notice_days;
  if (keep.has("skills")) {
    const suggested = new Map(s.skills.map((x) => [x.skill_id, x]));
    const kept = f.skills.map((x) => ({ ...x, years: x.years ?? suggested.get(x.skill_id)?.years ?? null }));
    const have = new Set(f.skills.map((x) => x.skill_id));
    next.skills = [...kept, ...s.skills.filter((x) => !have.has(x.skill_id))
      .map((x) => ({ skill_id: x.skill_id, name: x.name, category: x.category, years: x.years }))];
  }
  if (keep.has("employments")) {
    next.employments = e.employments.map((x) => ({ employer: x.employer, title: x.title ?? "", start_date: monthToDate(x.start),
      end_date: monthToDate(x.end), summary: "" }));
  }
  if (keep.has("educations")) {
    next.educations = e.educations.map((x) => ({ degree: x.degree, specialisation: x.specialisation ?? "",
      institute: x.institute ?? "", grad_year: x.grad_year }));
  }
  if (keep.has("summary") && e.summary) next.summary = e.summary;
  return next;
}
