import { Button, Card, Group, SegmentedControl, Skeleton, Stack, Switch, Table, Text, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type Schemas } from "../../api/client";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";
import { NoticeRow, useOpenNotice } from "./NotificationBell";

type Choice = Schemas["ChoiceOut"];

function Choices() {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["notifications", "preferences"], queryFn: () => api<Choice[]>("GET", "/notifications/preferences") });
  const save = useMutation({
    mutationFn: (c: Choice) => api<Choice[]>("PUT", "/notifications/preferences", [{ code: c.code, in_app: c.in_app, email: c.email }]),
    onSuccess: (data) => qc.setQueryData(["notifications", "preferences"], data),
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  if (list.isPending) return <Skeleton h={240} />;
  if (list.error) return <ErrorState error={list.error} onRetry={() => void list.refetch()} />;
  return (
    <Card withBorder padding="lg">
      <Title order={2} size="h5">What you receive</Title>
      <Text size="sm" c="dimmed" mb="md">Email is offered only for the kinds your administrator has approved for email.</Text>
      <Table verticalSpacing="sm">
        <Table.Thead>
          <Table.Tr><Table.Th>Notification</Table.Th><Table.Th w={90}>In the app</Table.Th><Table.Th w={90}>Email</Table.Th></Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {list.data.map((c) => (
            <Table.Tr key={c.code} opacity={c.enabled ? 1 : 0.5}>
              <Table.Td>
                <Text size="sm" fw={500}>{c.label}</Text>
                <Text size="xs" c="dimmed">{c.enabled ? c.description : "Switched off for everyone by your administrator."}</Text>
              </Table.Td>
              <Table.Td>
                <Switch aria-label={`${c.label} in the app`} checked={c.in_app} disabled={!c.enabled}
                  onChange={(e) => save.mutate({ ...c, in_app: e.currentTarget.checked })} />
              </Table.Td>
              <Table.Td>
                <Switch aria-label={`${c.label} by email`} checked={c.email_allowed && c.email} disabled={!c.enabled || !c.email_allowed}
                  onChange={(e) => save.mutate({ ...c, email: e.currentTarget.checked })} />
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Card>
  );
}

export function NotificationsPage() {
  const qc = useQueryClient();
  const [show, setShow] = useState("all");
  const open = useOpenNotice();
  const list = useQuery({
    queryKey: ["notifications", "page", show],
    queryFn: () => api<Schemas["NotificationList"]>("GET", `/notifications?limit=100${show === "unread" ? "&unread_only=true" : ""}`),
  });
  const readAll = useMutation({
    mutationFn: () => api("POST", "/notifications/read-all"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications"] }),
  });
  const unread = list.data?.unread ?? 0;
  return (
    <>
      <PageHeader title="Notifications" description="Assignments, approvals, interviews, follow-ups and deadlines that need you."
        actions={<Button variant="default" disabled={!unread} loading={readAll.isPending} onClick={() => readAll.mutate()}>Mark all read</Button>} />
      <Stack gap="lg">
        <Card withBorder padding="md">
          <Group mb="sm">
            <SegmentedControl size="xs" value={show} onChange={setShow}
              data={[{ value: "all", label: "All" }, { value: "unread", label: unread ? `Unread (${unread})` : "Unread" }]} />
          </Group>
          {list.isPending ? <Skeleton h={160} /> : list.error ? <ErrorState error={list.error} onRetry={() => void list.refetch()} /> : (
            <Stack gap={2}>
              {list.data.items.map((n) => <NoticeRow key={n.id} n={n} onOpen={(x) => open(x)} />)}
              {list.data.items.length === 0 && (
                <Text size="sm" c="dimmed" ta="center" py="lg">{show === "unread" ? "You are all caught up." : "No notifications yet."}</Text>
              )}
            </Stack>
          )}
        </Card>
        <Choices />
      </Stack>
    </>
  );
}
