import { Anchor, Badge, Card, Group, Pagination, SegmentedControl, Skeleton, Stack, Table, Text } from "@mantine/core";
import { IconArrowsLeftRight } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router";
import { api, type Schemas } from "../../api/client";
import { ErrorState } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";
import { formatDateTime } from "../../lib/format";

export const CLASS_COLOR: Record<string, string> = { exact: "red", high: "orange", medium: "yellow", low: "gray" };
export const CLASS_LABEL: Record<string, string> = {
  exact: "Exact match", high: "High confidence", medium: "Medium confidence", low: "Low confidence",
};
const STATUS_LABEL: Record<string, string> = {
  open: "Open", investigating: "Investigating", kept_separate: "Kept separate", merged: "Merged", superseded: "Superseded",
};
const PAGE = 25;

export function Person({ p }: { p: Schemas["PersonOut"] }) {
  return (
    <div>
      <Anchor component={Link} to={`/candidates/${p.id}`} size="sm" fw={500} onClick={(e) => e.stopPropagation()}>
        {p.full_name}
      </Anchor>
      <Text size="xs" c="dimmed" lineClamp={1}>{[p.current_title, p.current_employer].filter(Boolean).join(" · ") || p.code}</Text>
    </div>
  );
}

export function DuplicatesPage() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "open";
  const cls = params.get("class") ?? "";
  const page = Math.max(1, Number(params.get("page") ?? 1));
  const set = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v); else next.delete(k);
    if (k !== "page") next.delete("page");
    setParams(next, { replace: true });
  };
  const counts = useQuery({ queryKey: ["duplicates", "counts"], queryFn: () => api<Schemas["CountsOut"]>("GET", "/duplicates/counts") });
  const query = new URLSearchParams({ status, limit: String(PAGE), offset: String((page - 1) * PAGE), ...(cls && { classification: cls }) });
  const list = useQuery({
    queryKey: ["duplicates", "list", query.toString()],
    queryFn: () => api<Schemas["CasePageOut"]>("GET", `/duplicates?${query}`),
    placeholderData: (prev) => prev,
  });
  const c = counts.data;

  return (
    <>
      <PageHeader title="Possible duplicates"
        description="Profiles that may belong to the same person. Nothing is merged without a decision here." />
      <Card withBorder padding={0}>
        <Group p="md" justify="space-between" wrap="wrap">
          <SegmentedControl value={status} onChange={(v) => set("status", v)} data={[
            { value: "open", label: `To review${c ? ` (${c.open})` : ""}` }, { value: "kept_separate", label: "Kept separate" },
            { value: "merged", label: "Merged" }, { value: "all", label: "All" }]} />
          <SegmentedControl size="xs" value={cls} onChange={(v) => set("class", v)} data={[
            { value: "", label: "Any" }, { value: "high", label: `High${c ? ` ${c.high}` : ""}` },
            { value: "medium", label: `Medium${c ? ` ${c.medium}` : ""}` }, { value: "low", label: `Low${c ? ` ${c.low}` : ""}` }]} />
        </Group>
        {list.isPending ? <Stack p="md"><Skeleton h={32} /><Skeleton h={32} /></Stack>
          : list.error ? <ErrorState error={list.error} onRetry={() => void list.refetch()} /> : (
          <>
            <Table.ScrollContainer minWidth={880}>
              <Table highlightOnHover verticalSpacing="sm">
                <Table.Thead>
                  <Table.Tr><Table.Th>Match</Table.Th><Table.Th>Profile A</Table.Th><Table.Th w={30} />
                    <Table.Th>Profile B</Table.Th><Table.Th>Why</Table.Th><Table.Th>Status</Table.Th></Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {list.data.items.map((k) => (
                    <Table.Tr key={k.id} style={{ cursor: "pointer" }} onClick={() => navigate(`/duplicates/${k.id}`)}>
                      <Table.Td>
                        <Badge color={CLASS_COLOR[k.classification]} variant="light">{CLASS_LABEL[k.classification]}</Badge>
                        <Text size="xs" c="dimmed">{Number(k.confidence)}% · {formatDateTime(k.created_at)}</Text>
                      </Table.Td>
                      <Table.Td><Person p={k.a} /></Table.Td>
                      <Table.Td><IconArrowsLeftRight size={16} color="var(--mantine-color-gray-5)" /></Table.Td>
                      <Table.Td><Person p={k.b} /></Table.Td>
                      <Table.Td>
                        <Text size="xs" lineClamp={2}>{k.reasons.filter((r) => r.points > 0).map((r) => r.detail).join(" · ")}</Text>
                      </Table.Td>
                      <Table.Td><Text size="sm">{STATUS_LABEL[k.status] ?? k.status}</Text></Table.Td>
                    </Table.Tr>
                  ))}
                  {list.data.items.length === 0 && (
                    <Table.Tr><Table.Td colSpan={6}><Text c="dimmed" ta="center" py="lg">
                      {status === "open" ? "Nothing to review. New possible duplicates appear here automatically." : "No cases."}
                    </Text></Table.Td></Table.Tr>
                  )}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
            {list.data.total > PAGE && (
              <Group justify="flex-end" p="md">
                <Pagination total={Math.ceil(list.data.total / PAGE)} value={page} onChange={(p) => set("page", String(p))} size="sm" />
              </Group>
            )}
          </>
        )}
      </Card>
    </>
  );
}
