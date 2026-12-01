import { Badge, Button, Card, Checkbox, Group, Modal, SimpleGrid, Skeleton, Stack, Table, Text, TextInput, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type Schemas } from "../../api/client";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";

type Role = Schemas["RoleOut"];
type Permission = Schemas["PermissionOut"];

const GROUPS: Record<string, string> = {
  user: "People and access", role: "People and access", session: "People and access", audit: "People and access",
  settings: "Settings", integration: "Settings", ai: "Settings", privacy: "Privacy",
  client: "Clients and requirements", requirement: "Clients and requirements",
  candidate: "Candidates", duplicate: "Candidates",
  application: "Pipeline and hiring", shortlist: "Pipeline and hiring", submission: "Pipeline and hiring",
  interview: "Pipeline and hiring", offer: "Pipeline and hiring",
  sourcing: "Sourcing and messages", message: "Sourcing and messages", report: "Reports",
};

function grouped(perms: Permission[]): [string, Permission[]][] {
  const out = new Map<string, Permission[]>();
  for (const p of perms) {
    const g = GROUPS[p.code.split(".")[0] ?? ""] ?? "Other";
    out.set(g, [...(out.get(g) ?? []), p]);
  }
  return [...out.entries()];
}

function RoleModal({ role, perms, onClose }: { role: Role | null; perms: Permission[]; onClose: () => void }) {
  const qc = useQueryClient();
  const [code, setCode] = useState(role?.code ?? "");
  const [name, setName] = useState(role?.name ?? "");
  const [chosen, setChosen] = useState<string[]>(role?.permissions ?? []);
  const locked = role?.code === "admin";
  const save = useMutation({
    mutationFn: () => role
      ? api("PATCH", `/admin/roles/${role.code}`, { name, permissions: chosen })
      : api("POST", "/admin/roles", { code, name, permissions: chosen }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["admin", "roles"] });
      notifications.show({ color: "teal", message: "Role saved. Members get the change on their next click." });
      onClose();
    },
  });
  const remove = useMutation({
    mutationFn: () => api("DELETE", `/admin/roles/${role?.code}`),
    onSuccess: async () => { await qc.invalidateQueries({ queryKey: ["admin", "roles"] }); onClose(); },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  return (
    <Modal opened onClose={onClose} title={role ? `Role: ${role.name}` : "New role"} size="xl" centered>
      <Stack>
        <Group grow>
          <TextInput label="Name" value={name} disabled={locked} onChange={(e) => setName(e.currentTarget.value)} />
          <TextInput label="Code" description="Lower-case letters, digits, underscores" value={code} disabled={!!role}
            onChange={(e) => setCode(e.currentTarget.value.toLowerCase())} />
        </Group>
        {locked && <Text size="sm" c="dimmed">The Administrator role always has every permission, so nobody can be locked out.</Text>}
        <Checkbox.Group value={locked ? perms.map((p) => p.code) : chosen} onChange={setChosen}>
          <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="lg">
            {grouped(perms).map(([g, list]) => (
              <Stack key={g} gap={6}>
                <Text size="sm" fw={600}>{g}</Text>
                {list.map((p) => <Checkbox key={p.code} value={p.code} label={p.description} disabled={locked} size="xs" />)}
              </Stack>
            ))}
          </SimpleGrid>
        </Checkbox.Group>
        {save.error && <Text size="sm" c="red">{errorMessage(save.error)}</Text>}
        <Group justify="space-between">
          {role && !role.is_system ? <Button variant="subtle" color="red" loading={remove.isPending} onClick={() => remove.mutate()}>Delete role</Button> : <span />}
          <Group>
            <Button variant="default" onClick={onClose}>Cancel</Button>
            {!locked && <Button loading={save.isPending} disabled={!name.trim() || (!role && !code)} onClick={() => save.mutate()}>Save</Button>}
          </Group>
        </Group>
      </Stack>
    </Modal>
  );
}

export function RolesPage() {
  const [editing, setEditing] = useState<Role | null | undefined>(undefined);
  const roles = useQuery({ queryKey: ["admin", "roles"], queryFn: () => api<Role[]>("GET", "/admin/roles") });
  const perms = useQuery({ queryKey: ["admin", "permissions"], queryFn: () => api<Permission[]>("GET", "/admin/permissions") });
  return (
    <>
      <PageHeader title="Roles and permissions" description="What each role may do. Every permission is also checked on the server."
        actions={<Button onClick={() => setEditing(null)}>New role</Button>} />
      <Card withBorder padding={0}>
        {roles.isPending ? <Skeleton h={160} /> : roles.error ? <ErrorState error={roles.error} onRetry={() => void roles.refetch()} /> : (
          <Table verticalSpacing="sm" highlightOnHover>
            <Table.Thead><Table.Tr><Table.Th>Role</Table.Th><Table.Th>Permissions</Table.Th><Table.Th /></Table.Tr></Table.Thead>
            <Table.Tbody>
              {roles.data.map((r) => (
                <Table.Tr key={r.code} style={{ cursor: "pointer" }} onClick={() => setEditing(r)}>
                  <Table.Td><Group gap="xs"><Title order={3} size="sm">{r.name}</Title>{r.is_system && <Badge size="xs" variant="light" color="gray">Built in</Badge>}</Group></Table.Td>
                  <Table.Td><Text size="sm">{r.permissions.length}</Text></Table.Td>
                  <Table.Td ta="right"><Button size="compact-xs" variant="subtle">Edit</Button></Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        )}
      </Card>
      {editing !== undefined && perms.data && <RoleModal role={editing} perms={perms.data} onClose={() => setEditing(undefined)} />}
    </>
  );
}
