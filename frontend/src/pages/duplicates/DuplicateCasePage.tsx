import {
  Alert, Anchor, Badge, Button, Card, Group, List, Modal, Radio, Skeleton, Stack, Table, Text, Textarea, Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconAlertTriangle, IconArrowLeft, IconGitMerge } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api, type Schemas } from "../../api/client";
import type { Candidate } from "../../api/queries";
import { can, useMe } from "../../auth/session";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { AVAILABILITY, inr, noticeText, num } from "../../lib/labels";
import { CLASS_COLOR, CLASS_LABEL } from "./DuplicatesPage";

type Side = "a" | "b";

/** Rows shown in the comparison; fields with a backend name can be chosen when merging. */
const ROWS: { label: string; field?: string; value: (c: Candidate) => ReactNode }[] = [
  { label: "Name", field: "full_name", value: (c) => c.full_name },
  { label: "Email", field: "primary_email", value: (c) => c.primary_email ?? "—" },
  { label: "Phone", field: "primary_phone", value: (c) => c.primary_phone ?? "—" },
  { label: "LinkedIn", field: "linkedin_url", value: (c) => c.linkedin_url ?? (c.access.contact ? "—" : "Hidden") },
  { label: "Current title", field: "current_title", value: (c) => c.current_title ?? "—" },
  { label: "Current employer", field: "current_employer", value: (c) => c.current_employer ?? "—" },
  { label: "Location", field: "current_location", value: (c) => c.current_location ?? "—" },
  { label: "Total experience", field: "total_exp_years", value: (c) => (num(c.total_exp_years) !== null ? `${num(c.total_exp_years)} yrs` : "—") },
  { label: "Notice period", field: "notice_days", value: (c) => noticeText(c.notice_days) },
  { label: "Availability", field: "availability", value: (c) => AVAILABILITY[c.availability]?.label ?? c.availability },
  { label: "Current CTC", field: "current_ctc", value: (c) => (c.access.compensation ? inr(c.current_ctc) : "Hidden") },
  { label: "Expected CTC", field: "expected_ctc", value: (c) => (c.access.compensation ? inr(c.expected_ctc) : "Hidden") },
  { label: "Skills", value: (c) => c.skills.map((s) => s.name).join(", ") || "—" },
  { label: "Employers", value: (c) => c.employments.map((e) => e.employer).join(", ") || "—" },
  { label: "Education", value: (c) => c.educations.map((e) => [e.degree, e.institute, e.grad_year].filter(Boolean).join(" ")).join("; ") || "—" },
];

function same(a: ReactNode, b: ReactNode) {
  return String(a).trim().toLowerCase() === String(b).trim().toLowerCase();
}

export function DuplicateCasePage() {
  const { caseId = "" } = useParams();
  const { data: me } = useMe();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [master, setMaster] = useState<Side>("a");
  const [choices, setChoices] = useState<Record<string, Side>>({});
  const [note, setNote] = useState("");
  const [confirming, setConfirming] = useState(false);
  const detail = useQuery({
    queryKey: ["duplicates", "detail", caseId],
    queryFn: () => api<Schemas["CaseDetailOut"]>("GET", `/duplicates/${caseId}`),
  });

  const done = async () => {
    await qc.invalidateQueries({ queryKey: ["duplicates"] });
    await qc.invalidateQueries({ queryKey: ["candidates"] });
  };
  const decide = useMutation({
    mutationFn: (decision: string) => api("POST", `/duplicates/${caseId}/decision`, { decision, note: note.trim() || null }),
    onSuccess: async () => { await done(); navigate("/duplicates"); },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  const merge = useMutation({
    mutationFn: () => {
      const d = detail.data!;
      const masterId = master === "a" ? d.a.id : d.b.id;
      const fieldChoices = Object.fromEntries(Object.entries(choices).map(([f, side]) => [f, side === master ? "master" : "merged"]));
      return api<Schemas["MergeOut"]>("POST", `/duplicates/${caseId}/merge`, {
        master_id: masterId, field_choices: fieldChoices, note: note.trim() || null });
    },
    onSuccess: async (m) => {
      await done();
      notifications.show({ color: "teal", title: "Profiles merged", message: m.conflicts.length
        ? `${m.merged_code} was merged into ${m.master_code}. ${m.conflicts.length} application(s) stayed with the retired profile because both were in the same requirement.`
        : `${m.merged_code} was merged into ${m.master_code}. This can be reversed from the profile's merge history.` });
      navigate(`/candidates/${m.master_id}`);
    },
    onError: (err) => { setConfirming(false); notifications.show({ color: "red", title: "Not merged", message: errorMessage(err) }); },
  });

  if (detail.isPending) return <Skeleton h={400} />;
  if (detail.error) return <ErrorState error={detail.error} onRetry={() => void detail.refetch()} />;
  const d = detail.data;
  const open = d.case.status === "open" || d.case.status === "investigating";
  const canMerge = open && can(me, "duplicate.merge") && d.a.status === "active" && d.b.status === "active";
  const side = (s: Side) => (s === "a" ? d.a : d.b);
  const chosen = (field: string): Side => choices[field] ?? master;

  return (
    <>
      <Anchor component={Link} to="/duplicates" size="sm" c="dimmed"><Group gap={4}><IconArrowLeft size={14} /> Possible duplicates</Group></Anchor>
      <Group justify="space-between" my="md" wrap="wrap">
        <Group gap="sm">
          <Title order={1} size="h2">Same person?</Title>
          <Badge color={CLASS_COLOR[d.case.classification]} variant="light">{CLASS_LABEL[d.case.classification]} · {Number(d.case.confidence)}%</Badge>
        </Group>
        {open && (
          <Group gap="sm">
            <Button variant="default" loading={decide.isPending} onClick={() => decide.mutate("keep_separate")}>Different people</Button>
            {d.case.status === "open" && <Button variant="subtle" onClick={() => decide.mutate("investigating")}>Investigate later</Button>}
            {canMerge && <Button leftSection={<IconGitMerge size={16} />} onClick={() => setConfirming(true)}>Merge…</Button>}
          </Group>
        )}
      </Group>

      <Card withBorder padding="lg" mb="lg">
        <Text size="sm" fw={500} mb={4}>Why these were flagged</Text>
        <List size="sm" spacing={2}>
          {d.case.reasons.map((r) => <List.Item key={r.signal + r.detail} c={r.points < 0 ? "dimmed" : undefined}>{r.detail}</List.Item>)}
        </List>
        {d.case.review_note && <Text size="sm" c="dimmed" mt="sm">Note: {d.case.review_note}</Text>}
      </Card>

      <Card withBorder padding={0}>
        <Table.ScrollContainer minWidth={760}>
          <Table verticalSpacing="xs" withColumnBorders>
            <Table.Thead>
              <Table.Tr>
                <Table.Th w={160} />
                {(["a", "b"] as Side[]).map((s) => (
                  <Table.Th key={s}>
                    <Group justify="space-between" wrap="nowrap">
                      <div>
                        <Anchor component={Link} to={`/candidates/${side(s).id}`} fw={600}>{side(s).code}</Anchor>
                        <Text size="xs" c="dimmed">
                          {(s === "a" ? d.a_stats : d.b_stats).applications} requirements · {(s === "a" ? d.a_stats : d.b_stats).resumes} resumes ·{" "}
                          {(s === "a" ? d.a_stats : d.b_stats).notes} notes
                        </Text>
                      </div>
                      {canMerge && <Radio label="Keep this profile" checked={master === s} onChange={() => { setMaster(s); setChoices({}); }} />}
                    </Group>
                  </Table.Th>
                ))}
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {ROWS.map((row) => {
                const va = row.value(d.a), vb = row.value(d.b);
                const differs = !same(va, vb);
                const choosable = canMerge && !!row.field && differs;
                return (
                  <Table.Tr key={row.label} bg={differs ? "var(--mantine-color-yellow-0)" : undefined}>
                    <Table.Td><Text size="sm" c="dimmed">{row.label}</Text></Table.Td>
                    {(["a", "b"] as Side[]).map((s) => (
                      <Table.Td key={s}>
                        {choosable ? (
                          <Radio size="xs" label={s === "a" ? va : vb} checked={chosen(row.field!) === s}
                            onChange={() => setChoices({ ...choices, [row.field!]: s })} />
                        ) : <Text size="sm">{s === "a" ? va : vb}</Text>}
                      </Table.Td>
                    ))}
                  </Table.Tr>
                );
              })}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      </Card>
      {canMerge && <Text size="xs" c="dimmed" mt="xs">Highlighted rows differ: pick which value the merged profile keeps. Skills, employment and education are combined automatically.</Text>}

      <Modal opened={confirming} onClose={() => setConfirming(false)} title="Merge these profiles?" centered>
        <Stack>
          <Alert color="orange" icon={<IconAlertTriangle size={18} />}>
            {side(master === "a" ? "b" : "a").code} will be retired and everything attached to it (resumes, notes, sources,
            requirements, history) moves to {side(master).code}. Nothing is deleted, and the merge can be reversed later.
          </Alert>
          <Textarea label="Note (optional)" placeholder="How you confirmed it is the same person" value={note}
            onChange={(e) => setNote(e.currentTarget.value)} autosize minRows={2} maxLength={1000} />
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setConfirming(false)}>Cancel</Button>
            <Button loading={merge.isPending} onClick={() => merge.mutate()}>Merge</Button>
          </Group>
        </Stack>
      </Modal>
    </>
  );
}
