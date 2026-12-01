import { Badge, Button, Card, Group, Modal, ScrollArea, Select, Stack, Text, Textarea, TextInput } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type Schemas } from "../../api/client";
import type { Application, PipelineStage, Requirement } from "../../api/queries";
import { can, useMe } from "../../auth/session";
import { errorMessage } from "../../components/ErrorState";
import { ScoreBadge } from "../../components/ScoreBreakdown";
import { STAGE_COLOR } from "../../lib/labels";

const CLOSING = new Set(["closed_negative", "closed_neutral"]);

function summarise(results: Record<string, string>, ok: string): string {
  const done = Object.values(results).filter((r) => r === ok).length;
  const failed = Object.values(results).length - done;
  return failed ? `${done} done; ${failed} not: ${[...new Set(Object.values(results).filter((r) => r !== ok))].join(" ")}` : `${done} done.`;
}

function BulkMessageModal({ requirement, ids, onClose }: { requirement: Requirement; ids: string[]; onClose: () => void }) {
  const qc = useQueryClient();
  const templates = useQuery({ queryKey: ["messages", "templates"], queryFn: () => api<Schemas["TemplateOut"][]>("GET", "/message-templates") });
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [templateId, setTemplateId] = useState<string | null>(null);
  const send = useMutation({
    mutationFn: () => api<Schemas["BulkMessageOut"]>("POST", `/requirements/${requirement.id}/bulk-message`,
      { application_ids: ids, subject, body, template_id: templateId }),
    onSuccess: async (r) => {
      await qc.invalidateQueries({ queryKey: ["messages"] });
      notifications.show({ color: "teal", title: "Sent for a manager's approval", message: summarise(r.results, "waiting for approval") });
      onClose();
    },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  const emails = (templates.data ?? []).filter((t) => t.channel === "email");
  return (
    <Modal opened onClose={onClose} title={`Email ${ids.length} candidates`} size="lg" centered>
      <Stack>
        <Text size="sm" c="dimmed">Each candidate gets their own email with the placeholders filled in. A manager approves the batch
          before anything is sent; candidates who cannot be contacted are left out.</Text>
        <Select label="Template" clearable value={templateId} data={emails.map((t) => ({ value: t.id, label: t.name }))}
          onChange={(id) => { setTemplateId(id); const t = emails.find((x) => x.id === id); if (t) { setSubject(t.subject ?? ""); setBody(t.body); } }} />
        <TextInput label="Subject" value={subject} onChange={(e) => setSubject(e.currentTarget.value)} />
        <Textarea label="Message" autosize minRows={6} value={body} onChange={(e) => setBody(e.currentTarget.value)}
          description="Use {{candidate.first_name}}, {{requirement.title}} and the other placeholders." />
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>Cancel</Button>
          <Button disabled={!subject.trim() || !body.trim()} loading={send.isPending} onClick={() => send.mutate()}>Send for approval</Button>
        </Group>
      </Stack>
    </Modal>
  );
}

export function BulkBar({ requirement, stages, selected, onDone }: {
  requirement: Requirement; stages: PipelineStage[]; selected: string[]; onDone: () => void;
}) {
  const { data: me } = useMe();
  const qc = useQueryClient();
  const [stage, setStage] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [messaging, setMessaging] = useState(false);
  const target = stages.find((s) => s.code === stage);
  const needsReason = !!target && CLOSING.has(target.category);
  const move = useMutation({
    mutationFn: () => api<Record<string, string>>("POST", `/requirements/${requirement.id}/applications/bulk-stage`,
      { application_ids: selected, stage, reason: reason || null }),
    onSuccess: async (r) => {
      await qc.invalidateQueries({ queryKey: ["requirements", "pipeline"] });
      notifications.show({ color: "teal", message: summarise(r, "moved") });
      setStage(null); setReason(""); onDone();
    },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  return (
    <Card withBorder padding="xs" bg="var(--mantine-color-blue-0)" mx="md" mb="xs">
      <Group gap="xs" wrap="wrap">
        <Text size="sm" fw={500}>{selected.length} selected</Text>
        <Select size="xs" placeholder="Move to stage…" value={stage} onChange={setStage} w={220}
          data={stages.map((s) => ({ value: s.code, label: s.name,
            disabled: !!s.requires_permission && !can(me, s.requires_permission) }))} />
        {needsReason && <TextInput size="xs" placeholder="Reason (required)" value={reason} onChange={(e) => setReason(e.currentTarget.value)} />}
        <Button size="xs" disabled={!stage || (needsReason && !reason.trim())} loading={move.isPending} onClick={() => move.mutate()}>Move</Button>
        {can(me, "message.draft") && <Button size="xs" variant="light" onClick={() => setMessaging(true)}>Email…</Button>}
        <Button size="xs" variant="subtle" onClick={onDone}>Clear</Button>
      </Group>
      {messaging && <BulkMessageModal requirement={requirement} ids={selected} onClose={() => { setMessaging(false); onDone(); }} />}
    </Card>
  );
}

export function PipelineBoard({ apps, stages, onOpen }: { apps: Application[]; stages: PipelineStage[]; onOpen: (id: string) => void }) {
  // Stages with candidates, plus the main milestones so the board keeps its shape.
  const milestones = new Set(["new", "recruiter_review", "initial_screening", "manager_approval", "client_submitted",
    "interview_scheduled", "selected", "offer_released", "joined"]);
  const columns = stages.filter((s) => milestones.has(s.code) || apps.some((a) => a.stage.code === s.code));
  return (
    <ScrollArea type="auto" offsetScrollbars px="md" pb="md">
      <Group align="flex-start" wrap="nowrap" gap="sm">
        {columns.map((s) => {
          const here = apps.filter((a) => a.stage.code === s.code);
          return (
            <Stack key={s.code} w={220} miw={220} gap={6} p="xs" bg="var(--mantine-color-gray-0)" style={{ borderRadius: 6 }}>
              <Group justify="space-between" wrap="nowrap">
                <Text size="xs" fw={600} lineClamp={1}>{s.name}</Text>
                <Badge size="xs" variant="light" color={STAGE_COLOR[s.category]}>{here.length}</Badge>
              </Group>
              {here.map((a) => (
                <Card key={a.id} withBorder padding={8} style={{ cursor: "pointer" }} onClick={() => onOpen(a.id)}>
                  <Group justify="space-between" wrap="nowrap" gap={4}>
                    <Text size="sm" fw={500} lineClamp={1}>{a.candidate.full_name}</Text>
                    {a.match_score !== null && <ScoreBadge score={Number(a.match_score)} />}
                  </Group>
                  <Text size="xs" c="dimmed" lineClamp={1}>{a.candidate.current_title ?? a.candidate.code}</Text>
                  {a.candidate.do_not_contact && <Badge size="xs" color="red" variant="light">Do not contact</Badge>}
                </Card>
              ))}
              {here.length === 0 && <Text size="xs" c="dimmed" ta="center">—</Text>}
            </Stack>
          );
        })}
      </Group>
    </ScrollArea>
  );
}
