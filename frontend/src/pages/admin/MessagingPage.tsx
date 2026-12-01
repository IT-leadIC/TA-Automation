import {
  Badge, Button, Card, Checkbox, Code, Group, Modal, NumberInput, Select, SimpleGrid, Skeleton, Stack, Table, Text, Textarea,
  TextInput, Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type Schemas } from "../../api/client";
import { can, useMe } from "../../auth/session";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";
import { CHANNEL, PURPOSE } from "../messages/labels";

type Template = Schemas["TemplateOut"];
type Settings = Schemas["MessagingSettings"];
const EMPTY = { name: "", channel: "email", purpose: "outreach", subject: "", body: "", status: "active" };

function TemplateModal({ template, onClose }: { template: Template | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState(template ? { ...template, subject: template.subject ?? "" } : EMPTY);
  const placeholders = useQuery({ queryKey: ["messages", "placeholders"], queryFn: () => api<Record<string, string>>("GET", "/message-placeholders") });
  const save = useMutation({
    mutationFn: () => api<Template>(template ? "PUT" : "POST", template ? `/message-templates/${template.id}` : "/message-templates",
      { name: form.name, channel: form.channel, purpose: form.purpose, subject: form.channel === "email" ? form.subject : null,
        body: form.body, status: form.status }),
    onSuccess: async () => { await qc.invalidateQueries({ queryKey: ["messages", "templates"] }); onClose(); },
  });
  return (
    <Modal opened onClose={onClose} title={template ? "Edit template" : "New template"} size="xl" centered>
      <Stack>
        <Group grow>
          <TextInput label="Name" value={form.name} onChange={(e) => setForm({ ...form, name: e.currentTarget.value })} />
          <Select label="Channel" value={form.channel} allowDeselect={false} onChange={(v) => v && setForm({ ...form, channel: v })}
            data={Object.entries(CHANNEL).filter(([k]) => k !== "phone").map(([value, label]) => ({ value, label }))} />
          <Select label="Purpose" value={form.purpose} allowDeselect={false} onChange={(v) => v && setForm({ ...form, purpose: v })}
            data={Object.entries(PURPOSE).map(([value, label]) => ({ value, label }))} />
        </Group>
        {form.channel === "email" && <TextInput label="Subject" value={form.subject} onChange={(e) => setForm({ ...form, subject: e.currentTarget.value })} />}
        <Textarea label="Message" autosize minRows={8} value={form.body} onChange={(e) => setForm({ ...form, body: e.currentTarget.value })} />
        <Text size="xs" c="dimmed">
          Placeholders: {Object.entries(placeholders.data ?? {}).map(([k, v]) => <span key={k} title={v}><Code>{`{{${k}}}`}</Code> </span>)}
        </Text>
        {template && (
          <Checkbox label="Archived (hidden from recruiters)" checked={form.status === "archived"}
            onChange={(e) => setForm({ ...form, status: e.currentTarget.checked ? "archived" : "active" })} />
        )}
        {save.error && <Text size="sm" c="red">{errorMessage(save.error)}</Text>}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>Cancel</Button>
          <Button loading={save.isPending} disabled={!form.name.trim() || !form.body.trim()} onClick={() => save.mutate()}>Save</Button>
        </Group>
      </Stack>
    </Modal>
  );
}

function SettingsCard() {
  const qc = useQueryClient();
  const s = useQuery({ queryKey: ["admin", "messaging"], queryFn: () => api<Settings>("GET", "/admin/messaging") });
  const [form, setForm] = useState<Settings | null>(null);
  const value = form ?? s.data;
  const save = useMutation({
    mutationFn: () => api<Settings>("PUT", "/admin/messaging", value),
    onSuccess: async () => { await qc.invalidateQueries({ queryKey: ["admin", "messaging"] }); setForm(null); notifications.show({ color: "teal", message: "Saved." }); },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  if (s.isPending) return <Skeleton h={160} />;
  if (s.error || !value) return <ErrorState error={s.error} onRetry={() => void s.refetch()} />;
  const set = (patch: Partial<Settings>) => setForm({ ...value, ...patch });
  return (
    <Card withBorder padding="lg">
      <Title order={2} size="h5" mb="md">Sending rules</Title>
      <Stack>
        <SimpleGrid cols={{ base: 1, sm: 3 }}>
          <TextInput label="Quiet hours start (IST)" value={value.quiet_start} onChange={(e) => set({ quiet_start: e.currentTarget.value })} />
          <TextInput label="Quiet hours end (IST)" value={value.quiet_end} onChange={(e) => set({ quiet_end: e.currentTarget.value })} />
          <NumberInput label="Emails per person per day" min={1} max={2000} value={value.daily_email_limit}
            onChange={(v) => set({ daily_email_limit: Number(v) || 1 })} />
        </SimpleGrid>
        <Checkbox.Group label="Needs a manager's approval before sending" value={value.approval_purposes}
          onChange={(v) => set({ approval_purposes: v })} description="Other emails are sent by the recruiter after they review them.">
          <Group mt="xs">{Object.entries(PURPOSE).map(([k, l]) => <Checkbox key={k} value={k} label={l} />)}</Group>
        </Checkbox.Group>
        <Group justify="flex-end"><Button loading={save.isPending} disabled={!form} onClick={() => save.mutate()}>Save rules</Button></Group>
      </Stack>
    </Card>
  );
}

export function MessagingPage() {
  const { data: me } = useMe();
  const [editing, setEditing] = useState<Template | null | undefined>(undefined);
  const list = useQuery({ queryKey: ["messages", "templates", "all"], queryFn: () => api<Template[]>("GET", "/message-templates?all=true") });
  return (
    <>
      <PageHeader title="Message templates" description="Approved wording recruiters start from. Every message is still reviewed before it is sent."
        actions={<Button onClick={() => setEditing(null)}>New template</Button>} />
      <Stack gap="lg">
        <Card withBorder padding={0}>
          {list.isPending ? <Skeleton h={120} /> : list.error ? <ErrorState error={list.error} onRetry={() => void list.refetch()} /> : (
            <Table verticalSpacing="sm" highlightOnHover>
              <Table.Thead><Table.Tr><Table.Th>Name</Table.Th><Table.Th>Channel</Table.Th><Table.Th>Purpose</Table.Th><Table.Th>Status</Table.Th></Table.Tr></Table.Thead>
              <Table.Tbody>
                {list.data.map((t) => (
                  <Table.Tr key={t.id} style={{ cursor: "pointer" }} onClick={() => setEditing(t)}>
                    <Table.Td><Text size="sm" fw={500}>{t.name}</Text><Text size="xs" c="dimmed" lineClamp={1}>{t.subject ?? t.body}</Text></Table.Td>
                    <Table.Td>{CHANNEL[t.channel]}</Table.Td>
                    <Table.Td>{PURPOSE[t.purpose]}</Table.Td>
                    <Table.Td><Badge variant="light" color={t.status === "active" ? "teal" : "gray"}>{t.status === "active" ? "Active" : "Archived"}</Badge></Table.Td>
                  </Table.Tr>
                ))}
                {list.data.length === 0 && <Table.Tr><Table.Td colSpan={4}><Text size="sm" c="dimmed" ta="center" py="md">No templates yet.</Text></Table.Td></Table.Tr>}
              </Table.Tbody>
            </Table>
          )}
        </Card>
        {can(me, "settings.manage") && <SettingsCard />}
      </Stack>
      {editing !== undefined && <TemplateModal template={editing} onClose={() => setEditing(undefined)} />}
    </>
  );
}
