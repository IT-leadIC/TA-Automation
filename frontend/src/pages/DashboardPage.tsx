import { Anchor, Badge, Button, Card, Group, SimpleGrid, Skeleton, Stack, Table, Text, ThemeIcon, Title } from "@mantine/core";
import { IconShieldCheck, IconShieldExclamation, IconUserCircle } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { api, type Schemas } from "../api/client";
import { keys } from "../api/queries";
import { can, useMe } from "../auth/session";
import { Deadline, PriorityBadge, StatusBadge } from "../components/Badges";
import { PageHeader } from "../components/PageHeader";
import { roleLabel } from "../layout/AppLayout";
import { formatDateTime } from "../lib/format";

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

export function DashboardPage() {
  const { data: me } = useMe();
  if (!me) return null;
  const firstName = me.full_name.split(" ")[0];

  return (
    <>
      <PageHeader title={`${greeting()}, ${firstName}`} description="Your recruitment workspace." />
      <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
        <Card withBorder padding="lg">
          <Group gap="sm" mb="sm">
            <ThemeIcon variant="light" size="lg">
              <IconUserCircle size={20} />
            </ThemeIcon>
            <Title order={3} size="h5">
              Your access
            </Title>
          </Group>
          <Text size="sm">{roleLabel(me.roles)}</Text>
          <Text size="xs" c="dimmed" mt={4}>
            {me.permissions.length} permissions. Ask an administrator if you need more access.
          </Text>
        </Card>

        <Card withBorder padding="lg">
          <Group gap="sm" mb="sm">
            <ThemeIcon variant="light" size="lg" color={me.mfa_enabled ? "teal" : "orange"}>
              {me.mfa_enabled ? <IconShieldCheck size={20} /> : <IconShieldExclamation size={20} />}
            </ThemeIcon>
            <Title order={3} size="h5">
              Account security
            </Title>
          </Group>
          <Stack gap={6} align="flex-start">
            <Badge color={me.mfa_enabled ? "teal" : "orange"} variant="light">
              Two-step verification {me.mfa_enabled ? "on" : "off"}
            </Badge>
            {!me.mfa_enabled && (
              <Button component={Link} to="/account" size="compact-sm" variant="light">
                Turn it on
              </Button>
            )}
          </Stack>
        </Card>
      </SimpleGrid>
      {can(me, "requirement.view_assigned") && <UpcomingInterviews />}
      {can(me, "requirement.view_assigned") && <MyRequirements />}
    </>
  );
}
