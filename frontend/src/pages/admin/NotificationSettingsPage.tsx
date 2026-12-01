import { Button, Card, Group, NumberInput, SimpleGrid, Skeleton, Stack, Switch, Table, Text, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type Schemas } from "../../api/client";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";

type Admin = Schemas["NotificationAdminOut"];
type Settings = Schemas["NotificationSettings"];
type Rule = { enabled: boolean; email: boolean };
type NumberKey = "interview_reminder_hours" | "feedback_pending_hours" | "client_feedback_days" | "offer_followup_days"
  | "joining_reminder_days" | "deadline_warning_days" | "idle_days";

const TIMINGS: { key: NumberKey; label: string; min: number; max: number; fallback: number }[] = [
  { key: "interview_reminder_hours", label: "Remind before an interview (hours)", min: 1, max: 168, fallback: 24 },
  { key: "feedback_pending_hours", label: "Feedback pending after (hours)", min: 1, max: 336, fallback: 24 },
  { key: "client_feedback_days", label: "Client answer overdue after (days)", min: 1, max: 60, fallback: 5 },
  { key: "offer_followup_days", label: "Offer follow-up after (days)", min: 1, max: 60, fallback: 3 },
  { key: "joining_reminder_days", label: "Joining reminder (days before)", min: 0, max: 60, fallback: 3 },
  { key: "deadline_warning_days", label: "Deadline warning (days before)", min: 0, max: 60, fallback: 3 },
  { key: "idle_days", label: "Candidates waiting at a recruiter step (days)", min: 1, max: 60, fallback: 3 },
];

export function NotificationSettingsPage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["admin", "notifications"], queryFn: () => api<Admin>("GET", "/admin/notifications") });
  const [form, setForm] = useState<Settings | null>(null);
  const value = form ?? q.data?.settings;
  const save = useMutation({
    mutationFn: () => api<Admin>("PUT", "/admin/notifications", value),
    onSuccess: (data) => {
      qc.setQueryData(["admin", "notifications"], data);
      setForm(null);
      notifications.show({ color: "teal", message: "Saved." });
    },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  if (q.isPending) return <Skeleton h={320} />;
  if (q.error || !value) return <ErrorState error={q.error} onRetry={() => void q.refetch()} />;
  const set = (patch: Partial<Settings>) => setForm({ ...value, ...patch });
  const rules = (value.types ?? {}) as Record<string, Rule>;
  const ruleFor = (code: string): Rule => rules[code] ?? { enabled: true, email: false };
  const setType = (code: string, patch: Partial<Rule>) => set({ types: { ...rules, [code]: { ...ruleFor(code), ...patch } } });
  const saveButton = <Button loading={save.isPending} disabled={!form} onClick={() => save.mutate()}>Save</Button>;
  return (
    <>
      <PageHeader title="Notifications" description="Which notifications are sent, which may go by email, and when reminders fire." actions={saveButton} />
      <Stack gap="lg">
        <Card withBorder padding="lg">
          <Title order={2} size="h5">Kinds of notification</Title>
          <Text size="sm" c="dimmed" mb="md">
            Email goes only to people who keep it on in their own settings. Notifications carry names and titles, never contact details or CTC.
          </Text>
          <Table verticalSpacing="sm">
            <Table.Thead>
              <Table.Tr><Table.Th>Notification</Table.Th><Table.Th w={90}>On</Table.Th><Table.Th w={120}>Email allowed</Table.Th></Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {q.data.types.map((t) => {
                const rule = ruleFor(t.code);
                return (
                  <Table.Tr key={t.code}>
                    <Table.Td><Text size="sm" fw={500}>{t.label}</Text><Text size="xs" c="dimmed">{t.description}</Text></Table.Td>
                    <Table.Td>
                      <Switch aria-label={`${t.label} on`} checked={rule.enabled} onChange={(e) => setType(t.code, { enabled: e.currentTarget.checked })} />
                    </Table.Td>
                    <Table.Td>
                      <Switch aria-label={`${t.label} email allowed`} checked={rule.email} disabled={!rule.enabled}
                        onChange={(e) => setType(t.code, { email: e.currentTarget.checked })} />
                    </Table.Td>
                  </Table.Tr>
                );
              })}
            </Table.Tbody>
          </Table>
        </Card>
        <Card withBorder padding="lg">
          <Title order={2} size="h5" mb="md">Reminder timing</Title>
          <SimpleGrid cols={{ base: 1, sm: 2, md: 3 }}>
            {TIMINGS.map((t) => (
              <NumberInput key={t.key} label={t.label} min={t.min} max={t.max} value={value[t.key] ?? t.fallback}
                onChange={(v) => set({ [t.key]: typeof v === "number" ? v : t.min })} />
            ))}
          </SimpleGrid>
          <Switch mt="lg" checked={value.candidate_interview_reminder ?? true}
            onChange={(e) => set({ candidate_interview_reminder: e.currentTarget.checked })}
            label="Prepare a reminder email for the candidate before each interview"
            description="It waits in the recruiter's Messages drafts; the recruiter checks and sends it (approval rules still apply)." />
          <Group justify="flex-end" mt="md">{saveButton}</Group>
        </Card>
      </Stack>
    </>
  );
}
