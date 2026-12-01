import {
  Alert, Anchor, Badge, Button, Card, Group, HoverCard, List, Loader, Modal, Skeleton, Stack, Table, Text, Title, Tooltip,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconInfoCircle, IconPlus, IconSparkles } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api, type Schemas } from "../../api/client";
import { candidateKeys, type Requirement } from "../../api/queries";
import { can, useMe } from "../../auth/session";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { ScoreBadge, ScoreBreakdown } from "../../components/ScoreBreakdown";
import { noticeText, num } from "../../lib/labels";

type Match = Schemas["MatchOut"];

const FLAG: Record<string, { label: string; color: string }> = {
  do_not_contact: { label: "Do not contact", color: "red" },
  not_looking: { label: "Not looking", color: "orange" },
  notice_too_long: { label: "Notice too long", color: "orange" },
  details_not_verified: { label: "Details unverified", color: "gray" },
  declined_offer_before: { label: "Declined an offer before", color: "orange" },
};
const RECOMMENDATION: Record<string, { label: string; color: string }> = {
  strong_review: { label: "Strong: review first", color: "teal" },
  review: { label: "Worth a conversation", color: "blue" },
  weak_match: { label: "Weak match", color: "gray" },
};

function ExplainModal({ requirement, match, onClose }: { requirement: Requirement; match: Match; onClose: () => void }) {
  const explain = useQuery({
    queryKey: ["requirements", "matches", requirement.id, "explain", match.candidate_id],
    queryFn: () => api<Schemas["ExplanationOut"]>("POST", `/requirements/${requirement.id}/matches/${match.candidate_id}/explain`),
    staleTime: Infinity,
    retry: false,
  });
  return (
    <Modal opened onClose={onClose} title={`${match.full_name}: why ${Math.round(match.score.overall)}?`} size="lg" centered>
      <Stack>
        <ScoreBreakdown score={match.score} />
        {explain.isPending ? <Group gap="xs"><Loader size="xs" /><Text size="sm" c="dimmed">Writing an explanation…</Text></Group>
          : explain.error ? <Alert color="orange">{errorMessage(explain.error)}</Alert> : (
          <Stack gap="xs">
            <Group gap="xs">
              <Badge color={RECOMMENDATION[explain.data.recommendation]?.color} variant="light">
                {RECOMMENDATION[explain.data.recommendation]?.label}
              </Badge>
              {!explain.data.ai.live && <Badge color="gray" variant="outline">Built-in rules (AI not configured)</Badge>}
            </Group>
            <Text size="sm">{explain.data.explanation}</Text>
            {explain.data.gaps.length > 0 && (
              <List size="sm">{explain.data.gaps.map((g) => <List.Item key={g}>{g}</List.Item>)}</List>
            )}
            <Text size="xs" c="dimmed">
              A suggestion to help you decide whom to review first. It is not a hiring decision.
            </Text>
          </Stack>
        )}
      </Stack>
    </Modal>
  );
}

/** Spec section 7: search LeadIC's own database first, before external sourcing. */
export function MatchesCard({ requirement }: { requirement: Requirement }) {
  const { data: me } = useMe();
  const qc = useQueryClient();
  const [explaining, setExplaining] = useState<Match | null>(null);
  const matches = useQuery({
    queryKey: ["requirements", "matches", requirement.id],
    queryFn: () => api<Schemas["MatchListOut"]>("GET", `/requirements/${requirement.id}/matches?limit=50`),
  });
  const add = useMutation({
    mutationFn: (candidateId: string) =>
      api("POST", `/requirements/${requirement.id}/applications`, { candidate_id: candidateId, origin: "rediscovered" }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["requirements", "matches", requirement.id] });
      await qc.invalidateQueries({ queryKey: candidateKeys.pipeline(requirement.id) });
      notifications.show({ color: "teal", message: "Added to the pipeline with its match score." });
    },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  const canAdd = can(me, "application.manage");

  return (
    <Card withBorder padding={0}>
      <Group justify="space-between" p="md" pb="xs">
        <Group gap="xs">
          <Title order={2} size="h5">Matches in the LeadIC database</Title>
          <HoverCard width={320} withinPortal>
            <HoverCard.Target><IconInfoCircle size={16} color="var(--mantine-color-gray-6)" /></HoverCard.Target>
            <HoverCard.Dropdown>
              <Text size="xs">
                Scores come from a fixed formula and the weights set by an administrator, not from the AI. Candidates
                already in this pipeline are not shown. Check warnings before contacting anyone.
              </Text>
            </HoverCard.Dropdown>
          </HoverCard>
        </Group>
        {matches.data && <Text size="xs" c="dimmed">{matches.data.considered} profiles considered</Text>}
      </Group>
      {matches.isPending ? <Stack p="md"><Skeleton h={32} /><Skeleton h={32} /></Stack>
        : matches.error ? <ErrorState error={matches.error} onRetry={() => void matches.refetch()} /> : (
        <Table.ScrollContainer minWidth={860}>
          <Table verticalSpacing="sm" highlightOnHover>
            <Table.Thead>
              <Table.Tr>
                <Table.Th w={70}>Score</Table.Th><Table.Th>Candidate</Table.Th><Table.Th>Experience</Table.Th>
                <Table.Th>Before at LeadIC</Table.Th><Table.Th>Warnings</Table.Th><Table.Th w={180} />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {matches.data.items.map((m) => (
                <Table.Tr key={m.candidate_id}>
                  <Table.Td>
                    <HoverCard width={360} withinPortal position="right">
                      <HoverCard.Target><div><ScoreBadge score={m.score.overall} /></div></HoverCard.Target>
                      <HoverCard.Dropdown><ScoreBreakdown score={m.score} /></HoverCard.Dropdown>
                    </HoverCard>
                  </Table.Td>
                  <Table.Td>
                    <Anchor component={Link} to={`/candidates/${m.candidate_id}`} size="sm" fw={500}>{m.full_name}</Anchor>
                    <Text size="xs" c="dimmed" lineClamp={1}>{[m.current_title, m.current_employer].filter(Boolean).join(" · ") || m.code}</Text>
                  </Table.Td>
                  <Table.Td>
                    <Text size="sm">{num(m.total_exp_years) !== null ? `${num(m.total_exp_years)} yrs` : "—"}</Text>
                    <Text size="xs" c="dimmed">Notice {noticeText(m.notice_days)}</Text>
                  </Table.Td>
                  <Table.Td>
                    {m.history.length === 0 ? <Text size="xs" c="dimmed">—</Text> : (
                      <Tooltip multiline w={300} label={m.history.map((h) => `${h.requirement_title} (${h.client_name}): ${h.stage_name}`).join("\n")}>
                        <Text size="xs">{m.history[0]!.client_name}: {m.history[0]!.stage_name}{m.history.length > 1 ? ` +${m.history.length - 1}` : ""}</Text>
                      </Tooltip>
                    )}
                  </Table.Td>
                  <Table.Td>
                    <Group gap={4}>
                      {m.flags.map((f) => <Badge key={f} size="xs" variant="light" color={FLAG[f]?.color ?? "gray"}>{FLAG[f]?.label ?? f}</Badge>)}
                    </Group>
                  </Table.Td>
                  <Table.Td>
                    <Group gap={6} justify="flex-end" wrap="nowrap">
                      <Button size="compact-xs" variant="subtle" leftSection={<IconSparkles size={12} />} onClick={() => setExplaining(m)}>
                        Explain
                      </Button>
                      {canAdd && (
                        <Button size="compact-xs" variant="light" leftSection={<IconPlus size={12} />}
                          disabled={m.flags.includes("do_not_contact")} loading={add.isPending && add.variables === m.candidate_id}
                          onClick={() => add.mutate(m.candidate_id)}>
                          Add
                        </Button>
                      )}
                    </Group>
                  </Table.Td>
                </Table.Tr>
              ))}
              {matches.data.items.length === 0 && (
                <Table.Tr><Table.Td colSpan={6}><Text size="sm" c="dimmed" ta="center" py="md">
                  No plausible candidates in the database yet. Source externally, or add a domain and skills to the requirement.
                </Text></Table.Td></Table.Tr>
              )}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
      {explaining && <ExplainModal requirement={requirement} match={explaining} onClose={() => setExplaining(null)} />}
    </Card>
  );
}
