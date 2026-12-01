import { Badge, Button, Card, Code, Group, Skeleton, Stack, Table, Text, TextInput, Tooltip } from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import { IconDownload } from "@tabler/icons-react";
import { useInfiniteQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api, downloadUrl, type Schemas } from "../../api/client";
import { ErrorState } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";
import { formatDateTime } from "../../lib/format";

type Page = Schemas["AuditPageOut"];

function actionColor(action: string): string {
  if (action.includes("failed") || action.includes("reset") || action.includes("revoked")) return "orange";
  if (action.startsWith("auth.")) return "blue";
  return "grape";
}

function Change({ before, after }: { before: unknown; after: unknown }) {
  if (!before && !after) return <Text size="xs" c="dimmed">—</Text>;
  const text = JSON.stringify({ ...(before ? { before } : {}), ...(after ? { after } : {}) });
  return (
    <Tooltip label={<Code block>{JSON.stringify({ before, after }, null, 2)}</Code>} multiline maw={420} withinPortal>
      <Text size="xs" c="dimmed" lineClamp={1} maw={280} style={{ fontFamily: "var(--mantine-font-family-monospace)" }}>
        {text}
      </Text>
    </Tooltip>
  );
}

function isoDay(offset: number): string {
  const d = new Date();
  d.setDate(d.getDate() + offset);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function AuditPage() {
  const [action, setAction] = useState("");
  const [debounced] = useDebouncedValue(action.trim(), 300);
  const [from, setFrom] = useState(() => isoDay(-30));
  const [to, setTo] = useState(() => isoDay(0));

  const audit = useInfiniteQuery({
    queryKey: ["admin", "audit", debounced],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => {
      const params = new URLSearchParams({ limit: "50" });
      if (pageParam) params.set("before", pageParam);
      if (debounced) params.set("action", debounced);
      return api<Page>("GET", `/admin/audit?${params}`);
    },
    getNextPageParam: (last) => last.next_cursor ?? null,
  });

  const rows = audit.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <>
      <PageHeader title="Audit log" description="Every sign-in and administrative change. Entries cannot be edited or deleted." />
      <Card withBorder padding={0}>
        <Group p="md">
          <TextInput placeholder="Filter by action, e.g. auth. or user." value={action}
            onChange={(e) => setAction(e.currentTarget.value)} w={320} aria-label="Filter by action" />
          <Group gap="xs" ml="auto" align="flex-end">
            <TextInput type="date" aria-label="Export from" value={from} max={to} onChange={(e) => e.currentTarget.value && setFrom(e.currentTarget.value)} />
            <TextInput type="date" aria-label="Export to" value={to} min={from} onChange={(e) => e.currentTarget.value && setTo(e.currentTarget.value)} />
            <Button component="a" variant="default" leftSection={<IconDownload size={16} />}
              href={downloadUrl(`/admin/audit/export?${new URLSearchParams({ start: from, end: to, ...(debounced ? { action: debounced } : {}) })}`)}>
              Download CSV
            </Button>
          </Group>
        </Group>
        {audit.isPending ? (
          <Stack p="md"><Skeleton h={28} /><Skeleton h={28} /><Skeleton h={28} /></Stack>
        ) : audit.error ? (
          <ErrorState error={audit.error} onRetry={() => void audit.refetch()} />
        ) : (
          <>
            <Table.ScrollContainer minWidth={860}>
              <Table verticalSpacing="xs" striped>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>When (IST)</Table.Th>
                    <Table.Th>Action</Table.Th>
                    <Table.Th>By</Table.Th>
                    <Table.Th>Details</Table.Th>
                    <Table.Th>Address</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {rows.map((r) => (
                    <Table.Tr key={r.id}>
                      <Table.Td><Text size="sm">{formatDateTime(r.at)}</Text></Table.Td>
                      <Table.Td><Badge variant="light" color={actionColor(r.action)} tt="none">{r.action}</Badge></Table.Td>
                      <Table.Td><Text size="sm">{r.actor_email ?? "System"}</Text></Table.Td>
                      <Table.Td><Change before={r.before} after={r.after} /></Table.Td>
                      <Table.Td><Text size="xs" c="dimmed">{r.ip ?? "—"}</Text></Table.Td>
                    </Table.Tr>
                  ))}
                  {rows.length === 0 && (
                    <Table.Tr>
                      <Table.Td colSpan={5}><Text c="dimmed" ta="center" py="md">No entries.</Text></Table.Td>
                    </Table.Tr>
                  )}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
            {audit.hasNextPage && (
              <Group justify="center" p="md">
                <Button variant="default" onClick={() => void audit.fetchNextPage()} loading={audit.isFetchingNextPage}>
                  Load older entries
                </Button>
              </Group>
            )}
          </>
        )}
      </Card>
    </>
  );
}
