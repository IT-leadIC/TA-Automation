import { Anchor, Badge, Button, Card, Group, Modal, Skeleton, Stack, Text, Textarea } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api, type Schemas } from "../../api/client";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";
import { ScoreBadge } from "../../components/ScoreBreakdown";
import { formatDateTime } from "../../lib/format";
import { formatDate, inr } from "../../lib/labels";
import { ApplicationDrawer } from "./ApplicationDrawer";

type Item = Schemas["InboxOut"];
const KIND: Record<string, { label: string; color: string }> = {
  shortlist: { label: "Shortlist", color: "blue" }, client_submission: { label: "Client submission", color: "grape" },
  offer: { label: "Offer", color: "teal" },
};

function Detail({ item }: { item: Item }) {
  const d = item.detail as Record<string, string | boolean | null>;
  if (item.approval.kind === "client_submission") {
    return (
      <Stack gap={2}>
        <Text size="xs" c="dimmed">{d.delivery === "email" ? `Email to ${d.contact ?? "client"}` : "Client portal"}{d.include_ctc ? " · includes CTC" : ""}</Text>
        <Text size="sm" style={{ whiteSpace: "pre-wrap" }} lineClamp={6}>{String(d.summary ?? "")}</Text>
      </Stack>
    );
  }
  if (item.approval.kind === "offer") {
    return (
      <Text size="sm">
        {String(d.designation)} · {d.offered_ctc ? inr(String(d.offered_ctc)) : "CTC hidden"}
        {d.expected_ctc ? ` (expected ${inr(String(d.expected_ctc))})` : ""}{d.joining_date ? ` · joining ${formatDate(String(d.joining_date))}` : ""}
      </Text>
    );
  }
  return null;
}

export function ApprovalsPage() {
  const qc = useQueryClient();
  const [open, setOpen] = useState<string | null>(null);
  const [returning, setReturning] = useState<Item | null>(null);
  const [note, setNote] = useState("");
  const list = useQuery({ queryKey: ["approvals"], queryFn: () => api<Item[]>("GET", "/approvals") });
  const decide = useMutation({
    mutationFn: ({ item, approve }: { item: Item; approve: boolean }) =>
      api("POST", `/approvals/${item.approval.id}/decide`, { approve, note: approve ? null : note }),
    onSuccess: async (_d, v) => {
      await qc.invalidateQueries({ queryKey: ["approvals"] });
      await qc.invalidateQueries({ queryKey: ["requirements", "pipeline"] });
      notifications.show({ color: "teal", message: v.approve ? "Approved." : "Returned with your note." });
      setReturning(null); setNote("");
    },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  return (
    <>
      <PageHeader title="Approvals" description="Shortlists, client submissions and offers waiting for your decision. Message approvals are under Messages." />
      {list.isPending ? <Skeleton h={160} /> : list.error ? <ErrorState error={list.error} onRetry={() => void list.refetch()} /> : (
        <Stack>
          {list.data.length === 0 && <Card withBorder padding="lg"><Text size="sm" c="dimmed">Nothing is waiting for you.</Text></Card>}
          {list.data.map((i) => (
            <Card key={i.approval.id} withBorder padding="md">
              <Group justify="space-between" align="flex-start" wrap="nowrap">
                <Stack gap={4} style={{ flex: 1 }}>
                  <Group gap="xs">
                    <Badge variant="light" color={KIND[i.approval.kind]?.color}>{KIND[i.approval.kind]?.label}</Badge>
                    <Anchor size="sm" fw={500} onClick={() => setOpen(i.application_id)}>{i.candidate_name}</Anchor>
                    <Text size="sm" c="dimmed">for</Text>
                    <Anchor component={Link} to={`/requirements/${i.requirement_id}`} size="sm">{i.requirement_title}</Anchor>
                    {i.match_score !== null && <ScoreBadge score={Number(i.match_score)} />}
                  </Group>
                  <Text size="xs" c="dimmed">Requested by {i.approval.requested_by_name ?? "—"} · {formatDateTime(i.approval.created_at)}</Text>
                  {i.approval.note && <Text size="sm">“{i.approval.note}”</Text>}
                  <Detail item={i} />
                </Stack>
                <Group gap="xs" wrap="nowrap">
                  <Button size="xs" variant="light" color="orange" onClick={() => setReturning(i)}>Return</Button>
                  <Button size="xs" loading={decide.isPending && decide.variables?.item.approval.id === i.approval.id && decide.variables.approve}
                    onClick={() => decide.mutate({ item: i, approve: true })}>Approve</Button>
                </Group>
              </Group>
            </Card>
          ))}
        </Stack>
      )}
      <Modal opened={!!returning} onClose={() => setReturning(null)} title="Return to the requester" centered>
        <Stack>
          <Textarea label="What should change?" autosize minRows={3} value={note} onChange={(e) => setNote(e.currentTarget.value)} />
          <Group justify="flex-end">
            <Button disabled={!note.trim()} loading={decide.isPending} onClick={() => returning && decide.mutate({ item: returning, approve: false })}>
              Return
            </Button>
          </Group>
        </Stack>
      </Modal>
      <ApplicationDrawer applicationId={open} onClose={() => setOpen(null)} />
    </>
  );
}
