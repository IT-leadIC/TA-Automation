import {
  Alert, Anchor, Badge, Button, Card, Checkbox, Group, Menu, Modal, SegmentedControl, Select, Stack, Table, Text, Textarea,
  Title,
} from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { IconAlertCircle, IconChevronDown, IconPlus } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api, type Schemas } from "../../api/client";
import { type Application, candidateKeys, type PipelineStage, type Requirement, useStages } from "../../api/queries";
import { can, useMe } from "../../auth/session";
import { errorMessage } from "../../components/ErrorState";
import { ScoreBadge } from "../../components/ScoreBreakdown";
import { formatDateTime } from "../../lib/format";
import { noticeText, num, STAGE_COLOR } from "../../lib/labels";
import { ApplicationDrawer } from "../hiring/ApplicationDrawer";
import { BulkBar, PipelineBoard } from "../hiring/PipelineExtras";

const CLOSING = new Set(["closed_negative", "closed_neutral"]);

function AddCandidateModal({ requirement, onClose }: { requirement: Requirement; onClose: () => void }) {
  const qc = useQueryClient();
  const [q, setQ] = useState("");
  const [debounced] = useDebouncedValue(q.trim(), 250);
  const [candidateId, setCandidateId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const results = useQuery({
    queryKey: candidateKeys.list(`picker:${debounced}`),
    queryFn: () => api<Schemas["CandidatePageOut"]>("GET", `/candidates?${new URLSearchParams({ q: debounced, limit: "20" })}`),
    enabled: debounced.length >= 2,
  });
  const add = useMutation({
    mutationFn: () => api("POST", `/requirements/${requirement.id}/applications`, { candidate_id: candidateId, origin: "rediscovered" }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: candidateKeys.pipeline(requirement.id) });
      notifications.show({ color: "teal", message: "Candidate added to the pipeline." });
      onClose();
    },
    onError: (err) => setError(errorMessage(err)),
  });
  return (
    <Modal opened onClose={onClose} title="Add a candidate from the database" centered size="lg">
      <Stack>
        {error && <Alert color="red" icon={<IconAlertCircle size={18} />} role="alert">{error}</Alert>}
        <Select label="Candidate" placeholder="Search name, skills, employer…" searchable data-autofocus value={candidateId}
          searchValue={q} onSearchChange={setQ} onChange={setCandidateId} filter={({ options: o }) => o}
          nothingFoundMessage={debounced.length < 2 ? "Type at least 2 characters" : "No match. Add the candidate first."}
          data={(results.data?.items ?? []).map((c) => ({
            value: c.id,
            label: `${c.full_name} · ${[c.current_title, c.current_employer].filter(Boolean).join(", ") || c.code}`,
          }))} />
        <Text size="xs" c="dimmed">
          New to LeadIC? <Anchor component={Link} to="/candidates/new" size="xs">Add the candidate</Anchor> first, then add them here.
        </Text>
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>Cancel</Button>
          <Button disabled={!candidateId} loading={add.isPending} onClick={() => { setError(null); add.mutate(); }}>Add</Button>
        </Group>
      </Stack>
    </Modal>
  );
}

function MoveModal({ app, stage, onClose }: { app: Application; stage: PipelineStage; onClose: () => void }) {
  const qc = useQueryClient();
  const [reason, setReason] = useState("");
  const needsReason = CLOSING.has(stage.category);
  const move = useMutation({
    mutationFn: () => api("POST", `/applications/${app.id}/stage`, { stage: stage.code, reason: reason.trim() || null }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["requirements", "pipeline"] });
      await qc.invalidateQueries({ queryKey: candidateKeys.part(app.candidate.id, "applications") });
      onClose();
    },
    onError: (err) => notifications.show({ color: "red", title: "Stage not changed", message: errorMessage(err) }),
  });
  return (
    <Modal opened onClose={onClose} title={`${app.candidate.full_name}: ${stage.name}`} centered>
      <Stack>
        <Textarea label={needsReason ? "Reason" : "Note (optional)"} required={needsReason} autosize minRows={2} maxLength={500}
          description="Kept in the candidate's history for this requirement." value={reason}
          onChange={(e) => setReason(e.currentTarget.value)} data-autofocus />
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>Cancel</Button>
          <Button loading={move.isPending} disabled={needsReason && !reason.trim()} onClick={() => move.mutate()}>Move</Button>
        </Group>
      </Stack>
    </Modal>
  );
}

export function PipelineCard({ requirement }: { requirement: Requirement }) {
  const { data: me } = useMe();
  const stages = useStages();
  const [view, setView] = useState<"open" | "all" | "board">("open");
  // The open application lives in the address (?application=…), so notifications can link straight to it.
  const [params, setParams] = useSearchParams();
  const openApp = params.get("application");
  const setOpenApp = (id: string | null) => setParams((p) => {
    const next = new URLSearchParams(p);
    if (id) next.set("application", id); else next.delete("application");
    return next;
  }, { replace: true });
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [adding, setAdding] = useState(false);
  const [moving, setMoving] = useState<{ app: Application; stage: PipelineStage } | null>(null);
  const pipeline = useQuery({
    queryKey: candidateKeys.pipeline(requirement.id),
    queryFn: () => api<Application[]>("GET", `/requirements/${requirement.id}/applications`),
  });
  const canMove = can(me, "application.manage");
  const live = requirement.status === "active" || requirement.status === "on_hold";
  const order = useMemo(() => new Map((stages.data ?? []).map((s, i) => [s.code, i])), [stages.data]);
  const rows = (pipeline.data ?? [])
    .filter((a) => view !== "open" || !["success", "closed_negative", "closed_neutral"].includes(a.stage.category))
    .sort((a, b) => (order.get(b.stage.code) ?? 0) - (order.get(a.stage.code) ?? 0));
  const counts = (pipeline.data ?? []).reduce<Record<string, number>>((acc, a) => {
    acc[a.stage.category] = (acc[a.stage.category] ?? 0) + 1;
    return acc;
  }, {});

  return (
    <Card withBorder padding={0}>
      <Group justify="space-between" p="md" pb="xs" wrap="wrap">
        <Group gap="sm">
          <Title order={2} size="h5">Pipeline</Title>
          <Text size="sm" c="dimmed">
            {(pipeline.data ?? []).length} candidates · {counts.success ?? 0} joined
          </Text>
        </Group>
        <Group gap="sm">
          <SegmentedControl size="xs" value={view} onChange={(v) => setView(v as "open" | "all" | "board")}
            data={[{ value: "open", label: "In progress" }, { value: "all", label: "All" }, { value: "board", label: "Board" }]} />
          {canMove && live && (
            <Button size="compact-sm" variant="light" leftSection={<IconPlus size={14} />} onClick={() => setAdding(true)}>
              Add candidate
            </Button>
          )}
        </Group>
      </Group>
      {selected.size > 0 && canMove && (
        <BulkBar requirement={requirement} stages={stages.data ?? []} selected={[...selected]} onDone={() => setSelected(new Set())} />
      )}
      {view === "board" ? (
        <PipelineBoard apps={pipeline.data ?? []} stages={stages.data ?? []} onOpen={setOpenApp} />
      ) : (
      <Table.ScrollContainer minWidth={720}>
        <Table verticalSpacing="sm" highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              {canMove && <Table.Th w={36}>
                <Checkbox aria-label="Select all" checked={rows.length > 0 && rows.every((a) => selected.has(a.id))}
                  onChange={(e) => setSelected(e.currentTarget.checked ? new Set(rows.map((a) => a.id)) : new Set())} />
              </Table.Th>}
              <Table.Th>Candidate</Table.Th><Table.Th>Experience</Table.Th><Table.Th>Notice</Table.Th>
              <Table.Th>Stage</Table.Th><Table.Th>Match</Table.Th><Table.Th>Recruiter</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {rows.map((a) => (
              <Table.Tr key={a.id}>
                {canMove && <Table.Td>
                  <Checkbox aria-label={`Select ${a.candidate.full_name}`} checked={selected.has(a.id)}
                    onChange={(e) => { const next = new Set(selected); if (e.currentTarget.checked) next.add(a.id); else next.delete(a.id); setSelected(next); }} />
                </Table.Td>}
                <Table.Td>
                  <Group gap={6}>
                    <Button size="compact-xs" variant="subtle" onClick={() => setOpenApp(a.id)}>Open</Button>
                    <Anchor component={Link} to={`/candidates/${a.candidate.id}`} size="sm" fw={500}>{a.candidate.full_name}</Anchor>
                    {a.candidate.do_not_contact && <Badge size="xs" color="red" variant="light">Do not contact</Badge>}
                  </Group>
                  <Text size="xs" c="dimmed" lineClamp={1}>
                    {[a.candidate.current_title, a.candidate.current_employer].filter(Boolean).join(" · ") || a.candidate.code}
                  </Text>
                </Table.Td>
                <Table.Td><Text size="sm">{num(a.candidate.total_exp_years) !== null ? `${num(a.candidate.total_exp_years)} yrs` : "—"}</Text></Table.Td>
                <Table.Td><Text size="sm">{noticeText(a.candidate.notice_days)}</Text></Table.Td>
                <Table.Td>
                  {canMove && requirement.status !== "cancelled" ? (
                    <Menu position="bottom-start" withinPortal shadow="md" width={240}>
                      <Menu.Target>
                        <Button size="compact-xs" variant="light" color={STAGE_COLOR[a.stage.category]}
                          rightSection={<IconChevronDown size={12} />}>{a.stage.name}</Button>
                      </Menu.Target>
                      <Menu.Dropdown mah={360} style={{ overflowY: "auto" }}>
                        {(stages.data ?? []).filter((s) => s.code !== a.stage.code).map((s) => {
                          const blocked = !!s.requires_permission && !can(me, s.requires_permission);
                          return (
                            <Menu.Item key={s.code} disabled={blocked} onClick={() => setMoving({ app: a, stage: s })}
                              color={CLOSING.has(s.category) ? "red" : undefined}>
                              {s.name}{blocked ? " (needs approval rights)" : ""}
                            </Menu.Item>
                          );
                        })}
                      </Menu.Dropdown>
                    </Menu>
                  ) : (
                    <Badge color={STAGE_COLOR[a.stage.category]} variant="light" tt="none">{a.stage.name}</Badge>
                  )}
                  <Text size="xs" c="dimmed">{formatDateTime(a.stage_changed_at)}</Text>
                </Table.Td>
                <Table.Td>{a.match_score !== null ? <ScoreBadge score={Number(a.match_score)} /> : <Text size="xs" c="dimmed">—</Text>}</Table.Td>
                <Table.Td><Text size="sm">{a.recruiter_name ?? "—"}</Text></Table.Td>
              </Table.Tr>
            ))}
            {rows.length === 0 && (
              <Table.Tr><Table.Td colSpan={canMove ? 7 : 6}>
                <Text size="sm" c="dimmed" ta="center" py="md">
                  {(pipeline.data ?? []).length ? "No candidates in progress." : "No candidates yet. Search the database first."}
                </Text>
              </Table.Td></Table.Tr>
            )}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      )}
      <ApplicationDrawer applicationId={openApp} onClose={() => setOpenApp(null)} />
      {adding && <AddCandidateModal requirement={requirement} onClose={() => setAdding(false)} />}
      {moving && <MoveModal app={moving.app} stage={moving.stage} onClose={() => setMoving(null)} />}
    </Card>
  );
}
