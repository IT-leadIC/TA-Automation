import {
  ActionIcon, Alert, Badge, Button, Card, Group, Menu, Modal, MultiSelect, Skeleton, Stack, Table, Text, TextInput,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import {
  IconAlertCircle, IconDots, IconKey, IconLogout, IconMailForward, IconPencil, IconPlus, IconUserCheck, IconUserOff,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useMemo, useState } from "react";
import { api, type Schemas } from "../../api/client";
import { can, useMe } from "../../auth/session";
import { ConfirmModal } from "../../components/ConfirmModal";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";
import { formatDateTime } from "../../lib/format";
import { roleLabel } from "../../layout/AppLayout";

type User = Schemas["UserOut"];
type RoleCode = Schemas["UserCreateIn"]["roles"][number];

const USERS_KEY = ["admin", "users"] as const;
const ROLE_OPTIONS: { value: RoleCode; label: string }[] = [
  { value: "recruiter", label: "Recruiter" },
  { value: "manager", label: "Manager" },
  { value: "admin", label: "Administrator" },
];

function StatusBadge({ user }: { user: User }) {
  if (!user.is_active) return <Badge color="gray" variant="light">Deactivated</Badge>;
  if (user.invited_pending) return <Badge color="yellow" variant="light">Invited</Badge>;
  return <Badge color="teal" variant="light">Active</Badge>;
}

/** Create (no user) or edit (user given) in one form. */
function UserFormModal({ user, opened, onClose }: { user: User | null; opened: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const [email, setEmail] = useState(user?.email ?? "");
  const [name, setName] = useState(user?.full_name ?? "");
  const [roles, setRoles] = useState<string[]>(user?.roles ?? ["recruiter"]);
  const roleList = useQuery({ queryKey: ["admin", "roles"], queryFn: () => api<Schemas["RoleOut"][]>("GET", "/admin/roles") });
  const roleOptions = roleList.data?.map((r) => ({ value: r.code, label: r.name })) ?? ROLE_OPTIONS;
  const [error, setError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: () =>
      user
        ? api<User>("PATCH", `/admin/users/${user.id}`, { full_name: name, roles })
        : api<User>("POST", "/admin/users", { email, full_name: name, roles }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: USERS_KEY });
      notifications.show({
        color: "teal",
        message: user ? "User updated." : `Invitation sent to ${email}. The link is valid for 72 hours.`,
      });
      onClose();
    },
    onError: (err) => setError(errorMessage(err)),
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    save.mutate();
  }

  return (
    <Modal opened={opened} onClose={onClose} title={user ? "Edit user" : "Invite a user"} centered>
      <form onSubmit={submit}>
        <Stack>
          {error && (
            <Alert color="red" icon={<IconAlertCircle size={18} />} role="alert">
              {error}
            </Alert>
          )}
          <TextInput label="Work email" type="email" value={email} onChange={(e) => setEmail(e.currentTarget.value)}
            disabled={!!user} required description={user ? undefined : "They receive a link to set their own password."} />
          <TextInput label="Full name" value={name} onChange={(e) => setName(e.currentTarget.value)} required />
          <MultiSelect label="Roles" data={roleOptions} value={roles} onChange={setRoles} required
            description="Administrators and managers must use two-step verification." />
          <Group justify="flex-end">
            <Button variant="default" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" loading={save.isPending} disabled={!name || roles.length === 0 || (!user && !email)}>
              {user ? "Save" : "Send invitation"}
            </Button>
          </Group>
        </Stack>
      </form>
    </Modal>
  );
}

function SessionsModal({ user, onClose }: { user: User; onClose: () => void }) {
  const qc = useQueryClient();
  const sessions = useQuery({
    queryKey: ["admin", "users", user.id, "sessions"],
    queryFn: () => api<Schemas["SessionOut"][]>("GET", `/admin/users/${user.id}/sessions`),
  });
  const revoke = useMutation({
    mutationFn: () => api("POST", `/admin/users/${user.id}/sessions/revoke`),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["admin", "users", user.id, "sessions"] });
      notifications.show({ color: "teal", message: `${user.full_name} was signed out everywhere.` });
    },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });

  return (
    <Modal opened onClose={onClose} title={`Active sessions: ${user.full_name}`} size="lg" centered>
      {sessions.isPending ? (
        <Skeleton h={80} />
      ) : sessions.error ? (
        <ErrorState error={sessions.error} />
      ) : sessions.data.length === 0 ? (
        <Text c="dimmed" size="sm">No active sessions.</Text>
      ) : (
        <Stack>
          <Table>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Signed in</Table.Th>
                <Table.Th>Last activity</Table.Th>
                <Table.Th>Address</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {sessions.data.map((s) => (
                <Table.Tr key={s.id}>
                  <Table.Td>{formatDateTime(s.created_at)}</Table.Td>
                  <Table.Td>{formatDateTime(s.last_seen_at)}</Table.Td>
                  <Table.Td>{s.ip ?? "—"}</Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
          <Group justify="flex-end">
            <Button color="red" variant="light" leftSection={<IconLogout size={16} />} loading={revoke.isPending}
              onClick={() => revoke.mutate()}>
              Sign out everywhere
            </Button>
          </Group>
        </Stack>
      )}
    </Modal>
  );
}

type Pending = { kind: "deactivate" | "reactivate" | "mfa" | "invite"; user: User } | null;

export function UsersPage() {
  const { data: me } = useMe();
  const qc = useQueryClient();
  const canManage = can(me, "user.manage");
  const canSessions = can(me, "session.manage");
  const [search, setSearch] = useState("");
  const [formUser, setFormUser] = useState<User | null | undefined>(undefined); // undefined = closed
  const [sessionsUser, setSessionsUser] = useState<User | null>(null);
  const [pending, setPending] = useState<Pending>(null);

  const users = useQuery({ queryKey: USERS_KEY, queryFn: () => api<User[]>("GET", "/admin/users") });

  const action = useMutation({
    mutationFn: async (p: NonNullable<Pending>) => {
      const id = p.user.id;
      if (p.kind === "deactivate") return api("PATCH", `/admin/users/${id}`, { is_active: false });
      if (p.kind === "reactivate") return api("PATCH", `/admin/users/${id}`, { is_active: true });
      if (p.kind === "mfa") return api("POST", `/admin/users/${id}/mfa-reset`);
      return api("POST", `/admin/users/${id}/resend-invite`);
    },
    onSuccess: async (_, p) => {
      await qc.invalidateQueries({ queryKey: USERS_KEY });
      const messages = {
        deactivate: `${p.user.full_name} was deactivated and signed out.`,
        reactivate: `${p.user.full_name} can sign in again.`,
        mfa: `Two-step verification was reset. ${p.user.full_name} will set it up at next sign-in.`,
        invite: `A new invitation was sent to ${p.user.email}.`,
      };
      notifications.show({ color: "teal", message: messages[p.kind] });
      setPending(null);
    },
    onError: (err) => {
      notifications.show({ color: "red", title: "Not done", message: errorMessage(err) });
      setPending(null);
    },
  });

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!users.data || !q) return users.data ?? [];
    return users.data.filter((u) => u.full_name.toLowerCase().includes(q) || u.email.includes(q));
  }, [users.data, search]);

  const confirmText: Record<NonNullable<Pending>["kind"], { title: string; label: string; danger: boolean; body: string }> = {
    deactivate: { title: "Deactivate user", label: "Deactivate", danger: true,
      body: "They are signed out immediately and cannot sign in. Their history is kept." },
    reactivate: { title: "Reactivate user", label: "Reactivate", danger: false, body: "They will be able to sign in again." },
    mfa: { title: "Reset two-step verification", label: "Reset", danger: true,
      body: "Their authenticator and recovery codes stop working, and they are signed out. Do this only after confirming their identity." },
    invite: { title: "Resend invitation", label: "Send", danger: false, body: "Earlier invitation links stop working." },
  };

  return (
    <>
      <PageHeader
        title="Users"
        description="Who can sign in, and with which role."
        actions={canManage && (
          <Button leftSection={<IconPlus size={16} />} onClick={() => setFormUser(null)}>
            Invite user
          </Button>
        )}
      />
      <Card withBorder padding={0}>
        <Group p="md">
          <TextInput placeholder="Search by name or email" value={search} onChange={(e) => setSearch(e.currentTarget.value)}
            w={320} aria-label="Search users" />
        </Group>
        {users.isPending ? (
          <Stack p="md"><Skeleton h={28} /><Skeleton h={28} /><Skeleton h={28} /></Stack>
        ) : users.error ? (
          <ErrorState error={users.error} onRetry={() => void users.refetch()} />
        ) : (
          <Table.ScrollContainer minWidth={760}>
            <Table highlightOnHover verticalSpacing="sm">
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>Name</Table.Th>
                  <Table.Th>Role</Table.Th>
                  <Table.Th>Status</Table.Th>
                  <Table.Th>Two-step</Table.Th>
                  <Table.Th>Last sign-in</Table.Th>
                  <Table.Th w={48} />
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {filtered.map((u) => (
                  <Table.Tr key={u.id}>
                    <Table.Td>
                      <Text size="sm" fw={500}>{u.full_name}</Text>
                      <Text size="xs" c="dimmed">{u.email}</Text>
                    </Table.Td>
                    <Table.Td><Text size="sm">{roleLabel(u.roles)}</Text></Table.Td>
                    <Table.Td><StatusBadge user={u} /></Table.Td>
                    <Table.Td>
                      <Badge color={u.mfa_enabled ? "teal" : "gray"} variant="dot">{u.mfa_enabled ? "On" : "Off"}</Badge>
                    </Table.Td>
                    <Table.Td><Text size="sm">{formatDateTime(u.last_login_at)}</Text></Table.Td>
                    <Table.Td>
                      {(canManage || canSessions) && (
                        <Menu position="bottom-end" withinPortal>
                          <Menu.Target>
                            <ActionIcon variant="subtle" color="gray" aria-label={`Actions for ${u.full_name}`}>
                              <IconDots size={18} />
                            </ActionIcon>
                          </Menu.Target>
                          <Menu.Dropdown>
                            {canManage && (
                              <Menu.Item leftSection={<IconPencil size={16} />} onClick={() => setFormUser(u)}>Edit</Menu.Item>
                            )}
                            {canManage && u.invited_pending && u.is_active && (
                              <Menu.Item leftSection={<IconMailForward size={16} />} onClick={() => setPending({ kind: "invite", user: u })}>
                                Resend invitation
                              </Menu.Item>
                            )}
                            {canSessions && (
                              <Menu.Item leftSection={<IconLogout size={16} />} onClick={() => setSessionsUser(u)}>Sessions</Menu.Item>
                            )}
                            {canManage && u.mfa_enabled && (
                              <Menu.Item leftSection={<IconKey size={16} />} onClick={() => setPending({ kind: "mfa", user: u })}>
                                Reset two-step verification
                              </Menu.Item>
                            )}
                            {canManage && u.id !== me?.id && (
                              u.is_active ? (
                                <Menu.Item color="red" leftSection={<IconUserOff size={16} />}
                                  onClick={() => setPending({ kind: "deactivate", user: u })}>Deactivate</Menu.Item>
                              ) : (
                                <Menu.Item leftSection={<IconUserCheck size={16} />}
                                  onClick={() => setPending({ kind: "reactivate", user: u })}>Reactivate</Menu.Item>
                              )
                            )}
                          </Menu.Dropdown>
                        </Menu>
                      )}
                    </Table.Td>
                  </Table.Tr>
                ))}
                {filtered.length === 0 && (
                  <Table.Tr>
                    <Table.Td colSpan={6}><Text c="dimmed" ta="center" py="md">No users match.</Text></Table.Td>
                  </Table.Tr>
                )}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        )}
      </Card>

      {formUser !== undefined && (
        <UserFormModal key={formUser?.id ?? "new"} user={formUser} opened onClose={() => setFormUser(undefined)} />
      )}
      {sessionsUser && <SessionsModal user={sessionsUser} onClose={() => setSessionsUser(null)} />}
      {pending && (
        <ConfirmModal
          opened
          title={confirmText[pending.kind].title}
          message={<><b>{pending.user.full_name}</b>: {confirmText[pending.kind].body}</>}
          confirmLabel={confirmText[pending.kind].label}
          danger={confirmText[pending.kind].danger}
          busy={action.isPending}
          onConfirm={() => action.mutate(pending)}
          onClose={() => setPending(null)}
        />
      )}
    </>
  );
}
