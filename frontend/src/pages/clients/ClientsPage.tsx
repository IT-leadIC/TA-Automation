import { Anchor, Badge, Button, Card, Group, SegmentedControl, Skeleton, Stack, Table, Text, TextInput } from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import { IconPlus, IconSearch } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api } from "../../api/client";
import { type ClientSummary, keys } from "../../api/queries";
import { can, useMe } from "../../auth/session";
import { ErrorState } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";
import { ClientFormModal } from "./ClientFormModal";
import { useOwnerOptions } from "./owners";

export function ClientsPage() {
  const { data: me } = useMe();
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("active");
  const [creating, setCreating] = useState(false);
  const [debounced] = useDebouncedValue(q.trim(), 250);
  const params = new URLSearchParams({ ...(debounced && { q: debounced }), ...(status !== "all" && { status }) });
  const clients = useQuery({
    queryKey: keys.clients(params.toString()),
    queryFn: () => api<ClientSummary[]>("GET", `/clients?${params}`),
    placeholderData: (prev) => prev,
  });
  const owners = useOwnerOptions(creating);
  const canManage = can(me, "client.manage");

  return (
    <>
      <PageHeader
        title="Clients"
        description="Companies LeadIC recruits for, with their contacts and requirements."
        actions={canManage && (
          <Button leftSection={<IconPlus size={16} />} onClick={() => setCreating(true)}>
            New client
          </Button>
        )}
      />
      <Card withBorder padding={0}>
        <Group p="md" justify="space-between">
          <TextInput placeholder="Search by name, code or industry" leftSection={<IconSearch size={16} />} w={340}
            value={q} onChange={(e) => setQ(e.currentTarget.value)} aria-label="Search clients" />
          <SegmentedControl value={status} onChange={setStatus} data={[
            { value: "active", label: "Active" }, { value: "inactive", label: "Inactive" }, { value: "all", label: "All" },
          ]} />
        </Group>
        {clients.isPending ? (
          <Stack p="md"><Skeleton h={28} /><Skeleton h={28} /><Skeleton h={28} /></Stack>
        ) : clients.error ? (
          <ErrorState error={clients.error} onRetry={() => void clients.refetch()} />
        ) : (
          <Table.ScrollContainer minWidth={720}>
            <Table highlightOnHover verticalSpacing="sm">
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>Client</Table.Th>
                  <Table.Th>Industry</Table.Th>
                  <Table.Th>Location</Table.Th>
                  <Table.Th>Account owner</Table.Th>
                  <Table.Th ta="right">Open requirements</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {clients.data.map((c) => (
                  <Table.Tr key={c.id} style={{ cursor: "pointer" }} onClick={() => navigate(`/clients/${c.id}`)}>
                    <Table.Td>
                      <Group gap="xs">
                        <Anchor component={Link} to={`/clients/${c.id}`} fw={500} size="sm"
                          onClick={(e) => e.stopPropagation()}>
                          {c.name}
                        </Anchor>
                        {c.status === "inactive" && <Badge size="xs" color="gray" variant="light">Inactive</Badge>}
                      </Group>
                      <Text size="xs" c="dimmed">{c.code}</Text>
                    </Table.Td>
                    <Table.Td><Text size="sm">{c.industry ?? "—"}</Text></Table.Td>
                    <Table.Td><Text size="sm">{c.location ?? "—"}</Text></Table.Td>
                    <Table.Td><Text size="sm">{c.account_owner_name ?? "—"}</Text></Table.Td>
                    <Table.Td ta="right"><Text size="sm" fw={c.open_requirements ? 600 : undefined}>{c.open_requirements}</Text></Table.Td>
                  </Table.Tr>
                ))}
                {clients.data.length === 0 && (
                  <Table.Tr>
                    <Table.Td colSpan={5}>
                      <Text c="dimmed" ta="center" py="lg">
                        {debounced ? "No clients match your search." : "No clients yet."}
                      </Text>
                    </Table.Td>
                  </Table.Tr>
                )}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        )}
      </Card>
      {creating && (
        <ClientFormModal owners={owners} onClose={() => setCreating(false)}
          onSaved={(c) => navigate(`/clients/${c.id}`)} />
      )}
    </>
  );
}
