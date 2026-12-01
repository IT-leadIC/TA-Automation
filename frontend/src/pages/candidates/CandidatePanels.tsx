import {
  Alert, Anchor, Badge, Button, Card, FileButton, Group, Modal, Select, Stack, Table, Text, Textarea, TextInput, Title,
  Tooltip,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconAlertCircle, IconBrandLinkedin, IconFileCv, IconLock, IconMail, IconPhone, IconPlus, IconUpload } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api, apiUpload, downloadUrl, type Schemas } from "../../api/client";
import { type Candidate, candidateKeys } from "../../api/queries";
import { can, useMe } from "../../auth/session";
import { errorMessage } from "../../components/ErrorState";
import { formatDateTime } from "../../lib/format";
import { fileSize, options, SOURCE, STAGE_COLOR, STATUS } from "../../lib/labels";

const BASIS: Record<string, string> = {
  permission: "Visible to your role",
  owner: "You own this candidate",
  assigned: "In one of your requirements",
  revealed: "Revealed by you (24 hours, recorded in the audit log)",
};

/** Contact details, masked unless the server says this user may see them. */
export function ContactPanel({ candidate }: { candidate: Candidate }) {
  const { data: me } = useMe();
  const qc = useQueryClient();
  const [revealing, setRevealing] = useState(false);
  const [reason, setReason] = useState("");
  const masked = !candidate.access.contact;
  const reveal = useMutation({
    mutationFn: () => api<Candidate>("POST", `/candidates/${candidate.id}/reveal`, { reason }),
    onSuccess: (c) => {
      qc.setQueryData(candidateKeys.detail(candidate.id), c);
      setRevealing(false);
    },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });

  return (
    <Card withBorder padding="lg">
      <Group justify="space-between" mb="sm">
        <Title order={2} size="h5">Contact</Title>
        {masked ? <Badge color="gray" variant="light" leftSection={<IconLock size={12} />}>Hidden</Badge>
          : <Tooltip label={BASIS[candidate.access.basis] ?? ""}><Badge color="teal" variant="light">Visible</Badge></Tooltip>}
      </Group>
      {candidate.do_not_contact && (
        <Alert color="red" mb="sm" py={6}>Do not contact: the candidate asked not to be approached.</Alert>
      )}
      <Stack gap={6}>
        <Group gap="xs"><IconMail size={16} />
          {candidate.primary_email && !masked
            ? <Anchor size="sm" href={`mailto:${candidate.primary_email}`}>{candidate.primary_email}</Anchor>
            : <Text size="sm" c={masked ? "dimmed" : undefined}>{candidate.primary_email ?? "—"}</Text>}
        </Group>
        <Group gap="xs"><IconPhone size={16} /><Text size="sm" c={masked ? "dimmed" : undefined}>{candidate.primary_phone ?? "—"}</Text></Group>
        <Group gap="xs"><IconBrandLinkedin size={16} />
          {candidate.linkedin_url
            ? <Anchor size="sm" href={candidate.linkedin_url} target="_blank" rel="noopener noreferrer">LinkedIn profile</Anchor>
            : <Text size="sm" c="dimmed">{masked ? "Hidden" : "—"}</Text>}
        </Group>
      </Stack>
      {masked && can(me, "candidate.reveal_contact") && (
        <Button mt="md" size="xs" variant="light" leftSection={<IconLock size={14} />} onClick={() => setRevealing(true)}>
          Show contact details
        </Button>
      )}
      <Modal opened={revealing} onClose={() => setRevealing(false)} title="Show contact details" centered>
        <Stack>
          <Text size="sm">
            This candidate is not in one of your requirements. Viewing their contact details is recorded in the audit log,
            with your reason, and lasts 24 hours.
          </Text>
          <Textarea label="Reason" placeholder="e.g. Calling about the new DFT requirement for Acme" value={reason}
            onChange={(e) => setReason(e.currentTarget.value)} autosize minRows={2} maxLength={300} data-autofocus />
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setRevealing(false)}>Cancel</Button>
            <Button loading={reveal.isPending} disabled={reason.trim().length < 5} onClick={() => reveal.mutate()}>Show</Button>
          </Group>
        </Stack>
      </Modal>
    </Card>
  );
}

export function ResumesPanel({ candidate }: { candidate: Candidate }) {
  const { data: me } = useMe();
  const qc = useQueryClient();
  const key = candidateKeys.part(candidate.id, "resumes");
  const resumes = useQuery({ queryKey: key, queryFn: () => api<Schemas["ResumeOut"][]>("GET", `/candidates/${candidate.id}/resumes`) });
  const upload = useMutation({
    mutationFn: (f: File) => apiUpload<Schemas["ResumeUploadOut"]>(`/candidates/${candidate.id}/resumes`, f),
    onSuccess: async (r) => {
      await qc.invalidateQueries({ queryKey: key });
      notifications.show({ color: "teal", message: r.text_found
        ? `Version ${r.resume.version} saved and added to search.`
        : `Version ${r.resume.version} saved. No text could be read from it, so it is not searchable.` });
    },
    onError: (err) => notifications.show({ color: "red", title: "Resume not accepted", message: errorMessage(err) }),
  });
  return (
    <Card withBorder padding="lg">
      <Group justify="space-between" mb="sm">
        <Title order={2} size="h5">Resumes</Title>
        {can(me, "candidate.edit") && (
          <FileButton onChange={(f) => f && upload.mutate(f)} accept=".pdf,.docx,.txt">
            {(p) => <Button {...p} size="compact-sm" variant="light" leftSection={<IconUpload size={14} />} loading={upload.isPending}>Upload</Button>}
          </FileButton>
        )}
      </Group>
      <Stack gap="xs">
        {(resumes.data ?? []).length === 0 && <Text size="sm" c="dimmed">No resume yet.</Text>}
        {(resumes.data ?? []).map((r) => (
          <Group key={r.id} gap="xs" wrap="nowrap" align="flex-start">
            <IconFileCv size={18} style={{ flexShrink: 0, marginTop: 2 }} />
            <div style={{ minWidth: 0 }}>
              <Group gap={6}>
                {candidate.access.contact
                  ? <Anchor size="sm" href={downloadUrl(`/candidates/${candidate.id}/resumes/${r.id}/download`)}>Version {r.version}</Anchor>
                  : <Tooltip label="The resume contains contact details. Show them first."><Text size="sm">Version {r.version}</Text></Tooltip>}
                {r.is_current && <Badge size="xs" variant="light">Current</Badge>}
                {r.scan_status === "not_scanned" && <Badge size="xs" color="yellow" variant="light">Not scanned</Badge>}
              </Group>
              <Text size="xs" c="dimmed">{fileSize(r.size_bytes)} · {r.uploaded_by_name ?? "—"} · {formatDateTime(r.created_at)}</Text>
            </div>
          </Group>
        ))}
      </Stack>
    </Card>
  );
}

function AddToRequirementModal({ candidate, onClose }: { candidate: Candidate; onClose: () => void }) {
  const qc = useQueryClient();
  const [requirementId, setRequirementId] = useState<string | null>(null);
  const [origin, setOrigin] = useState<string>("rediscovered");
  const [error, setError] = useState<string | null>(null);
  const open = useQuery({
    queryKey: ["requirements", "list", "working-for-add"],
    queryFn: () => api<Schemas["RequirementPageOut"]>("GET", "/requirements?status=active&status=on_hold&limit=200"),
  });
  const add = useMutation({
    mutationFn: () => api("POST", `/requirements/${requirementId}/applications`, { candidate_id: candidate.id, origin }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: candidateKeys.part(candidate.id, "applications") });
      await qc.invalidateQueries({ queryKey: ["requirements", "pipeline"] });
      notifications.show({ color: "teal", message: `${candidate.full_name} added to the pipeline.` });
      onClose();
    },
    onError: (err) => setError(errorMessage(err)),
  });
  return (
    <Modal opened onClose={onClose} title={`Add ${candidate.full_name} to a requirement`} centered>
      <Stack>
        {error && <Alert color="red" icon={<IconAlertCircle size={18} />} role="alert">{error}</Alert>}
        <Select label="Requirement" searchable value={requirementId} onChange={setRequirementId} data-autofocus
          data={(open.data?.items ?? []).map((r) => ({ value: r.id, label: `${r.title} · ${r.client_name} (${r.code})` }))}
          nothingFoundMessage={open.isPending ? "Loading…" : "No active requirements you can work on"} />
        <Select label="How was this candidate found?" value={origin} onChange={(v) => setOrigin(v ?? "added")} allowDeselect={false}
          data={[{ value: "rediscovered", label: "Already in the LeadIC database" }, { value: "sourced", label: "Sourced for this requirement" },
            { value: "referral", label: "Referral" }, { value: "applied", label: "Applied directly" }]} />
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>Cancel</Button>
          <Button disabled={!requirementId} loading={add.isPending} onClick={() => { setError(null); add.mutate(); }}>Add</Button>
        </Group>
      </Stack>
    </Modal>
  );
}

/** Every requirement this person was considered for, with the outcome (rediscovery, spec section 7). */
export function ApplicationsPanel({ candidate }: { candidate: Candidate }) {
  const { data: me } = useMe();
  const [adding, setAdding] = useState(false);
  const apps = useQuery({
    queryKey: candidateKeys.part(candidate.id, "applications"),
    queryFn: () => api<Schemas["CandidateApplicationOut"][]>("GET", `/candidates/${candidate.id}/applications`),
  });
  return (
    <Card withBorder padding={0}>
      <Group justify="space-between" p="md" pb="xs">
        <Title order={2} size="h5">Requirements</Title>
        {can(me, "application.manage") && (
          <Button size="compact-sm" variant="light" leftSection={<IconPlus size={14} />} onClick={() => setAdding(true)}>
            Add to requirement
          </Button>
        )}
      </Group>
      <Table.ScrollContainer minWidth={560}>
        <Table verticalSpacing="sm">
          <Table.Tbody>
            {(apps.data ?? []).map((a) => (
              <Table.Tr key={a.id}>
                <Table.Td>
                  {a.requirement_visible
                    ? <Anchor component={Link} to={`/requirements/${a.requirement_id}`} size="sm" fw={500}>{a.requirement_title}</Anchor>
                    : <Text size="sm" fw={500}>{a.requirement_title}</Text>}
                  <Text size="xs" c="dimmed">{a.client_name} · {a.requirement_code} · {STATUS[a.requirement_status]?.label}</Text>
                </Table.Td>
                <Table.Td><Badge color={STAGE_COLOR[a.stage.category]} variant="light" tt="none">{a.stage.name}</Badge></Table.Td>
                <Table.Td><Text size="xs">{a.recruiter_name ?? "—"}</Text>
                  <Text size="xs" c="dimmed">{formatDateTime(a.stage_changed_at)}</Text></Table.Td>
              </Table.Tr>
            ))}
            {apps.data?.length === 0 && (
              <Table.Tr><Table.Td><Text size="sm" c="dimmed" py="xs">Not yet considered for any requirement.</Text></Table.Td></Table.Tr>
            )}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      {adding && <AddToRequirementModal candidate={candidate} onClose={() => setAdding(false)} />}
    </Card>
  );
}

export function NotesPanel({ candidate }: { candidate: Candidate }) {
  const { data: me } = useMe();
  const qc = useQueryClient();
  const key = candidateKeys.part(candidate.id, "notes");
  const [body, setBody] = useState("");
  const notes = useQuery({ queryKey: key, queryFn: () => api<Schemas["NoteOut"][]>("GET", `/candidates/${candidate.id}/notes`) });
  const add = useMutation({
    mutationFn: () => api<Schemas["NoteOut"][]>("POST", `/candidates/${candidate.id}/notes`, { body }),
    onSuccess: (rows) => { qc.setQueryData(key, rows); setBody(""); },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  return (
    <Card withBorder padding="lg">
      <Title order={2} size="h5" mb="sm">Notes</Title>
      {can(me, "candidate.edit") && (
        <Stack gap="xs" mb="md">
          <Textarea placeholder="Call notes, screening impressions…" autosize minRows={2} maxRows={8} value={body}
            onChange={(e) => setBody(e.currentTarget.value)} aria-label="New note" />
          <Group justify="flex-end"><Button size="xs" disabled={!body.trim()} loading={add.isPending} onClick={() => add.mutate()}>Add note</Button></Group>
        </Stack>
      )}
      <Stack gap="sm">
        {(notes.data ?? []).map((n) => (
          <div key={n.id}>
            <Text size="sm" style={{ whiteSpace: "pre-wrap" }}>{n.body}</Text>
            <Text size="xs" c="dimmed">{n.author_name ?? "—"} · {formatDateTime(n.created_at)}</Text>
          </div>
        ))}
        {notes.data?.length === 0 && <Text size="sm" c="dimmed">No notes yet.</Text>}
      </Stack>
    </Card>
  );
}

const PURPOSE: Record<string, string> = { recruitment: "Recruitment contact", talent_pool: "Keep in talent pool", marketing: "Marketing" };
const CHANNEL: Record<string, string> = { any: "All channels", email: "Email", phone: "Phone", whatsapp: "WhatsApp" };

export function ConsentAndSourcesPanel({ candidate }: { candidate: Candidate }) {
  const { data: me } = useMe();
  const qc = useQueryClient();
  const ckey = candidateKeys.part(candidate.id, "consents");
  const skey = candidateKeys.part(candidate.id, "sources");
  const consents = useQuery({ queryKey: ckey, queryFn: () => api<Schemas["ConsentOut"][]>("GET", `/candidates/${candidate.id}/consents`) });
  const sources = useQuery({ queryKey: skey, queryFn: () => api<Schemas["SourceOut"][]>("GET", `/candidates/${candidate.id}/sources`) });
  const [form, setForm] = useState<{ purpose: string; channel: string; state: string; evidence: string } | null>(null);
  const record = useMutation({
    mutationFn: () => api<Schemas["ConsentOut"][]>("POST", `/candidates/${candidate.id}/consents`,
      { ...form, evidence: form?.evidence.trim() || null }),
    onSuccess: async (rows) => {
      qc.setQueryData(ckey, rows);
      await qc.invalidateQueries({ queryKey: candidateKeys.detail(candidate.id) });
      setForm(null);
    },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  return (
    <Card withBorder padding="lg">
      <Group justify="space-between" mb="sm">
        <Title order={2} size="h5">Consent</Title>
        {can(me, "candidate.edit") && (
          <Button size="compact-sm" variant="light" onClick={() => setForm({ purpose: "recruitment", channel: "any", state: "granted", evidence: "" })}>
            Record
          </Button>
        )}
      </Group>
      <Stack gap={6} mb="md">
        {(consents.data ?? []).slice(0, 5).map((c) => (
          <Group key={c.id} gap="xs" wrap="nowrap">
            <Badge size="xs" color={c.state === "granted" ? "teal" : "red"} variant="light">{c.state === "granted" ? "Granted" : "Withdrawn"}</Badge>
            <Text size="xs">{PURPOSE[c.purpose]} · {CHANNEL[c.channel]}</Text>
            <Text size="xs" c="dimmed">{formatDateTime(c.recorded_at)}</Text>
          </Group>
        ))}
        {consents.data?.length === 0 && <Text size="sm" c="dimmed">No consent recorded.</Text>}
      </Stack>
      <Title order={2} size="h5" mb="xs">Sources</Title>
      <Stack gap={4}>
        {(sources.data ?? []).map((s) => (
          <Text key={s.id} size="xs">
            <b>{SOURCE[s.source] ?? s.source}</b>{s.external_id ? ` · ${s.external_id}` : ""}
            {s.external_url && <> · <Anchor size="xs" href={s.external_url} target="_blank" rel="noopener noreferrer">profile</Anchor></>}
            <Text span size="xs" c="dimmed"> · {s.sourced_by_name ?? "—"}, {formatDateTime(s.sourced_at)}</Text>
          </Text>
        ))}
        {sources.data?.length === 0 && <Text size="sm" c="dimmed">No source recorded.</Text>}
      </Stack>
      {form && (
        <Modal opened onClose={() => setForm(null)} title="Record consent" centered>
          <Stack>
            <Select label="Purpose" allowDeselect={false} value={form.purpose} data={options(PURPOSE)}
              onChange={(v) => setForm({ ...form, purpose: v ?? "recruitment" })} />
            <Select label="Channel" allowDeselect={false} value={form.channel} data={options(CHANNEL)}
              onChange={(v) => setForm({ ...form, channel: v ?? "any" })} />
            <Select label="Decision" allowDeselect={false} value={form.state}
              data={[{ value: "granted", label: "Granted" }, { value: "withdrawn", label: "Withdrawn" }]}
              onChange={(v) => setForm({ ...form, state: v ?? "granted" })}
              description={form.state === "withdrawn" && form.purpose === "recruitment" && form.channel === "any"
                ? "This also marks the candidate 'Do not contact'." : undefined} />
            <TextInput label="Evidence" placeholder="e.g. Email of 2 Dec 2026; phone call with Ravi" value={form.evidence}
              onChange={(e) => setForm({ ...form, evidence: e.currentTarget.value })} />
            <Group justify="flex-end">
              <Button variant="default" onClick={() => setForm(null)}>Cancel</Button>
              <Button loading={record.isPending} onClick={() => record.mutate()}>Save</Button>
            </Group>
          </Stack>
        </Modal>
      )}
    </Card>
  );
}
