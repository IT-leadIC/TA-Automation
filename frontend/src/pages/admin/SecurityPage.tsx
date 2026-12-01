import { Button, Card, Group, NumberInput, SimpleGrid, Skeleton, Stack, Switch, Text, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type Schemas } from "../../api/client";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";

type Settings = Schemas["SecuritySettings"];

export function SecurityPage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["admin", "security"], queryFn: () => api<Settings>("GET", "/admin/security") });
  const [form, setForm] = useState<Settings | null>(null);
  const value = form ?? q.data;
  const save = useMutation({
    mutationFn: () => api<Settings>("PUT", "/admin/security", value),
    onSuccess: (data) => {
      qc.setQueryData(["admin", "security"], data);
      void qc.invalidateQueries({ queryKey: ["privacy"] });
      setForm(null);
      notifications.show({ color: "teal", message: "Saved." });
    },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  if (q.isPending) return <Skeleton h={300} />;
  if (q.error || !value) return <ErrorState error={q.error} onRetry={() => void q.refetch()} />;
  const set = (patch: Partial<Settings>) => setForm({ ...value, ...patch });
  const num = (v: string | number, fallback: number) => (typeof v === "number" ? v : fallback);
  return (
    <>
      <PageHeader title="Security" description="Sign-in rules and how long candidate data is kept."
        actions={<Button disabled={!form} loading={save.isPending} onClick={() => save.mutate()}>Save</Button>} />
      <Stack gap="lg">
        <Card withBorder padding="lg">
          <Title order={2} size="h5" mb="sm">Sign-in</Title>
          <Switch checked={value.mfa_for_everyone ?? false} onChange={(e) => set({ mfa_for_everyone: e.currentTarget.checked })}
            label="Require two-step verification for everyone"
            description="Administrators and managers always need it. When on, recruiters and custom roles set it up at their next sign-in." />
          <Text size="xs" c="dimmed" mt="sm">Sessions end after 30 minutes without activity and after 12 hours in any case; passwords are checked against a list of breached passwords.</Text>
        </Card>
        <Card withBorder padding="lg">
          <Title order={2} size="h5" mb="sm">Candidate data</Title>
          <Stack>
            <NumberInput label="Answer data requests within (days)" w={280} min={1} max={90} value={value.dsr_due_days ?? 30}
              onChange={(v) => set({ dsr_due_days: num(v, 30) })} />
            <Switch checked={value.retention_enabled ?? false} onChange={(e) => set({ retention_enabled: e.currentTarget.checked })}
              label="Apply the retention period" description="Inactive candidates are asked whether to stay, then anonymised if they do not answer. Each step is started by an administrator." />
            <SimpleGrid cols={{ base: 1, sm: 2 }} maw={600}>
              <NumberInput label="Inactive for (months)" min={6} max={120} value={value.retention_inactive_months ?? 24}
                onChange={(v) => set({ retention_inactive_months: num(v, 24) })} />
              <NumberInput label="Wait for an answer (days)" min={7} max={180} value={value.retention_grace_days ?? 30}
                onChange={(v) => set({ retention_grace_days: num(v, 30) })} />
            </SimpleGrid>
            <Text size="xs" c="dimmed">LeadIC decided on no retention period (candidate data is kept); if candidates are asked to renew, they have 1 month to reply. Retention stays off.</Text>
          </Stack>
          <Group justify="flex-end" mt="md"><Button disabled={!form} loading={save.isPending} onClick={() => save.mutate()}>Save</Button></Group>
        </Card>
      </Stack>
    </>
  );
}
