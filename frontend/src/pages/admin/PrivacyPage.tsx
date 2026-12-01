import { Alert, Anchor, Badge, Button, Card, Group, Modal, Select, SimpleGrid, Skeleton, Stack, Switch, Table, Tabs, Text, Textarea, TextInput, Title } from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api, downloadUrl, type Schemas } from "../../api/client";
import { can, useMe } from "../../auth/session";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";
import { formatDateTime } from "../../lib/format";
import { formatDate } from "../../lib/labels";

type Dsr = Schemas["DsrOut"];
const KIND: Record<string, string> = {
  access: "Access (copy of their data)", correction: "Correction", erasure: "Erasure", consent_withdrawal: "Withdraw consent", grievance: "Grievance",
};
const STATUS: Record<string, { label: string; color: string }> = {
  open: { label: "Open", color: "blue" }, in_progress: { label: "In progress", color: "yellow" },
  completed: { label: "Completed", color: "teal" }, rejected: { label: "Rejected", color: "gray" },
};

function CandidatePicker({ value, onChange }: { value: string | null; onChange: (v: string | null) => void }) {
  const [q, setQ] = useState("");
  const [debounced] = useDebouncedValue(q, 250);
  const found = useQuery({
    queryKey: ["candidates", "pick", debounced],
    queryFn: () => api<Schemas["CandidatePageOut"]>("GET", `/candidates?${new URLSearchParams({ q: debounced, limit: "10" })}`),
    enabled: debounced.trim().length >= 2,
  });
  return (
    <Select label="Candidate" searchable clearable placeholder="Search by name, email or code" value={value} onChange={onChange}
      onSearchChange={setQ} nothingFoundMessage={debounced.length >= 2 ? "No match" : "Type at least two letters"}
      data={(found.data?.items ?? []).map((c) => ({ value: c.id, label: `${c.full_name} (${c.code})` }))} filter={({ options }) => options} />
  );
}

function NewRequest({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState({ kind: "access", channel: "", details: "", candidate_id: null as string | null, received_on: "" });
  const save = useMutation({
    mutationFn: () => api<Dsr>("POST", "/privacy/requests", { ...form, details: form.details || null, received_on: form.received_on || null }),
    onSuccess: async () => { await qc.invalidateQueries({ queryKey: ["privacy"] }); onClose(); },
  });
  return (
    <Modal opened onClose={onClose} title="Record a data request" centered size="lg">
      <Stack>
        <Group grow>
          <Select label="Type" value={form.kind} allowDeselect={false} onChange={(v) => v && setForm({ ...form, kind: v })}
            data={Object.entries(KIND).map(([value, label]) => ({ value, label }))} />
          <TextInput label="Received on" type="date" value={form.received_on} onChange={(e) => setForm({ ...form, received_on: e.currentTarget.value })} />
        </Group>
        <TextInput label="How it arrived" placeholder="e.g. email to careers@, phone call" value={form.channel}
          onChange={(e) => setForm({ ...form, channel: e.currentTarget.value })} />
        <CandidatePicker value={form.candidate_id} onChange={(v) => setForm({ ...form, candidate_id: v })} />
        <Textarea label="What they asked" autosize minRows={3} value={form.details} onChange={(e) => setForm({ ...form, details: e.currentTarget.value })} />
        {save.error && <Text size="sm" c="red">{errorMessage(save.error)}</Text>}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>Cancel</Button>
          <Button loading={save.isPending} disabled={form.channel.trim().length < 2} onClick={() => save.mutate()}>Record</Button>
        </Group>
      </Stack>
    </Modal>
  );
}

function RequestModal({ r, onClose }: { r: Dsr; onClose: () => void }) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const [outcome, setOutcome] = useState(r.outcome ?? "");
  const [candidate, setCandidate] = useState<string | null>(r.candidate_id);
  const [confirm, setConfirm] = useState("");
  const done = async (msg: string) => { await qc.invalidateQueries({ queryKey: ["privacy"] }); notifications.show({ color: "teal", message: msg }); onClose(); };
  const fail = (err: unknown) => notifications.show({ color: "red", message: errorMessage(err) });
  const patch = useMutation({ mutationFn: (status: string | null) => api("PATCH", `/privacy/requests/${r.id}`, { status, outcome: outcome || null, candidate_id: candidate }), onSuccess: () => done("Saved."), onError: fail });
  const consent = useMutation({ mutationFn: () => api("POST", `/privacy/requests/${r.id}/withdraw-consent`), onSuccess: () => done("Consent withdrawn; the candidate will not be contacted."), onError: fail });
  const erase = useMutation({ mutationFn: () => api("POST", `/privacy/requests/${r.id}/erase`), onSuccess: () => done("The candidate's personal data was anonymised."), onError: fail });
  const open = r.status === "open" || r.status === "in_progress";
  const linked = r.candidate_id ?? candidate;
  return (
    <Modal opened onClose={onClose} title={KIND[r.kind]} size="lg" centered>
      <Stack>
        <Text size="sm" c="dimmed">Received {formatDate(r.received_on)} by {r.channel}. Due {formatDate(r.due_on)}.</Text>
        {r.details && <Text size="sm" style={{ whiteSpace: "pre-wrap" }}>{r.details}</Text>}
        {open && !r.candidate_id && <CandidatePicker value={candidate} onChange={setCandidate} />}
        {r.candidate_id && <Text size="sm">Candidate: <Anchor component={Link} to={`/candidates/${r.candidate_id}`}>{r.candidate_name} ({r.candidate_code})</Anchor></Text>}
        {open && linked && (
          <Group>
            {r.kind === "access" && <Button component="a" variant="light" href={downloadUrl(`/privacy/candidates/${linked}/export`)}>Download their data (JSON)</Button>}
            {r.kind === "correction" && <Button component={Link} to={`/candidates/${linked}/edit`} variant="light">Correct the profile</Button>}
            {r.kind === "consent_withdrawal" && <Button variant="light" loading={consent.isPending} onClick={() => consent.mutate()}>Withdraw consent and stop contact</Button>}
          </Group>
        )}
        {open && r.kind === "erasure" && r.candidate_id && can(me, "candidate.erase") && (
          <Alert color="red" variant="light" title="Erase the candidate's personal data">
            <Stack gap="xs">
              <Text size="sm">This cannot be undone. Their name, contact details, resumes, notes and message text are removed; the pipeline history stays for reports, without identifying them.</Text>
              <TextInput label={`Type ${r.candidate_code} to confirm`} value={confirm} onChange={(e) => setConfirm(e.currentTarget.value)} />
              <Group justify="flex-end"><Button color="red" disabled={confirm !== r.candidate_code} loading={erase.isPending} onClick={() => erase.mutate()}>Erase</Button></Group>
            </Stack>
          </Alert>
        )}
        <Textarea label="Outcome" description="What was done, as you would tell the candidate" autosize minRows={2} value={outcome}
          disabled={!open} onChange={(e) => setOutcome(e.currentTarget.value)} />
        {open && (
          <Group justify="space-between">
            <Button variant="subtle" color="gray" loading={patch.isPending} onClick={() => patch.mutate("rejected")} disabled={!outcome.trim()}>Reject</Button>
            <Group>
              <Button variant="default" loading={patch.isPending} onClick={() => patch.mutate(r.status === "open" ? "in_progress" : null)}>Save</Button>
              <Button loading={patch.isPending} disabled={!outcome.trim()} onClick={() => patch.mutate("completed")}>Complete</Button>
            </Group>
          </Group>
        )}
      </Stack>
    </Modal>
  );
}

function Requests() {
  const [openOnly, setOpenOnly] = useState(true);
  const [adding, setAdding] = useState(false);
  const [viewing, setViewing] = useState<Dsr | null>(null);
  const list = useQuery({ queryKey: ["privacy", "requests", openOnly], queryFn: () => api<Dsr[]>("GET", `/privacy/requests?open_only=${openOnly}`) });
  return (
    <Card withBorder padding={0}>
      <Group justify="space-between" p="md">
        <Switch label="Open only" checked={openOnly} onChange={(e) => setOpenOnly(e.currentTarget.checked)} />
        <Button onClick={() => setAdding(true)}>Record a request</Button>
      </Group>
      {list.isPending ? <Skeleton h={120} /> : list.error ? <ErrorState error={list.error} onRetry={() => void list.refetch()} /> : (
        <Table verticalSpacing="sm" highlightOnHover>
          <Table.Thead><Table.Tr><Table.Th>Request</Table.Th><Table.Th>Candidate</Table.Th><Table.Th>Due</Table.Th><Table.Th>Status</Table.Th></Table.Tr></Table.Thead>
          <Table.Tbody>
            {list.data.map((r) => (
              <Table.Tr key={r.id} style={{ cursor: "pointer" }} onClick={() => setViewing(r)}>
                <Table.Td><Text size="sm" fw={500}>{KIND[r.kind]}</Text><Text size="xs" c="dimmed">{r.channel} · {formatDate(r.received_on)}</Text></Table.Td>
                <Table.Td><Text size="sm">{r.candidate_name ?? "Not linked yet"}</Text></Table.Td>
                <Table.Td><Group gap={4}><Text size="sm">{formatDate(r.due_on)}</Text>{r.overdue && <Badge size="xs" color="red" variant="light">Overdue</Badge>}</Group></Table.Td>
                <Table.Td><Badge variant="light" color={STATUS[r.status]?.color}>{STATUS[r.status]?.label}</Badge></Table.Td>
              </Table.Tr>
            ))}
            {list.data.length === 0 && <Table.Tr><Table.Td colSpan={4}><Text size="sm" c="dimmed" ta="center" py="md">No requests.</Text></Table.Td></Table.Tr>}
          </Table.Tbody>
        </Table>
      )}
      {adding && <NewRequest onClose={() => setAdding(false)} />}
      {viewing && <RequestModal r={viewing} onClose={() => setViewing(null)} />}
    </Card>
  );
}

function Retention() {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const q = useQuery({ queryKey: ["privacy", "retention"], queryFn: () => api<Schemas["RetentionOut"]>("GET", "/privacy/retention") });
  const fail = (err: unknown) => notifications.show({ color: "red", message: errorMessage(err) });
  const renew = useMutation({
    mutationFn: () => api<Schemas["RenewalOut"]>("POST", "/privacy/retention/renewals"),
    onSuccess: async (r) => {
      await qc.invalidateQueries({ queryKey: ["privacy"] });
      notifications.show({ color: "teal", message: `${r.asked} renewal emails are waiting for a manager's approval in Messages; ${r.not_contactable} could not be emailed.` });
    },
    onError: fail,
  });
  const anon = useMutation({
    mutationFn: (expected: number) => api<{ anonymised: number }>("POST", "/privacy/retention/anonymise", { expected }),
    onSuccess: async (r) => { await qc.invalidateQueries({ queryKey: ["privacy"] }); notifications.show({ color: "teal", message: `${r.anonymised} profiles anonymised.` }); },
    onError: fail,
  });
  if (q.isPending) return <Skeleton h={200} />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => void q.refetch()} />;
  const d = q.data;
  const rows = (items: Schemas["RetentionRow"][]) => (
    <Table verticalSpacing={4}>
      <Table.Tbody>
        {items.slice(0, 10).map((r) => <Table.Tr key={r.id}><Table.Td><Text size="sm">{r.full_name} ({r.code})</Text></Table.Td><Table.Td><Text size="xs" c="dimmed">last active {formatDateTime(r.last_activity)}</Text></Table.Td></Table.Tr>)}
      </Table.Tbody>
    </Table>
  );
  return (
    <Stack>
      {!d.settings.retention_enabled && (
        <Alert color="yellow" variant="light" title="Retention is switched off">
          Nothing is asked or removed until an administrator sets the period and switches it on under <Anchor component={Link} to="/admin/security">Security</Anchor>. LeadIC keeps candidate data without a time limit (decision of 2026-12-01); candidates can still ask for erasure under Data requests.
        </Alert>
      )}
      <Text size="sm" c="dimmed">
        Candidates inactive for {d.settings.retention_inactive_months} months, and not in any open pipeline, are asked whether they want to stay. Anyone who answers, is updated or is added to a requirement becomes active again. Those still inactive {d.settings.retention_grace_days} days after the request are anonymised.
      </Text>
      <SimpleGrid cols={{ base: 1, md: 2 }}>
        <Card withBorder padding="lg">
          <Title order={3} size="h5">Ask to stay: {d.renewal_due}</Title>
          {d.renewal_due ? rows(d.renewal_sample) : <Text size="sm" c="dimmed" mt="xs">Nobody is due.</Text>}
          <Button mt="md" disabled={!d.settings.retention_enabled || !d.renewal_due} loading={renew.isPending} onClick={() => renew.mutate()}>
            Prepare renewal emails (up to 200)
          </Button>
        </Card>
        <Card withBorder padding="lg">
          <Title order={3} size="h5">Anonymise: {d.anonymise_due}</Title>
          {d.anonymise_due ? rows(d.anonymise_sample) : <Text size="sm" c="dimmed" mt="xs">Nobody is due.</Text>}
          {can(me, "candidate.erase") && (
            <Button mt="md" color="red" variant="light" disabled={!d.settings.retention_enabled || !d.anonymise_due} loading={anon.isPending}
              onClick={() => anon.mutate(d.anonymise_due)}>
              Anonymise these {d.anonymise_due}
            </Button>
          )}
        </Card>
      </SimpleGrid>
    </Stack>
  );
}

export function PrivacyPage() {
  return (
    <>
      <PageHeader title="Privacy" description="Candidates' requests about their data, and how long data is kept (Digital Personal Data Protection Act)." />
      <Tabs defaultValue="requests">
        <Tabs.List mb="md"><Tabs.Tab value="requests">Data requests</Tabs.Tab><Tabs.Tab value="retention">Retention</Tabs.Tab></Tabs.List>
        <Tabs.Panel value="requests"><Requests /></Tabs.Panel>
        <Tabs.Panel value="retention"><Retention /></Tabs.Panel>
      </Tabs>
    </>
  );
}
