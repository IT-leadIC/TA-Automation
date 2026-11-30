import {
  Anchor, Button, Card, Group, MultiSelect, Pagination, Select, Skeleton, Stack, Switch, Table, Text, TextInput,
} from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import { IconPlus, IconSearch } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { api, type Schemas } from "../../api/client";
import { keys, useClientOptions } from "../../api/queries";
import { can, useMe } from "../../auth/session";
import { Deadline, PriorityBadge, StatusBadge } from "../../components/Badges";
import { ErrorState } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";
import { options, PRIORITY, STATUS } from "../../lib/labels";

const PAGE_SIZE = 25;
const DEFAULT_STATUSES = ["draft", "active", "on_hold"];

/** Filters live in the URL, so a filtered list can be bookmarked and shared. */
export function RequirementsPage() {
  const { data: me } = useMe();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const canManage = can(me, "requirement.manage");
  const seesAll = can(me, "requirement.view_all");

  const statuses = params.has("status") ? params.getAll("status").filter(Boolean) : DEFAULT_STATUSES;
  const q = params.get("q") ?? "";
  const [debouncedQ] = useDebouncedValue(q.trim(), 250);
  const clientId = params.get("client");
  const priority = params.get("priority");
  const mine = params.get("mine") === "1";
  const page = Math.max(1, Number(params.get("page") ?? 1));

  function update(changes: Record<string, string | string[] | null>) {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(changes)) {
      next.delete(key);
      if (Array.isArray(value)) {
        if (value.length === 0) next.append(key, "");
        else value.forEach((v) => next.append(key, v));
      } else if (value) next.set(key, value);
    }
    if (!("page" in changes)) next.delete("page");
    setParams(next, { replace: true });
  }

  const apiParams = useMemo(() => {
    const p = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String((page - 1) * PAGE_SIZE) });
    statuses.forEach((s) => p.append("status", s));
    if (debouncedQ) p.set("q", debouncedQ);
    if (clientId) p.set("client_id", clientId);
    if (priority) p.set("priority", priority);
    if (mine) p.set("assigned_to_me", "true");
    return p.toString();
  }, [statuses, debouncedQ, clientId, priority, mine, page]);

  const list = useQuery({
    queryKey: keys.requirements(apiParams),
    queryFn: () => api<Schemas["RequirementPageOut"]>("GET", `/requirements?${apiParams}`),
    placeholderData: (prev) => prev,
  });
  const clients = useClientOptions();

  const pages = Math.max(1, Math.ceil((list.data?.total ?? 0) / PAGE_SIZE));

  return (
    <>
      <PageHeader
        title="Requirements"
        description={seesAll ? "All job requirements." : "Requirements assigned to you."}
        actions={canManage && (
          <Button leftSection={<IconPlus size={16} />} component={Link} to="/requirements/new">
            New requirement
          </Button>
        )}
      />
      <Card withBorder padding={0}>
        <Group p="md" gap="sm" align="flex-end" wrap="wrap">
          <TextInput placeholder="Search title or code" leftSection={<IconSearch size={16} />} w={240} value={q}
            onChange={(e) => update({ q: e.currentTarget.value })} aria-label="Search requirements" />
          <MultiSelect placeholder="Any status" data={options(STATUS)} value={statuses} w={260}
            onChange={(v) => update({ status: v })} aria-label="Status" clearable />
          {seesAll && (
            <Select placeholder="All clients" searchable clearable w={220} value={clientId}
              data={(clients.data ?? []).map((c) => ({ value: c.id, label: c.name }))}
              onChange={(v) => update({ client: v })} aria-label="Client" />
          )}
          <Select placeholder="Any priority" clearable w={150} data={options(PRIORITY)} value={priority}
            onChange={(v) => update({ priority: v })} aria-label="Priority" />
          {seesAll && (
            <Switch label="Assigned to me" checked={mine} onChange={(e) => update({ mine: e.currentTarget.checked ? "1" : null })}
              mb={6} />
          )}
        </Group>

        {list.isPending ? (
          <Stack p="md"><Skeleton h={28} /><Skeleton h={28} /><Skeleton h={28} /></Stack>
        ) : list.error ? (
          <ErrorState error={list.error} onRetry={() => void list.refetch()} />
        ) : (
          <>
            <Table.ScrollContainer minWidth={900}>
              <Table highlightOnHover verticalSpacing="sm">
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>Requirement</Table.Th>
                    <Table.Th>Client</Table.Th>
                    <Table.Th>Status</Table.Th>
                    <Table.Th>Priority</Table.Th>
                    <Table.Th ta="right">Openings</Table.Th>
                    <Table.Th>Recruiters</Table.Th>
                    <Table.Th>Deadline</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {list.data.items.map((r) => (
                    <Table.Tr key={r.id} style={{ cursor: "pointer" }} onClick={() => navigate(`/requirements/${r.id}`)}>
                      <Table.Td>
                        <Anchor component={Link} to={`/requirements/${r.id}`} size="sm" fw={500}
                          onClick={(e) => e.stopPropagation()}>
                          {r.title}
                        </Anchor>
                        <Text size="xs" c="dimmed">{r.code}{r.domain_name ? ` · ${r.domain_name}` : ""}</Text>
                      </Table.Td>
                      <Table.Td><Text size="sm">{r.client_name}</Text></Table.Td>
                      <Table.Td><StatusBadge status={r.status} /></Table.Td>
                      <Table.Td><PriorityBadge priority={r.priority} /></Table.Td>
                      <Table.Td ta="right">{r.vacancies}</Table.Td>
                      <Table.Td>
                        <Text size="sm" c={r.recruiters.length ? undefined : "orange"}>
                          {r.recruiters.length ? r.recruiters.join(", ") : "Unassigned"}
                        </Text>
                      </Table.Td>
                      <Table.Td><Deadline date={r.deadline} live={r.status === "active" || r.status === "on_hold"} /></Table.Td>
                    </Table.Tr>
                  ))}
                  {list.data.items.length === 0 && (
                    <Table.Tr>
                      <Table.Td colSpan={7}>
                        <Text c="dimmed" ta="center" py="lg">
                          {seesAll ? "No requirements match these filters." : "No requirements are assigned to you right now."}
                        </Text>
                      </Table.Td>
                    </Table.Tr>
                  )}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
            <Group justify="space-between" p="md">
              <Text size="sm" c="dimmed">{list.data.total} requirement{list.data.total === 1 ? "" : "s"}</Text>
              {pages > 1 && <Pagination total={pages} value={page} onChange={(p) => update({ page: String(p) })} size="sm" />}
            </Group>
          </>
        )}
      </Card>
    </>
  );
}
