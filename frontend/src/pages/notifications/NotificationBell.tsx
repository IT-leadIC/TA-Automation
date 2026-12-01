import { ActionIcon, Anchor, Box, Group, Indicator, Popover, ScrollArea, Skeleton, Stack, Text, UnstyledButton } from "@mantine/core";
import { IconBell } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, type Schemas } from "../../api/client";
import { formatDateTime } from "../../lib/format";

export type Notice = Schemas["NotificationOut"];
type List = Schemas["NotificationList"];

/** Marks a notice read and opens its link. Shared by the bell and the notifications page. */
export function useOpenNotice() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const read = useMutation({
    mutationFn: (id: string) => api("POST", `/notifications/${id}/read`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications"] }),
  });
  return (n: Notice, after?: () => void) => {
    if (!n.read_at) read.mutate(n.id);
    after?.();
    if (n.link) void navigate(n.link);
  };
}

export function NoticeRow({ n, onOpen }: { n: Notice; onOpen: (n: Notice) => void }) {
  return (
    <UnstyledButton onClick={() => onOpen(n)} w="100%" p="xs" style={{ borderRadius: "var(--mantine-radius-sm)" }}
      bg={n.read_at ? undefined : "var(--mantine-color-blue-0)"}>
      <Group gap="xs" wrap="nowrap" align="flex-start">
        <Box w={8} h={8} mt={6} style={{ borderRadius: 4, flexShrink: 0 }} bg={n.read_at ? "transparent" : "blue"} aria-hidden />
        <Stack gap={2} style={{ minWidth: 0 }}>
          <Text size="sm" fw={n.read_at ? 400 : 600}>{n.title}</Text>
          {n.body && <Text size="xs" c="dimmed" lineClamp={2}>{n.body}</Text>}
          <Text size="xs" c="dimmed">{formatDateTime(n.created_at)}</Text>
        </Stack>
      </Group>
    </UnstyledButton>
  );
}

export function NotificationBell() {
  const qc = useQueryClient();
  const [opened, setOpened] = useState(false);
  const open = useOpenNotice();
  const unread = useQuery({
    queryKey: ["notifications", "unread"],
    queryFn: () => api<Schemas["UnreadOut"]>("GET", "/notifications/unread"),
    refetchInterval: 60_000,
  });
  const latest = useQuery({
    queryKey: ["notifications", "latest"],
    queryFn: () => api<List>("GET", "/notifications?limit=8"),
    enabled: opened,
  });
  const readAll = useMutation({
    mutationFn: () => api("POST", "/notifications/read-all"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications"] }),
  });
  const count = unread.data?.unread ?? 0;
  return (
    <Indicator label={count > 99 ? "99+" : count} size={16} disabled={count === 0} offset={4}>
    <Popover opened={opened} onChange={setOpened} position="bottom-end" width={360} shadow="md">
      {/* The popup attributes belong on the button, not on the badge wrapper (accessibility). */}
      <Popover.Target>
        <ActionIcon variant="subtle" color="gray" size="lg" onClick={() => setOpened((o) => !o)}
          aria-label={count ? `Notifications, ${count} unread` : "Notifications"}>
          <IconBell size={20} stroke={1.6} />
        </ActionIcon>
      </Popover.Target>
      <Popover.Dropdown p="xs">
        <Group justify="space-between" px="xs" mb={4}>
          <Text fw={600} size="sm">Notifications</Text>
          {count > 0 && <Anchor size="xs" component="button" onClick={() => readAll.mutate()}>Mark all read</Anchor>}
        </Group>
        <ScrollArea.Autosize mah={420}>
          {latest.isPending ? <Skeleton h={120} /> : (
            <Stack gap={2}>
              {(latest.data?.items ?? []).map((n) => <NoticeRow key={n.id} n={n} onOpen={(x) => open(x, () => setOpened(false))} />)}
              {latest.data?.items.length === 0 && <Text size="sm" c="dimmed" ta="center" py="md">Nothing new.</Text>}
            </Stack>
          )}
        </ScrollArea.Autosize>
        <Anchor component={Link} to="/notifications" size="xs" display="block" ta="center" mt="xs" onClick={() => setOpened(false)}>
          See all and choose what you receive
        </Anchor>
      </Popover.Dropdown>
    </Popover>
    </Indicator>
  );
}
