import {
  Anchor, Button, Card, Group, Modal, SegmentedControl, Skeleton, Stack, Tabs, Text, Textarea, TextInput,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api, type Schemas } from "../../api/client";
import { can, useMe } from "../../auth/session";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";
import { messageKeys } from "./ComposeModal";
import { MessageItem } from "./MessagesPanel";

type Comm = Schemas["CommOut"];

const FILTERS = [
  { value: "", label: "All" }, { value: "draft", label: "Drafts" }, { value: "pending_approval", label: "Waiting" },
  { value: "rejected", label: "Returned" }, { value: "queued", label: "Scheduled" }, { value: "failed", label: "Failed" },
  { value: "sent", label: "Sent" },
];

function EditModal({ m, onClose }: { m: Comm; onClose: () => void }) {
  const qc = useQueryClient();
  const [subject, setSubject] = useState(m.subject ?? "");
  const [body, setBody] = useState(m.body);
  const save = useMutation({
    mutationFn: async () => {
      await api("PATCH", `/communications/${m.id}`, { subject, body });
      return api<Comm>("POST", `/communications/${m.id}/send`);
    },
    onSuccess: async () => { await qc.invalidateQueries({ queryKey: ["messages"] }); onClose(); },
  });
  return (
    <Modal opened onClose={onClose} title="Edit and send" size="lg" centered>
      <Stack>
        {m.review_note && <Text size="sm" c="orange">Reviewer: {m.review_note}</Text>}
        <TextInput label="Subject" value={subject} onChange={(e) => setSubject(e.currentTarget.value)} />
        <Textarea label="Message" autosize minRows={6} value={body} onChange={(e) => setBody(e.currentTarget.value)} />
        {save.error && <Text size="sm" c="red">{errorMessage(save.error)}</Text>}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>Close</Button>
          <Button loading={save.isPending} onClick={() => save.mutate()}>Save and send</Button>
        </Group>
      </Stack>
    </Modal>
  );
}

function MyMessages() {
  const qc = useQueryClient();
  const [filter, setFilter] = useState("");
  const [editing, setEditing] = useState<Comm | null>(null);
  const list = useQuery({
    queryKey: [...messageKeys.mine, filter],
    queryFn: () => api<Comm[]>("GET", `/communications${filter ? `?status=${filter}` : ""}`),
  });
  const act = useMutation({
    mutationFn: ({ m, action }: { m: Comm; action: "send" | "cancel" | "retry" }) =>
      api<Comm>("POST", `/communications/${m.id}/${action}`),
    onSuccess: async () => { await qc.invalidateQueries({ queryKey: ["messages"] }); },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  return (
    <Stack>
      <SegmentedControl data={FILTERS} value={filter} onChange={setFilter} />
      {list.isPending ? <Skeleton h={120} /> : list.error ? <ErrorState error={list.error} onRetry={() => void list.refetch()} /> : (
        <Card withBorder padding="lg">
          <Stack gap="lg">
            {list.data.length === 0 && <Text size="sm" c="dimmed">Nothing here.</Text>}
            {list.data.map((m) => (
              <Stack key={m.id} gap={6}>
                <Anchor component={Link} to={`/candidates/${m.candidate_id}`} size="sm" fw={500}>
                  {m.candidate_name} ({m.candidate_code})
                </Anchor>
                <MessageItem m={m} />
                <Group gap="xs" ml={40}>
                  {m.status === "draft" && <Button size="compact-xs" onClick={() => act.mutate({ m, action: "send" })}>Send</Button>}
                  {m.status === "rejected" && <Button size="compact-xs" onClick={() => setEditing(m)}>Edit and send</Button>}
                  {m.status === "failed" && <Button size="compact-xs" onClick={() => act.mutate({ m, action: "retry" })}>Retry</Button>}
                  {["draft", "pending_approval", "rejected", "queued"].includes(m.status) && (
                    <Button size="compact-xs" variant="subtle" color="red" onClick={() => act.mutate({ m, action: "cancel" })}>Cancel</Button>
                  )}
                </Group>
              </Stack>
            ))}
          </Stack>
        </Card>
      )}
      {editing && <EditModal m={editing} onClose={() => setEditing(null)} />}
    </Stack>
  );
}

function Approvals() {
  const qc = useQueryClient();
  const [returning, setReturning] = useState<Comm | null>(null);
  const [note, setNote] = useState("");
  const list = useQuery({ queryKey: messageKeys.approvals, queryFn: () => api<Comm[]>("GET", "/communications/approvals") });
  const approve = useMutation({
    mutationFn: (m: Comm) => api<Comm>("POST", `/communications/${m.id}/approve`),
    onSuccess: async () => { await qc.invalidateQueries({ queryKey: ["messages"] }); notifications.show({ color: "teal", message: "Approved." }); },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  const approveBatch = useMutation({
    mutationFn: (batchId: string) => api<Schemas["BatchApprovalOut"]>("POST", `/communications/batches/${batchId}/approve`),
    onSuccess: async (r) => {
      await qc.invalidateQueries({ queryKey: ["messages"] });
      const skipped = Object.keys(r.skipped).length;
      notifications.show({ color: skipped ? "orange" : "teal",
        message: `${r.approved} approved${skipped ? `; ${skipped} not sent: ${Object.values(r.skipped)[0]}` : "."}` });
    },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  const reject = useMutation({
    mutationFn: (m: Comm) => api<Comm>("POST", `/communications/${m.id}/reject`, { note }),
    onSuccess: async () => { await qc.invalidateQueries({ queryKey: ["messages"] }); setReturning(null); setNote(""); },
  });
  if (list.isPending) return <Skeleton h={120} />;
  if (list.error) return <ErrorState error={list.error} onRetry={() => void list.refetch()} />;
  return (
    <Card withBorder padding="lg">
      <Stack gap="lg">
        {list.data.length === 0 && <Text size="sm" c="dimmed">No messages are waiting for approval.</Text>}
        {list.data.map((m) => (
          <Stack key={m.id} gap={6}>
            <Text size="sm"><b>{m.created_by_name}</b> to{" "}
              <Anchor component={Link} to={`/candidates/${m.candidate_id}`}>{m.candidate_name}</Anchor></Text>
            <MessageItem m={m} />
            <Group gap="xs" ml={40}>
              <Button size="compact-xs" loading={approve.isPending && approve.variables?.id === m.id} onClick={() => approve.mutate(m)}>
                Approve and send
              </Button>
              <Button size="compact-xs" variant="light" color="orange" onClick={() => setReturning(m)}>Return with a note</Button>
              {m.bulk_batch_id && (
                <Button size="compact-xs" variant="subtle" loading={approveBatch.isPending}
                  onClick={() => approveBatch.mutate(m.bulk_batch_id!)}>
                  Approve the whole batch ({list.data.filter((x) => x.bulk_batch_id === m.bulk_batch_id).length})
                </Button>
              )}
            </Group>
          </Stack>
        ))}
      </Stack>
      <Modal opened={!!returning} onClose={() => setReturning(null)} title="Return to the author" centered>
        <Stack>
          <Textarea label="What should change?" autosize minRows={3} value={note} onChange={(e) => setNote(e.currentTarget.value)} />
          <Group justify="flex-end">
            <Button disabled={!note.trim()} loading={reject.isPending} onClick={() => returning && reject.mutate(returning)}>Return</Button>
          </Group>
        </Stack>
      </Modal>
    </Card>
  );
}

export function MessagesPage() {
  const { data: me } = useMe();
  const approver = can(me, "message.approve");
  return (
    <>
      <PageHeader title="Messages" description="Your candidate emails and logged messages. Start a new message from a candidate's profile." />
      {approver ? (
        <Tabs defaultValue="mine">
          <Tabs.List mb="md"><Tabs.Tab value="mine">My messages</Tabs.Tab><Tabs.Tab value="approvals">Approvals</Tabs.Tab></Tabs.List>
          <Tabs.Panel value="mine"><MyMessages /></Tabs.Panel>
          <Tabs.Panel value="approvals"><Approvals /></Tabs.Panel>
        </Tabs>
      ) : <MyMessages />}
    </>
  );
}
