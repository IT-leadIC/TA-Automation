import {
  ActionIcon, Alert, Button, Card, Checkbox, Group, Menu, Modal, NumberInput, Select, Stack, Text, Title, Tooltip,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconAlertCircle, IconDots, IconPencil, IconPlus, IconStar, IconUserMinus } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type Schemas } from "../../api/client";
import { keys, type Requirement } from "../../api/queries";
import { ConfirmModal } from "../../components/ConfirmModal";
import { errorMessage } from "../../components/ErrorState";
import { formatDateTime } from "../../lib/format";

type Assignment = Schemas["AssignmentOut"];

function AssignmentModal({ requirement, assignment, onClose }: {
  requirement: Requirement; assignment?: Assignment; onClose: () => void;
}) {
  const qc = useQueryClient();
  const users = useQuery({
    queryKey: keys.assignable,
    queryFn: () => api<Schemas["AssignableUserOut"][]>("GET", "/requirements/assignable-users"),
    enabled: !assignment,
  });
  const current = new Set(requirement.assignments.filter((a) => !a.unassigned_at).map((a) => a.recruiter_id));
  const [recruiter, setRecruiter] = useState<string | null>(null);
  const [lead, setLead] = useState(assignment?.is_lead ?? !requirement.assignments.some((a) => !a.unassigned_at));
  const [sourcing, setSourcing] = useState<number | null>(assignment?.sourcing_target ?? null);
  const [submission, setSubmission] = useState<number | null>(assignment?.submission_target ?? null);
  const [error, setError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: () => {
      const targets = { is_lead: lead, sourcing_target: sourcing, submission_target: submission };
      return assignment
        ? api<Requirement>("PATCH", `/requirements/${requirement.id}/assignments/${assignment.id}`, targets)
        : api<Requirement>("POST", `/requirements/${requirement.id}/assignments`, { recruiter_id: recruiter, ...targets });
    },
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["requirements"] });
      onClose();
    },
    onError: (err) => setError(errorMessage(err)),
  });

  const num = (v: string | number) => (v === "" ? null : Number(v));

  return (
    <Modal opened onClose={onClose} title={assignment ? `Targets for ${assignment.recruiter_name}` : "Assign a recruiter"}
      centered>
      <Stack>
        {error && <Alert color="red" icon={<IconAlertCircle size={18} />} role="alert">{error}</Alert>}
        {!assignment && (
          <Select label="Recruiter" searchable value={recruiter} onChange={setRecruiter} data-autofocus
            data={(users.data ?? []).filter((u) => !current.has(u.id)).map((u) => ({ value: u.id, label: u.full_name }))}
            nothingFoundMessage={users.isPending ? "Loading…" : "Everyone available is already assigned"} />
        )}
        <Group grow>
          <NumberInput label="Sourcing target" description="Profiles to source" min={0} max={10000} allowDecimal={false}
            value={sourcing ?? ""} onChange={(v) => setSourcing(num(v))} />
          <NumberInput label="Submission target" description="Profiles to submit" min={0} max={10000} allowDecimal={false}
            value={submission ?? ""} onChange={(v) => setSubmission(num(v))} />
        </Group>
        <Checkbox label="Lead recruiter (one per requirement)" checked={lead} onChange={(e) => setLead(e.currentTarget.checked)} />
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>Cancel</Button>
          <Button loading={save.isPending} disabled={!assignment && !recruiter} onClick={() => { setError(null); save.mutate(); }}>
            {assignment ? "Save" : "Assign"}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

export function AssignmentsCard({ requirement, canAssign }: { requirement: Requirement; canAssign: boolean }) {
  const qc = useQueryClient();
  const [modal, setModal] = useState<{ assignment?: Assignment } | null>(null);
  const [removing, setRemoving] = useState<Assignment | null>(null);
  const editable = ["draft", "active", "on_hold"].includes(requirement.status);
  const current = requirement.assignments.filter((a) => !a.unassigned_at);
  const past = requirement.assignments.filter((a) => a.unassigned_at);

  const remove = useMutation({
    mutationFn: (a: Assignment) => api("DELETE", `/requirements/${requirement.id}/assignments/${a.id}`),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["requirements"] });
      setRemoving(null);
    },
    onError: (err) => {
      notifications.show({ color: "red", title: "Not removed", message: errorMessage(err) });
      setRemoving(null);
    },
  });

  return (
    <Card withBorder padding="lg">
      <Group justify="space-between" mb="sm">
        <Title order={2} size="h5">Recruiters</Title>
        {canAssign && editable && (
          <Button size="compact-sm" variant="light" leftSection={<IconPlus size={14} />} onClick={() => setModal({})}>
            Assign
          </Button>
        )}
      </Group>
      <Stack gap="sm">
        {current.length === 0 && (
          <Text size="sm" c="orange">No recruiter assigned. A requirement needs at least one before it can be activated.</Text>
        )}
        {current.map((a) => (
          <Group key={a.id} justify="space-between" wrap="nowrap">
            <div>
              <Group gap={4}>
                <Text size="sm" fw={500}>{a.recruiter_name}</Text>
                {a.is_lead && <Tooltip label="Lead recruiter"><IconStar size={14} color="orange" /></Tooltip>}
              </Group>
              <Text size="xs" c="dimmed">
                Source {a.sourcing_target ?? "—"} · Submit {a.submission_target ?? "—"}
              </Text>
            </div>
            {canAssign && editable && (
              <Menu position="bottom-end" withinPortal>
                <Menu.Target>
                  <ActionIcon variant="subtle" color="gray" aria-label={`Options for ${a.recruiter_name}`}>
                    <IconDots size={16} />
                  </ActionIcon>
                </Menu.Target>
                <Menu.Dropdown>
                  <Menu.Item leftSection={<IconPencil size={14} />} onClick={() => setModal({ assignment: a })}>
                    Targets and lead
                  </Menu.Item>
                  <Menu.Item color="red" leftSection={<IconUserMinus size={14} />} onClick={() => setRemoving(a)}>
                    Remove from requirement
                  </Menu.Item>
                </Menu.Dropdown>
              </Menu>
            )}
          </Group>
        ))}
        {past.length > 0 && (
          <Text size="xs" c="dimmed">
            Previously: {past.map((a) => a.recruiter_name).join(", ")}
          </Text>
        )}
      </Stack>
      {modal && <AssignmentModal requirement={requirement} assignment={modal.assignment} onClose={() => setModal(null)} />}
      {removing && (
        <ConfirmModal opened title="Remove recruiter" confirmLabel="Remove" danger busy={remove.isPending}
          message={<>{removing.recruiter_name} will no longer see this requirement. Their past work stays in the history
            (assigned {formatDateTime(removing.assigned_at)}).</>}
          onConfirm={() => remove.mutate(removing)} onClose={() => setRemoving(null)} />
      )}
    </Card>
  );
}
