import { Alert, Anchor, Badge, Button, Card, Group, Skeleton, Stack, Table, Tabs, Text, Title } from "@mantine/core";
import { IconShieldExclamation } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router";
import { api, type Schemas } from "../api/client";
import { keys } from "../api/queries";
import { can, useMe } from "../auth/session";
import { Deadline, PriorityBadge, StatusBadge } from "../components/Badges";
import { PageHeader } from "../components/PageHeader";
import { roleLabel } from "../layout/AppLayout";
import { formatDateTime } from "../lib/format";
import { AdminView, ManagerView, RecruiterView } from "./reports/DashboardViews";

const MINE = "assigned_to_me=true&status=active&status=on_hold&limit=8";

/** The requirements the signed-in user is currently working on (most urgent first). */
function MyRequirements() {
  const mine = useQuery({
    queryKey: keys.requirements(MINE),
    queryFn: () => api<Schemas["RequirementPageOut"]>("GET", `/requirements?${MINE}`),
  });
  return (
    <Card withBorder padding={0} mt="lg">
      <Group justify="space-between" p="md" pb="xs">
        <Title order={2} size="h5">My requirements</Title>
        <Anchor component={Link} to="/requirements?mine=1" size="sm">View all</Anchor>
      </Group>
      {mine.isPending ? (
        <Stack p="md"><Skeleton h={24} /><Skeleton h={24} /></Stack>
      ) : mine.error ? (
        <Text size="sm" c="red" p="md">Could not load your requirements.</Text>
      ) : mine.data.items.length === 0 ? (
        <Text size="sm" c="dimmed" p="md">Nothing is assigned to you right now.</Text>
      ) : (
        <Table.ScrollContainer minWidth={600}>
          <Table verticalSpacing="sm">
            <Table.Tbody>
              {mine.data.items.map((r) => (
                <Table.Tr key={r.id}>
                  <Table.Td>
                    <Anchor component={Link} to={`/requirements/${r.id}`} size="sm" fw={500}>{r.title}</Anchor>
                    <Text size="xs" c="dimmed">{r.client_name} · {r.code}</Text>
                  </Table.Td>
                  <Table.Td><StatusBadge status={r.status} /></Table.Td>
                  <Table.Td><PriorityBadge priority={r.priority} /></Table.Td>
                  <Table.Td><Deadline date={r.deadline} live /></Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
    </Card>
  );
}

function greeting(): string {
  const hour = new Date().getHours();
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}

function UpcomingInterviews() {
  const list = useQuery({ queryKey: ["interviews", "upcoming"], queryFn: () => api<Schemas["UpcomingOut"][]>("GET", "/interviews/upcoming") });
  if (!list.data || list.data.length === 0) return null;
  return (
    <Card withBorder padding={0} mt="lg">
      <Title order={2} size="h5" p="md" pb="xs">Upcoming interviews</Title>
      <Table verticalSpacing="xs">
        <Table.Tbody>
          {list.data.slice(0, 10).map((u) => (
            <Table.Tr key={u.interview.id}>
              <Table.Td w={190}><Text size="sm">{formatDateTime(u.interview.starts_at)}</Text></Table.Td>
              <Table.Td><Anchor component={Link} to={`/candidates/${u.candidate_id}`} size="sm" fw={500}>{u.candidate_name}</Anchor></Table.Td>
              <Table.Td><Anchor component={Link} to={`/requirements/${u.requirement_id}`} size="sm">{u.requirement_title}</Anchor></Table.Td>
              <Table.Td><Badge size="sm" variant="light">Round {u.interview.round_no}</Badge></Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Card>
  );
}

const VIEWS = [
  { value: "me", label: "My work", permission: "report.view_own" },
  { value: "team", label: "Team", permission: "report.view_team" },
  { value: "company", label: "Company", permission: "report.view_all" },
];

export function DashboardPage() {
  const { data: me } = useMe();
  const [params, setParams] = useSearchParams();
  if (!me) return null;
  const firstName = me.full_name.split(" ")[0];
  const views = VIEWS.filter((v) => can(me, v.permission));
  const preferred = me.roles.includes("admin") ? "company" : me.roles.includes("manager") ? "team" : "me";
  const view = params.get("view") ?? (views.some((v) => v.value === preferred) ? preferred : views[0]?.value);

  return (
    <>
      <PageHeader title={`${greeting()}, ${firstName}`} description={`${roleLabel(me.roles)} · your recruitment workspace.`}
        actions={can(me, "report.view_own") || can(me, "report.view_team") ? <Button component={Link} to="/reports" variant="default">Reports</Button> : undefined} />
      {!me.mfa_enabled && (
        <Alert color="orange" variant="light" icon={<IconShieldExclamation size={18} />} mb="lg" title="Two-step verification is off">
          <Group justify="space-between">
            <Text size="sm">Turn it on to protect candidate data in your account.</Text>
            <Button component={Link} to="/account" size="compact-sm" variant="light" color="orange">Turn it on</Button>
          </Group>
        </Alert>
      )}
      {views.length > 0 && view ? (
        <Tabs value={view} onChange={(v) => v && setParams({ view: v }, { replace: true })} keepMounted={false}>
          {views.length > 1 && (
            <Tabs.List mb="lg">{views.map((v) => <Tabs.Tab key={v.value} value={v.value}>{v.label}</Tabs.Tab>)}</Tabs.List>
          )}
          <Tabs.Panel value="me">
            <RecruiterView />
            {can(me, "requirement.view_assigned") && <UpcomingInterviews />}
          </Tabs.Panel>
          <Tabs.Panel value="team"><ManagerView /></Tabs.Panel>
          <Tabs.Panel value="company"><AdminView /></Tabs.Panel>
        </Tabs>
      ) : (
        can(me, "requirement.view_assigned") && <><UpcomingInterviews /><MyRequirements /></>
      )}
    </>
  );
}
