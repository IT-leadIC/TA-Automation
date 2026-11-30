import {
  ActionIcon, Alert, Anchor, Badge, Button, Card, Checkbox, Grid, Group, Modal, Skeleton, Stack, Table, Text,
  TextInput, Title, Tooltip,
} from "@mantine/core";
import { IconAlertCircle, IconArrowLeft, IconMail, IconPencil, IconPhone, IconPlus, IconStar } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Link, useParams } from "react-router";
import { api, type Schemas } from "../../api/client";
import { type ClientDetail, keys } from "../../api/queries";
import { can, useMe } from "../../auth/session";
import { Deadline, PriorityBadge, StatusBadge } from "../../components/Badges";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { ClientFormModal } from "./ClientFormModal";
import { useOwnerOptions } from "./owners";

type Contact = Schemas["ContactOut"];

function ContactModal({ clientId, contact, onClose }: { clientId: string; contact?: Contact; onClose: () => void }) {
  const qc = useQueryClient();
  const [name, setName] = useState(contact?.name ?? "");
  const [designation, setDesignation] = useState(contact?.designation ?? "");
  const [email, setEmail] = useState(contact?.email ?? "");
  const [phone, setPhone] = useState(contact?.phone ?? "");
  const [primary, setPrimary] = useState(contact?.is_primary ?? false);
  const [active, setActive] = useState(contact?.is_active ?? true);
  const [error, setError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: () => {
      const body = { name, designation: designation || null, email: email || null, phone: phone || null, is_primary: primary };
      return contact
        ? api("PATCH", `/clients/${clientId}/contacts/${contact.id}`, { ...body, is_active: active })
        : api("POST", `/clients/${clientId}/contacts`, body);
    },
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: keys.client(clientId) });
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
    <Modal opened onClose={onClose} title={contact ? "Edit contact" : "Add contact"} centered>
      <form onSubmit={submit}>
        <Stack>
          {error && <Alert color="red" icon={<IconAlertCircle size={18} />} role="alert">{error}</Alert>}
          <TextInput label="Name" value={name} onChange={(e) => setName(e.currentTarget.value)} required data-autofocus />
          <TextInput label="Designation" placeholder="e.g. Engineering Manager" value={designation}
            onChange={(e) => setDesignation(e.currentTarget.value)} />
          <TextInput label="Email" type="email" value={email} onChange={(e) => setEmail(e.currentTarget.value)} />
          <TextInput label="Phone" value={phone} onChange={(e) => setPhone(e.currentTarget.value)} />
          <Checkbox label="Primary contact for this client" checked={primary}
            onChange={(e) => setPrimary(e.currentTarget.checked)} />
          {contact && (
            <Checkbox label="Active (untick when this person leaves the client)" checked={active}
              onChange={(e) => setActive(e.currentTarget.checked)} />
          )}
          <Group justify="flex-end">
            <Button variant="default" onClick={onClose}>Cancel</Button>
            <Button type="submit" loading={save.isPending} disabled={name.trim().length < 2}>Save</Button>
          </Group>
        </Stack>
      </form>
    </Modal>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <Text size="xs" c="dimmed">{label}</Text>
      <Text size="sm">{children}</Text>
    </div>
  );
}

export function ClientDetailPage() {
  const { clientId = "" } = useParams();
  const { data: me } = useMe();
  const canManage = can(me, "client.manage");
  const [editing, setEditing] = useState(false);
  const [contactModal, setContactModal] = useState<{ contact?: Contact } | null>(null);
  const client = useQuery({
    queryKey: keys.client(clientId),
    queryFn: () => api<ClientDetail>("GET", `/clients/${clientId}`),
  });
  const owners = useOwnerOptions(editing);

  if (client.isPending) return <Stack><Skeleton h={40} w={300} /><Skeleton h={200} /></Stack>;
  if (client.error) return <ErrorState error={client.error} onRetry={() => void client.refetch()} />;
  const c = client.data;
  const contacts = [...c.contacts].sort((a, b) => Number(b.is_active) - Number(a.is_active));

  return (
    <>
      <Anchor component={Link} to="/clients" size="sm" c="dimmed">
        <Group gap={4}><IconArrowLeft size={14} /> Clients</Group>
      </Anchor>
      <Group justify="space-between" align="flex-end" my="md">
        <div>
          <Group gap="sm">
            <Title order={1} size="h2">{c.name}</Title>
            {c.status === "inactive" && <Badge color="gray" variant="light">Inactive</Badge>}
          </Group>
          <Text c="dimmed" size="sm">{c.code}</Text>
        </div>
        <Group>
          {can(me, "requirement.manage") && c.status === "active" && (
            <Button component={Link} to={`/requirements/new?client=${c.id}`} leftSection={<IconPlus size={16} />}>
              New requirement
            </Button>
          )}
          {canManage && (
            <Button variant="default" leftSection={<IconPencil size={16} />} onClick={() => setEditing(true)}>
              Edit
            </Button>
          )}
        </Group>
      </Group>

      <Grid gap="lg">
        <Grid.Col span={{ base: 12, md: 4 }}>
          <Stack gap="lg">
            <Card withBorder padding="lg">
              <Title order={2} size="h5" mb="sm">Details</Title>
              <Stack gap="sm">
                <Field label="Industry">{c.industry ?? "—"}</Field>
                <Field label="Location">{c.location ?? "—"}</Field>
                <Field label="Website">
                  {c.website ? <Anchor href={c.website} target="_blank" rel="noopener noreferrer">{c.website}</Anchor> : "—"}
                </Field>
                <Field label="Account owner">{c.account_owner_name ?? "—"}</Field>
                {c.notes && <Field label="Notes"><span style={{ whiteSpace: "pre-wrap" }}>{c.notes}</span></Field>}
              </Stack>
            </Card>
            <Card withBorder padding="lg">
              <Group justify="space-between" mb="sm">
                <Title order={2} size="h5">Contacts</Title>
                {canManage && (
                  <Button size="compact-sm" variant="light" leftSection={<IconPlus size={14} />}
                    onClick={() => setContactModal({})}>Add</Button>
                )}
              </Group>
              <Stack gap="sm">
                {contacts.length === 0 && <Text size="sm" c="dimmed">No contacts yet.</Text>}
                {contacts.map((p) => (
                  <Group key={p.id} justify="space-between" wrap="nowrap" align="flex-start"
                    opacity={p.is_active ? 1 : 0.5}>
                    <div>
                      <Group gap={4}>
                        <Text size="sm" fw={500}>{p.name}</Text>
                        {p.is_primary && <Tooltip label="Primary contact"><IconStar size={14} color="orange" /></Tooltip>}
                        {!p.is_active && <Badge size="xs" color="gray" variant="light">Left</Badge>}
                      </Group>
                      {p.designation && <Text size="xs" c="dimmed">{p.designation}</Text>}
                      {p.email && <Group gap={4}><IconMail size={12} /><Anchor size="xs" href={`mailto:${p.email}`}>{p.email}</Anchor></Group>}
                      {p.phone && <Group gap={4}><IconPhone size={12} /><Text size="xs">{p.phone}</Text></Group>}
                    </div>
                    {canManage && (
                      <ActionIcon variant="subtle" color="gray" aria-label={`Edit ${p.name}`}
                        onClick={() => setContactModal({ contact: p })}>
                        <IconPencil size={16} />
                      </ActionIcon>
                    )}
                  </Group>
                ))}
              </Stack>
            </Card>
          </Stack>
        </Grid.Col>

        <Grid.Col span={{ base: 12, md: 8 }}>
          <Card withBorder padding={0}>
            <Group p="md" pb="xs"><Title order={2} size="h5">Requirements</Title></Group>
            <Table.ScrollContainer minWidth={560}>
              <Table verticalSpacing="sm" highlightOnHover>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>Requirement</Table.Th>
                    <Table.Th>Status</Table.Th>
                    <Table.Th>Priority</Table.Th>
                    <Table.Th ta="right">Openings</Table.Th>
                    <Table.Th>Deadline</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {c.requirements.map((r) => (
                    <Table.Tr key={r.id}>
                      <Table.Td>
                        <Anchor component={Link} to={`/requirements/${r.id}`} size="sm" fw={500}>{r.title}</Anchor>
                        <Text size="xs" c="dimmed">{r.code}</Text>
                      </Table.Td>
                      <Table.Td><StatusBadge status={r.status} /></Table.Td>
                      <Table.Td><PriorityBadge priority={r.priority} /></Table.Td>
                      <Table.Td ta="right">{r.vacancies}</Table.Td>
                      <Table.Td><Deadline date={r.deadline} live={r.status === "active" || r.status === "on_hold"} /></Table.Td>
                    </Table.Tr>
                  ))}
                  {c.requirements.length === 0 && (
                    <Table.Tr><Table.Td colSpan={5}><Text c="dimmed" size="sm" ta="center" py="md">
                      No requirements you can see for this client.
                    </Text></Table.Td></Table.Tr>
                  )}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
          </Card>
        </Grid.Col>
      </Grid>

      {editing && <ClientFormModal client={c} owners={owners} onClose={() => setEditing(false)} />}
      {contactModal && <ContactModal clientId={c.id} contact={contactModal.contact} onClose={() => setContactModal(null)} />}
    </>
  );
}
