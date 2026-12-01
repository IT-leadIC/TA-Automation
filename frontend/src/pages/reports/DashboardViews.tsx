import { Anchor, Badge, Button, Card, Group, NumberInput, SimpleGrid, Skeleton, Stack, Table, Text, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api, type Schemas } from "../../api/client";
import { can, useMe } from "../../auth/session";
import { FunnelBars, MonthBars, StatTile, TargetBar } from "../../components/Charts";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { formatDateTime } from "../../lib/format";
import { formatDate } from "../../lib/labels";

type Funnel = Schemas["Funnel"];
type Progress = Schemas["RequirementProgress"];

export const STEPS: { key: keyof Funnel; label: string }[] = [
  { key: "added", label: "Added to pipeline" }, { key: "contacted", label: "Contacted" },
  { key: "screened", label: "Screened" }, { key: "shortlisted", label: "Shortlisted" },
  { key: "submitted", label: "Submitted to client" }, { key: "client_shortlisted", label: "Client shortlisted" },
  { key: "interviewed", label: "Interview scheduled" }, { key: "selected", label: "Selected" },
  { key: "offered", label: "Offer released" }, { key: "accepted", label: "Offer accepted" }, { key: "joined", label: "Joined" },
];

const funnelSteps = (f: Funnel) => STEPS.map((s) => ({ label: s.label, value: f[s.key] ?? 0 }));

function Section({ title, children, action }: { title: string; children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <Card withBorder padding="lg">
      <Group justify="space-between" mb="md"><Title order={2} size="h5">{title}</Title>{action}</Group>
      {children}
    </Card>
  );
}

function Loading<T>({ q, children }: { q: { isPending: boolean; error: unknown; data?: T; refetch: () => unknown }; children: (d: T) => React.ReactNode }) {
  if (q.isPending) return <Skeleton h={240} />;
  if (q.error || q.data === undefined) return <ErrorState error={q.error} onRetry={() => void q.refetch()} />;
  return <>{children(q.data)}</>;
}

export function RequirementTable({ rows, empty }: { rows: Progress[]; empty: string }) {
  if (rows.length === 0) return <Text size="sm" c="dimmed">{empty}</Text>;
  return (
    <Table.ScrollContainer minWidth={760}>
      <Table verticalSpacing="xs" striped>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Requirement</Table.Th><Table.Th ta="right">Sourced</Table.Th><Table.Th ta="right">Submitted</Table.Th>
            <Table.Th ta="right">Interviews</Table.Th><Table.Th ta="right">Offers</Table.Th><Table.Th ta="right">Joined</Table.Th>
            <Table.Th ta="right">Age</Table.Th><Table.Th>Deadline</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {rows.map((r) => (
            <Table.Tr key={r.id}>
              <Table.Td>
                <Anchor component={Link} to={`/requirements/${r.id}`} size="sm" fw={500}>{r.title}</Anchor>
                <Text size="xs" c="dimmed">{r.client} · {r.code} · {r.vacancies} {r.vacancies === 1 ? "vacancy" : "vacancies"}</Text>
              </Table.Td>
              <Table.Td ta="right">{r.sourced}{r.sourcing_target ? <Text span size="xs" c="dimmed"> / {r.sourcing_target}</Text> : null}</Table.Td>
              <Table.Td ta="right">{r.submitted}</Table.Td>
              <Table.Td ta="right">{r.interviewed}</Table.Td>
              <Table.Td ta="right">{r.offered}</Table.Td>
              <Table.Td ta="right">{r.joined}</Table.Td>
              <Table.Td ta="right">{r.age_days} d</Table.Td>
              <Table.Td>
                {r.deadline ? <Group gap={4}><Text size="sm">{formatDate(r.deadline)}</Text>{r.overdue && <Badge size="xs" color="red" variant="light">Overdue</Badge>}</Group> : "—"}
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
}

const PENDING: { key: keyof Schemas["Pending"]; label: string; to: string }[] = [
  { key: "feedback_missing", label: "Interviews without feedback", to: "/requirements?mine=1" },
  { key: "offers_unanswered", label: "Offers waiting for an answer", to: "/requirements?mine=1" },
  { key: "joining_overdue", label: "Joinings past their date", to: "/requirements?mine=1" },
  { key: "awaiting_approval", label: "Your requests awaiting approval", to: "/requirements?mine=1" },
  { key: "drafts", label: "Message drafts", to: "/messages" },
  { key: "returned_messages", label: "Messages returned to you", to: "/messages" },
  { key: "unread_notifications", label: "Unread notifications", to: "/notifications" },
];

export function RecruiterView() {
  const q = useQuery({ queryKey: ["dashboard", "me"], queryFn: () => api<Schemas["RecruiterDashboard"]>("GET", "/dashboard/me") });
  return (
    <Loading q={q}>
      {(d) => {
        const m = d.this_month;
        const pending = PENDING.filter((p) => d.pending[p.key] > 0);
        return (
          <Stack gap="lg">
            <SimpleGrid cols={{ base: 2, sm: 4 }}>
              <StatTile label="Sourced" value={m.sourced} hint="this month" />
              <StatTile label="Strong AI matches" value={m.matched} hint="score 75 or more" />
              <StatTile label="Shortlisted" value={m.shortlisted} />
              <StatTile label="Contacted" value={m.contacted} hint="candidates emailed or messaged" />
              <StatTile label="Interviews" value={m.interviews} hint="scheduled" />
              <StatTile label="Offers" value={m.offers} hint={`${m.accepted} accepted`} />
              <StatTile label="Joined" value={m.joined} />
              <StatTile label="Assigned requirements" value={d.requirements.length} />
            </SimpleGrid>
            <SimpleGrid cols={{ base: 1, md: 2 }}>
              <Section title="Targets">
                <Stack>{d.targets.map((t) => <TargetBar key={t.key} label={t.label} done={t.done} target={t.target} />)}</Stack>
              </Section>
              <Section title="Pending activities">
                {pending.length === 0 ? <Text size="sm" c="dimmed">Nothing is waiting for you.</Text> : (
                  <Stack gap="xs">
                    {pending.map((p) => (
                      <Group key={p.key} justify="space-between">
                        <Anchor component={Link} to={p.to} size="sm">{p.label}</Anchor>
                        <Badge variant="light">{d.pending[p.key]}</Badge>
                      </Group>
                    ))}
                  </Stack>
                )}
              </Section>
            </SimpleGrid>
            <Section title="My requirements" action={<Anchor component={Link} to="/requirements?mine=1" size="sm">View all</Anchor>}>
              <RequirementTable rows={d.requirements} empty="Nothing is assigned to you right now." />
            </Section>
          </Stack>
        );
      }}
    </Loading>
  );
}

function TargetsCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["report-targets"], queryFn: () => api<Schemas["TargetSettings"]>("GET", "/report-targets") });
  const [form, setForm] = useState<Schemas["Targets"] | null>(null);
  const value = form ?? q.data?.default;
  const save = useMutation({
    mutationFn: () => api("PUT", "/report-targets", { ...q.data, default: value }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["report-targets"] });
      await qc.invalidateQueries({ queryKey: ["dashboard"] });
      setForm(null);
      notifications.show({ color: "teal", message: "Targets saved." });
    },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  if (!value) return null;
  const field = (key: keyof Schemas["Targets"], label: string) => (
    <NumberInput label={label} min={0} value={value[key] ?? 0} onChange={(v) => setForm({ ...value, [key]: typeof v === "number" ? v : 0 })} />
  );
  return (
    <Section title="Recruiter targets" action={<Button size="xs" disabled={!form} loading={save.isPending} onClick={() => save.mutate()}>Save</Button>}>
      <Text size="sm" c="dimmed" mb="sm">The default for every recruiter. Each recruiter sees their progress on their dashboard.</Text>
      <SimpleGrid cols={{ base: 2, md: 4 }}>
        {field("daily_sourced", "Sourced per day")}
        {field("monthly_sourced", "Sourced per month")}
        {field("monthly_submissions", "Submissions per month")}
        {field("monthly_joins", "Joinings per month")}
      </SimpleGrid>
    </Section>
  );
}

export function ManagerView() {
  const { data: me } = useMe();
  const q = useQuery({ queryKey: ["dashboard", "manager"], queryFn: () => api<Schemas["ManagerDashboard"]>("GET", "/dashboard/manager") });
  return (
    <Loading q={q}>
      {(d) => (
        <Stack gap="lg">
          <SimpleGrid cols={{ base: 2, sm: 4 }}>
            <StatTile label="Active requirements" value={d.requirements.length} hint={`${d.requirements.filter((r) => r.overdue).length} past deadline`} />
            <StatTile label="Shortlisted" value={d.funnel_30d.shortlisted} hint="last 30 days" />
            <StatTile label="Client submissions" value={d.funnel_30d.submitted} hint="last 30 days" />
            <StatTile label="Joined" value={d.funnel_30d.joined} hint={`${d.funnel_30d.selected} selected · last 30 days`} />
          </SimpleGrid>
          <Section title="Requirement progress and ageing">
            <RequirementTable rows={d.requirements} empty="No active requirements." />
          </Section>
          <SimpleGrid cols={{ base: 1, md: 2 }}>
            <Section title="Hiring funnel, last 30 days"><FunnelBars steps={funnelSteps(d.funnel_30d)} /></Section>
            <Section title="Recruiter workload">
              <Table verticalSpacing="xs">
                <Table.Thead><Table.Tr><Table.Th>Recruiter</Table.Th><Table.Th ta="right">Requirements</Table.Th><Table.Th ta="right">Open candidates</Table.Th><Table.Th ta="right">Interviews (7 d)</Table.Th><Table.Th ta="right">Awaiting approval</Table.Th></Table.Tr></Table.Thead>
                <Table.Tbody>
                  {d.workload.map((w) => (
                    <Table.Tr key={w.id}>
                      <Table.Td>{w.recruiter}</Table.Td><Table.Td ta="right">{w.requirements}</Table.Td><Table.Td ta="right">{w.open_candidates}</Table.Td>
                      <Table.Td ta="right">{w.interviews_next_7d}</Table.Td><Table.Td ta="right">{w.awaiting_approval}</Table.Td>
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
            </Section>
          </SimpleGrid>
          <Section title="Recruiter KPIs, last 30 days" action={<Anchor component={Link} to="/reports?report=recruiters" size="sm">Full report</Anchor>}>
            <Table.ScrollContainer minWidth={700}>
              <Table verticalSpacing="xs" striped>
                <Table.Thead><Table.Tr><Table.Th>Recruiter</Table.Th>{STEPS.filter((s) => ["added", "contacted", "shortlisted", "submitted", "interviewed", "offered", "joined"].includes(s.key)).map((s) => <Table.Th key={s.key} ta="right">{s.label}</Table.Th>)}</Table.Tr></Table.Thead>
                <Table.Tbody>
                  {d.recruiter_kpis.map((k) => (
                    <Table.Tr key={k.id ?? "none"}>
                      <Table.Td>{k.recruiter}</Table.Td>
                      {(["added", "contacted", "shortlisted", "submitted", "interviewed", "offered", "joined"] as const).map((key) => <Table.Td key={key} ta="right">{k[key]}</Table.Td>)}
                    </Table.Tr>
                  ))}
                  {d.recruiter_kpis.length === 0 && <Table.Tr><Table.Td colSpan={8}><Text size="sm" c="dimmed">No pipeline activity in the last 30 days.</Text></Table.Td></Table.Tr>}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
          </Section>
          {can(me, "requirement.assign") && <TargetsCard />}
        </Stack>
      )}
    </Loading>
  );
}

const MODE: Record<string, string> = { disabled: "Off", mock: "Test data", file_import: "File import", assisted: "Assisted", live: "Live" };

export function AdminView() {
  const q = useQuery({ queryKey: ["dashboard", "admin"], queryFn: () => api<Schemas["AdminDashboard"]>("GET", "/dashboard/admin") });
  return (
    <Loading q={q}>
      {(d) => {
        const h = d.integration_health;
        const problems = h.mailboxes_failed + h.emails_failed_7d + h.notification_emails_failed_7d + h.ai_failures_7d
          + (h.backup_ok ? 0 : 1) + (h.restore_test_ok ? 0 : 1);
        return (
          <Stack gap="lg">
            <SimpleGrid cols={{ base: 2, sm: 4 }}>
              <StatTile label="Active users" value={d.totals.users} />
              <StatTile label="Active clients" value={d.totals.clients} />
              <StatTile label="Active requirements" value={d.totals.active_requirements} />
              <StatTile label="Candidates" value={d.totals.candidates.toLocaleString("en-IN")} />
            </SimpleGrid>
            <SimpleGrid cols={{ base: 1, md: 2 }}>
              <Section title="New candidate profiles per month"><MonthBars data={d.candidate_growth} unit="new profiles" /></Section>
              <Section title="Hires per month"><MonthBars data={d.hires_by_month} unit="joined" /></Section>
            </SimpleGrid>
            <SimpleGrid cols={{ base: 1, md: 2 }}>
              <Section title="Hiring funnel, last 30 days"><FunnelBars steps={funnelSteps(d.funnel_30d)} /></Section>
              <Section title="Integration health" action={<Badge color={problems ? "orange" : "teal"} variant="light">{problems ? "Needs attention" : "Healthy"}</Badge>}>
                <Stack gap={6}>
                  <Group justify="space-between">
                    <Text size="sm">Last backup</Text>
                    <Text size="sm" c={h.backup_ok ? undefined : "red"}>{h.last_backup_at ? formatDateTime(h.last_backup_at) : "None recorded"}{h.backup_ok ? "" : " · needs attention"}</Text>
                  </Group>
                  <Group justify="space-between">
                    <Text size="sm">Last restore test</Text>
                    <Text size="sm" c={h.restore_test_ok ? undefined : "red"}>{h.last_restore_test_at ? formatDateTime(h.last_restore_test_at) : "None recorded"}{h.last_restore_test_at && !h.restore_test_ok ? " · failed" : ""}</Text>
                  </Group>
                  <Group justify="space-between"><Text size="sm">Recruiter mailboxes</Text><Text size="sm">{h.mailboxes_ok} working · {h.mailboxes_failed} failing · {h.mailboxes_unverified} not checked</Text></Group>
                  <Group justify="space-between"><Text size="sm">Candidate emails failed (7 days)</Text><Text size="sm" fw={500}>{h.emails_failed_7d}</Text></Group>
                  <Group justify="space-between"><Text size="sm">Notification emails failed (7 days)</Text><Text size="sm" fw={500}>{h.notification_emails_failed_7d}</Text></Group>
                  <Group justify="space-between"><Text size="sm">AI requests (7 days)</Text><Text size="sm">{h.ai_calls_7d} · {h.ai_failures_7d} failed</Text></Group>
                  {h.connectors.map((c) => (
                    <Group key={c.key} justify="space-between"><Text size="sm" tt="capitalize">{c.key} sourcing</Text><Text size="sm">{MODE[c.mode] ?? c.mode}</Text></Group>
                  ))}
                </Stack>
              </Section>
            </SimpleGrid>
            <SimpleGrid cols={{ base: 1, md: 2 }}>
              <Section title="External sourcing, last 30 days" action={<Anchor component={Link} to="/reports?report=sources" size="sm">Source report</Anchor>}>
                {d.sourcing.length === 0 ? <Text size="sm" c="dimmed">No imports in the last 30 days.</Text> : (
                  <Table verticalSpacing="xs">
                    <Table.Thead><Table.Tr><Table.Th>Source</Table.Th><Table.Th ta="right">Imports</Table.Th><Table.Th ta="right">Rows</Table.Th><Table.Th ta="right">New</Table.Th><Table.Th ta="right">Existing</Table.Th><Table.Th ta="right">Possible duplicates</Table.Th><Table.Th ta="right">Rejected</Table.Th></Table.Tr></Table.Thead>
                    <Table.Tbody>
                      {d.sourcing.map((s) => (
                        <Table.Tr key={s.source}>
                          <Table.Td tt="capitalize">{s.source}</Table.Td><Table.Td ta="right">{s.imports}</Table.Td><Table.Td ta="right">{s.rows}</Table.Td>
                          <Table.Td ta="right">{s.created}</Table.Td><Table.Td ta="right">{s.attached}</Table.Td><Table.Td ta="right">{s.flagged}</Table.Td><Table.Td ta="right">{s.rejected}</Table.Td>
                        </Table.Tr>
                      ))}
                    </Table.Tbody>
                  </Table>
                )}
              </Section>
              <Section title="Duplicate review" action={<Anchor component={Link} to="/duplicates" size="sm">Review</Anchor>}>
                <SimpleGrid cols={2}>
                  <StatTile label="Waiting" value={d.duplicates.waiting} />
                  <StatTile label="Found (30 d)" value={d.duplicates.found_30d} />
                  <StatTile label="Merged (30 d)" value={d.duplicates.merged_30d} />
                  <StatTile label="Kept separate (30 d)" value={d.duplicates.kept_separate_30d} />
                </SimpleGrid>
              </Section>
            </SimpleGrid>
            <Section title="Hires by client, last 12 months">
              {d.hires_by_client.length === 0 ? <Text size="sm" c="dimmed">No joinings recorded yet.</Text>
                : <FunnelBars steps={d.hires_by_client.map((c) => ({ label: c.client, value: c.joined }))} />}
            </Section>
          </Stack>
        );
      }}
    </Loading>
  );
}
