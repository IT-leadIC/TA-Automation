import {
  Anchor, Badge, Button, Card, Grid, Group, SimpleGrid, Skeleton, Spoiler, Stack, Text, Timeline, Title,
} from "@mantine/core";
import { IconArrowLeft, IconPencil } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link, useParams } from "react-router";
import { api, type Schemas } from "../../api/client";
import { keys, type Requirement } from "../../api/queries";
import { can, useMe } from "../../auth/session";
import { Deadline, PriorityBadge, StatusBadge } from "../../components/Badges";
import { ErrorState } from "../../components/ErrorState";
import { formatDateTime } from "../../lib/format";
import { ctcRange, EMPLOYMENT, experienceRange, num, SKILL_CATEGORY, STATUS, WORK_MODE } from "../../lib/labels";
import { AssignmentsCard } from "./AssignmentsCard";
import { DocumentsCard } from "./DocumentsCard";
import { MatchesCard } from "./MatchesCard";
import { PipelineCard } from "./PipelineCard";
import { SourcingCard } from "./SourcingCard";
import { StatusActions } from "./RequirementActions";

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <Text size="xs" c="dimmed">{label}</Text>
      <Text size="sm" component="div">{children}</Text>
    </div>
  );
}

function SkillsCard({ r }: { r: Requirement }) {
  const groups = [
    { title: "Mandatory", items: r.skills.filter((s) => s.importance === "mandatory"), color: "leadic" },
    { title: "Preferred", items: r.skills.filter((s) => s.importance === "preferred"), color: "gray" },
  ];
  return (
    <Card withBorder padding="lg">
      <Title order={2} size="h5" mb="sm">Skills</Title>
      {r.skills.length === 0 ? (
        <Text size="sm" c="orange">No skills yet. Add at least one mandatory skill before activating.</Text>
      ) : (
        <Stack gap="sm">
          {groups.filter((g) => g.items.length).map((g) => (
            <div key={g.title}>
              <Text size="xs" c="dimmed" mb={4}>{g.title}</Text>
              <Group gap={6}>
                {g.items.map((s) => (
                  <Badge key={s.skill_id} color={g.color} variant={g.title === "Mandatory" ? "filled" : "light"} tt="none"
                    size="lg" title={SKILL_CATEGORY[s.category]}>
                    {s.name}{num(s.min_years) ? ` · ${num(s.min_years)}+ yrs` : ""}
                  </Badge>
                ))}
              </Group>
            </div>
          ))}
        </Stack>
      )}
    </Card>
  );
}

function HistoryCard({ id }: { id: string }) {
  const history = useQuery({
    queryKey: keys.history(id),
    queryFn: () => api<Schemas["HistoryOut"][]>("GET", `/requirements/${id}/history`),
  });
  return (
    <Card withBorder padding="lg">
      <Title order={2} size="h5" mb="md">History</Title>
      {history.isPending ? <Skeleton h={80} /> : history.error ? <Text size="sm" c="red">Could not load history.</Text> : (
        <Timeline bulletSize={12} lineWidth={2} active={history.data.length}>
          {[...history.data].reverse().map((h, i) => (
            <Timeline.Item key={i} title={<Text size="sm" fw={500}>{STATUS[h.to_status]?.label ?? h.to_status}</Text>}>
              {h.reason && <Text size="sm">{h.reason}</Text>}
              <Text size="xs" c="dimmed">{h.changed_by_name ?? "System"} · {formatDateTime(h.changed_at)}</Text>
            </Timeline.Item>
          ))}
        </Timeline>
      )}
    </Card>
  );
}

export function RequirementDetailPage() {
  const { requirementId = "" } = useParams();
  const { data: me } = useMe();
  const query = useQuery({
    queryKey: keys.requirement(requirementId),
    queryFn: () => api<Requirement>("GET", `/requirements/${requirementId}`),
  });

  if (query.isPending) return <Stack><Skeleton h={40} w={360} /><Skeleton h={300} /></Stack>;
  if (query.error) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;
  const r = query.data;
  const canManage = can(me, "requirement.manage");
  const live = r.status === "active" || r.status === "on_hold";
  const editable = r.status === "draft" || live;

  return (
    <>
      <Anchor component={Link} to="/requirements" size="sm" c="dimmed">
        <Group gap={4}><IconArrowLeft size={14} /> Requirements</Group>
      </Anchor>
      <Group justify="space-between" align="flex-start" my="md" wrap="wrap" gap="md">
        <div>
          <Group gap="sm">
            <Title order={1} size="h2">{r.title}</Title>
            <StatusBadge status={r.status} />
            <PriorityBadge priority={r.priority} />
          </Group>
          <Text c="dimmed" size="sm">
            {r.code} · {can(me, "client.view")
              ? <Anchor component={Link} to={`/clients/${r.client_id}`} size="sm">{r.client_name}</Anchor>
              : r.client_name}
          </Text>
        </div>
        {canManage && (
          <Group gap="sm">
            {editable && (
              <Button variant="default" leftSection={<IconPencil size={16} />} component={Link}
                to={`/requirements/${r.id}/edit`}>
                Edit
              </Button>
            )}
            <StatusActions requirement={r} />
          </Group>
        )}
      </Group>

      <Grid gap="lg">
        <Grid.Col span={{ base: 12, lg: 8 }}>
          <Stack gap="lg">
            <Card withBorder padding="lg">
              <SimpleGrid cols={{ base: 2, sm: 3, md: 4 }} spacing="md">
                <Fact label="Domain">{r.domain_name ?? "—"}{r.subdomain_name ? ` · ${r.subdomain_name}` : ""}</Fact>
                <Fact label="Experience">{experienceRange(r.exp_min, r.exp_max)}</Fact>
                <Fact label="CTC (annual)">{ctcRange(r.ctc_min, r.ctc_max)}</Fact>
                <Fact label="Openings">{r.vacancies}</Fact>
                <Fact label="Locations">{r.locations.length ? r.locations.join(", ") : "—"}</Fact>
                <Fact label="Work mode">{WORK_MODE[r.work_mode] ?? r.work_mode}</Fact>
                <Fact label="Employment">{EMPLOYMENT[r.employment_type] ?? r.employment_type}</Fact>
                <Fact label="Notice period">{r.notice_max_days === null ? "Any" : `Up to ${r.notice_max_days} days`}</Fact>
                <Fact label="Deadline"><Deadline date={r.deadline} live={live} /></Fact>
                <Fact label="Sourcing target">{r.sourcing_target ?? "—"}</Fact>
                <Fact label="Education">{r.education ?? "—"}</Fact>
                <Fact label="Created">{r.created_by_name ?? "—"}, {formatDateTime(r.created_at)}</Fact>
              </SimpleGrid>
            </Card>
            {r.status !== "draft" && <PipelineCard requirement={r} />}
            {(r.status === "active" || r.status === "on_hold") && can(me, "candidate.view") && <MatchesCard requirement={r} />}
            {(r.status === "active" || r.status === "on_hold") && can(me, "sourcing.run") && <SourcingCard requirement={r} />}
            <SkillsCard r={r} />
            <Card withBorder padding="lg">
              <Title order={2} size="h5" mb="sm">Job description</Title>
              {r.jd_text ? (
                <Spoiler maxHeight={240} showLabel="Show all" hideLabel="Show less">
                  <Text size="sm" style={{ whiteSpace: "pre-wrap" }}>{r.jd_text}</Text>
                </Spoiler>
              ) : (
                <Text size="sm" c="dimmed">No description yet. Upload the JD file or paste it on the edit page.</Text>
              )}
            </Card>
            {r.internal_notes && (
              <Card withBorder padding="lg">
                <Group gap="xs" mb="sm">
                  <Title order={2} size="h5">Internal notes</Title>
                  <Badge size="xs" variant="light" color="gray">LeadIC only</Badge>
                </Group>
                <Text size="sm" style={{ whiteSpace: "pre-wrap" }}>{r.internal_notes}</Text>
              </Card>
            )}
          </Stack>
        </Grid.Col>
        <Grid.Col span={{ base: 12, lg: 4 }}>
          <Stack gap="lg">
            <AssignmentsCard requirement={r} canAssign={can(me, "requirement.assign")} />
            <DocumentsCard requirement={r} canUpload={canManage} />
            <HistoryCard id={r.id} />
          </Stack>
        </Grid.Col>
      </Grid>
    </>
  );
}
