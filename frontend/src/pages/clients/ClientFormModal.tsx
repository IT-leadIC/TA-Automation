import { Alert, Button, Group, Modal, Select, Stack, Textarea, TextInput } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconAlertCircle } from "@tabler/icons-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { api, type Schemas } from "../../api/client";
import type { ClientDetail } from "../../api/queries";
import { errorMessage } from "../../components/ErrorState";

type Props = {
  client?: ClientDetail;
  owners: { value: string; label: string }[];
  onClose: () => void;
  onSaved?: (client: ClientDetail) => void;
};

/** Create (no ``client``) or edit a client. Edits send ``version`` to detect conflicting changes. */
export function ClientFormModal({ client, owners, onClose, onSaved }: Props) {
  const qc = useQueryClient();
  const [name, setName] = useState(client?.name ?? "");
  const [industry, setIndustry] = useState(client?.industry ?? "");
  const [location, setLocation] = useState(client?.location ?? "");
  const [website, setWebsite] = useState(client?.website ?? "");
  const [owner, setOwner] = useState<string | null>(client?.account_owner_id ?? null);
  const [status, setStatus] = useState(client?.status ?? "active");
  const [notes, setNotes] = useState(client?.notes ?? "");
  const [error, setError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: () => {
      const body = {
        name, industry: industry || null, location: location || null, website: website || null,
        notes: notes || null, account_owner_id: owner,
      };
      return client
        ? api<ClientDetail>("PATCH", `/clients/${client.id}`, { ...body, status, version: client.version })
        : api<ClientDetail>("POST", "/clients", body);
    },
    onSuccess: async (saved) => {
      await qc.invalidateQueries({ queryKey: ["clients"] });
      notifications.show({ color: "teal", message: client ? "Client updated." : `Client ${saved.code} created.` });
      onSaved?.(saved);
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
    <Modal opened onClose={onClose} title={client ? `Edit ${client.name}` : "New client"} size="lg" centered>
      <form onSubmit={submit}>
        <Stack>
          {error && (
            <Alert color="red" icon={<IconAlertCircle size={18} />} role="alert">
              {error}
            </Alert>
          )}
          <TextInput label="Client name" value={name} onChange={(e) => setName(e.currentTarget.value)} required
            data-autofocus />
          <Group grow>
            <TextInput label="Industry" placeholder="e.g. Semiconductors" value={industry}
              onChange={(e) => setIndustry(e.currentTarget.value)} />
            <TextInput label="Location" placeholder="e.g. Bengaluru" value={location}
              onChange={(e) => setLocation(e.currentTarget.value)} />
          </Group>
          <Group grow>
            <TextInput label="Website" placeholder="https://" value={website}
              onChange={(e) => setWebsite(e.currentTarget.value)} />
            <Select label="Account owner" placeholder="Not assigned" data={owners} value={owner} onChange={setOwner}
              clearable searchable />
          </Group>
          {client && (
            <Select label="Status" data={[{ value: "active", label: "Active" }, { value: "inactive", label: "Inactive" }]}
              value={status} onChange={(v) => setStatus(v ?? "active")} allowDeselect={false}
              description="Inactive clients cannot have new requirements activated." />
          )}
          <Textarea label="Notes" autosize minRows={2} maxRows={6} value={notes}
            onChange={(e) => setNotes(e.currentTarget.value)} />
          <Group justify="flex-end">
            <Button variant="default" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" loading={save.isPending} disabled={name.trim().length < 2}>
              {client ? "Save" : "Create client"}
            </Button>
          </Group>
        </Stack>
      </form>
    </Modal>
  );
}

export type UserOption = Schemas["AssignableUserOut"];
