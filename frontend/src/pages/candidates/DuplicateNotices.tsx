import { Alert, Anchor, Button, Card, Group, Stack, Text, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconCopy, IconGitMerge } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api, type Schemas } from "../../api/client";
import { type Candidate, candidateKeys } from "../../api/queries";
import { can, useMe } from "../../auth/session";
import { ConfirmModal } from "../../components/ConfirmModal";
import { errorMessage } from "../../components/ErrorState";
import { formatDateTime } from "../../lib/format";

function useDuplicateInfo(candidateId: string) {
  return useQuery({
    queryKey: candidateKeys.part(candidateId, "duplicates"),
    queryFn: () => api<Schemas["CandidateDuplicatesOut"]>("GET", `/candidates/${candidateId}/duplicates`),
  });
}

/** "This may be the same person as …" banner on the profile, linking to the review screen. */
export function DuplicateBanner({ candidate }: { candidate: Candidate }) {
  const info = useDuplicateInfo(candidate.id);
  const cases = info.data?.open_cases ?? [];
  if (cases.length === 0) return null;
  return (
    <Alert color="orange" icon={<IconCopy size={18} />} mb="lg" title="Possible duplicate">
      <Stack gap={4}>
        {cases.map((k) => {
          const other = k.a.id === candidate.id ? k.b : k.a;
          return (
            <Text key={k.id} size="sm">
              May be the same person as <b>{other.full_name}</b> ({other.code}): {k.reasons.filter((r) => r.points > 0)
                .map((r) => r.detail.toLowerCase()).slice(0, 2).join(", ")}.{" "}
              <Anchor component={Link} to={`/duplicates/${k.id}`} size="sm">Review</Anchor>
            </Text>
          );
        })}
      </Stack>
    </Alert>
  );
}

/** Merges this profile took part in, with "undo" for people who may merge. */
export function MergeHistoryPanel({ candidate }: { candidate: Candidate }) {
  const { data: me } = useMe();
  const qc = useQueryClient();
  const info = useDuplicateInfo(candidate.id);
  const [undoing, setUndoing] = useState<Schemas["MergeOut"] | null>(null);
  const unmerge = useMutation({
    mutationFn: (id: string) => api("POST", `/merges/${id}/unmerge`),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["candidates"] });
      await qc.invalidateQueries({ queryKey: ["duplicates"] });
      notifications.show({ color: "teal", message: "Merge reversed. Both profiles are active again." });
      setUndoing(null);
    },
    onError: (err) => { notifications.show({ color: "red", title: "Not reversed", message: errorMessage(err) }); setUndoing(null); },
  });
  const merges = info.data?.merges ?? [];
  if (merges.length === 0) return null;
  return (
    <Card withBorder padding="lg">
      <Title order={2} size="h5" mb="sm">Merge history</Title>
      <Stack gap="sm">
        {merges.map((m) => (
          <Group key={m.id} justify="space-between" wrap="nowrap" align="flex-start">
            <div>
              <Group gap={4}>
                <IconGitMerge size={14} />
                <Text size="sm">
                  <Anchor component={Link} to={`/candidates/${m.merged_id}`} size="sm">{m.merged_code}</Anchor> merged into {m.master_code}
                </Text>
              </Group>
              <Text size="xs" c="dimmed">{m.merged_by_name ?? "—"}, {formatDateTime(m.merged_at)}</Text>
              {m.unmerged_at && <Text size="xs" c="orange">Reversed by {m.unmerged_by_name ?? "—"}, {formatDateTime(m.unmerged_at)}</Text>}
              {m.conflicts.length > 0 && <Text size="xs" c="dimmed">{m.conflicts.length} application(s) stayed with the retired profile</Text>}
            </div>
            {!m.unmerged_at && can(me, "duplicate.merge") && (
              <Button size="compact-xs" variant="subtle" color="orange" onClick={() => setUndoing(m)}>Undo</Button>
            )}
          </Group>
        ))}
      </Stack>
      {undoing && (
        <ConfirmModal opened title="Reverse this merge?" confirmLabel="Reverse merge" danger busy={unmerge.isPending}
          message={<>{undoing.merged_code} becomes an active profile again and everything that moved goes back to it.
            If {undoing.master_code} was edited after the merge, those edits are kept.</>}
          onConfirm={() => unmerge.mutate(undoing.id)} onClose={() => setUndoing(null)} />
      )}
    </Card>
  );
}
