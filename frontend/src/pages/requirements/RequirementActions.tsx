import { Alert, Button, Group, Modal, Stack, Text, Textarea } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconAlertCircle } from "@tabler/icons-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ApiError, api } from "../../api/client";
import type { Requirement } from "../../api/queries";
import { errorMessage } from "../../components/ErrorState";

type Action = { to: string; label: string; color?: string; variant?: string; needsReason: boolean; confirm: string };

/** Mirrors backend rules.TRANSITIONS / REASON_REQUIRED (the server enforces them). */
export function actionsFor(status: string): Action[] {
  switch (status) {
    case "draft":
      return [
        { to: "active", label: "Activate", needsReason: false, confirm: "Recruiters can start sourcing once it is active." },
        { to: "cancelled", label: "Cancel", color: "red", variant: "subtle", needsReason: false,
          confirm: "A cancelled requirement cannot be reopened." },
      ];
    case "active":
      return [
        { to: "on_hold", label: "Put on hold", variant: "default", needsReason: true, confirm: "Sourcing pauses until it is resumed." },
        { to: "closed", label: "Close", variant: "default", needsReason: true, confirm: "Close it when the positions are filled." },
        { to: "cancelled", label: "Cancel", color: "red", variant: "subtle", needsReason: true,
          confirm: "A cancelled requirement cannot be reopened." },
      ];
    case "on_hold":
      return [
        { to: "active", label: "Resume", needsReason: false, confirm: "Recruiters can continue sourcing." },
        { to: "closed", label: "Close", variant: "default", needsReason: true, confirm: "Close it when the positions are filled." },
        { to: "cancelled", label: "Cancel", color: "red", variant: "subtle", needsReason: true,
          confirm: "A cancelled requirement cannot be reopened." },
      ];
    case "closed":
      return [{ to: "active", label: "Reopen", variant: "default", needsReason: true, confirm: "It becomes active again." }];
    default:
      return [];
  }
}

export function StatusActions({ requirement }: { requirement: Requirement }) {
  const [pending, setPending] = useState<Action | null>(null);
  return (
    <>
      {actionsFor(requirement.status).map((a) => (
        <Button key={a.to} color={a.color} variant={a.variant ?? "filled"} onClick={() => setPending(a)}>
          {a.label}
        </Button>
      ))}
      {pending && <StatusModal requirement={requirement} action={pending} onClose={() => setPending(null)} />}
    </>
  );
}

function StatusModal({ requirement, action, onClose }: { requirement: Requirement; action: Action; onClose: () => void }) {
  const qc = useQueryClient();
  const [reason, setReason] = useState("");
  const [error, setError] = useState<ApiError | Error | null>(null);
  const change = useMutation({
    mutationFn: () => api<Requirement>("POST", `/requirements/${requirement.id}/status`,
      { status: action.to, reason: reason.trim() || null }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["requirements"] });
      await qc.invalidateQueries({ queryKey: ["clients"] });
      notifications.show({ color: "teal", message: `${requirement.code}: ${action.label.toLowerCase()} done.` });
      onClose();
    },
    onError: (err) => setError(err),
  });

  return (
    <Modal opened onClose={onClose} title={`${action.label}: ${requirement.title}`} centered>
      <Stack>
        <Text size="sm">{action.confirm}</Text>
        {error && (
          <Alert color="red" icon={<IconAlertCircle size={18} />} role="alert"
            title={error instanceof ApiError && error.problems.length ? "Before activating:" : undefined}>
            {error instanceof ApiError && error.problems.length ? (
              <ul style={{ margin: 0, paddingLeft: 18 }}>{error.problems.map((p) => <li key={p}>{p}</li>)}</ul>
            ) : errorMessage(error)}
          </Alert>
        )}
        {action.needsReason && (
          <Textarea label="Reason" description="Shown in the requirement's history and in reports." required
            value={reason} onChange={(e) => setReason(e.currentTarget.value)} autosize minRows={2} maxLength={500} data-autofocus />
        )}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>Back</Button>
          <Button color={action.color} loading={change.isPending} disabled={action.needsReason && !reason.trim()}
            onClick={() => { setError(null); change.mutate(); }}>
            {action.label}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
