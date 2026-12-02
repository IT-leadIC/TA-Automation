import {
  Alert, Badge, Button, Card, Grid, Group, NumberInput, Progress, Select, SimpleGrid, Skeleton, Stack, Switch, Table, Text,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconPlugConnected, IconPlugConnectedX } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type Schemas } from "../../api/client";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";

type Settings = Schemas["AISettingsOut"];
type Task = Schemas["TaskSettingsIO"];
type Weights = Schemas["WeightsOut"];
type Usage = { month_start: string; spent_usd: number; by_task: Record<string, { calls: number; failed: number; cost_usd: number }> };
type ModelInfo = { id: string; input_per_million_usd: number; output_per_million_usd: number };

const TASKS: Record<string, { label: string; hint: string }> = {
  "jd.parse": { label: "Read job descriptions", hint: "Suggests requirement fields from the JD text." },
  "resume.parse": { label: "Read resumes", hint: "Suggests profile details. Contact details are removed first." },
  "match.explain": { label: "Explain matches", hint: "Writes a short explanation of a score. It never changes the score." },
  "message.draft": { label: "Draft messages", hint: "Suggests wording with placeholders; no candidate details are sent." },
  "screening.questions": { label: "Screening questions", hint: "Suggests questions from the requirement only." },
  "sourcing.strategy": { label: "Plan sourcing searches", hint: "Titles, search strings and filters from the requirement only." },
};
const EFFORT = [
  { value: "low", label: "Low (fastest, cheapest)" }, { value: "medium", label: "Medium" }, { value: "high", label: "High" },
];
const usd = (v: number) => `$${v.toFixed(2)}`;

function ProviderCard({ settings, usage }: { settings: Settings; usage?: Usage }) {
  const spent = settings.spent_this_month_usd;
  const pct = settings.monthly_budget_usd > 0 ? Math.min(100, (spent / settings.monthly_budget_usd) * 100) : 100;
  return (
    <SimpleGrid cols={{ base: 1, md: 2 }}>
      <Card withBorder padding="lg">
        <Group gap="sm" wrap="nowrap">
          {settings.live_provider ? <IconPlugConnected size={28} color="var(--mantine-color-teal-6)" />
            : <IconPlugConnectedX size={28} color="var(--mantine-color-gray-6)" />}
          <div>
            <Text fw={500}>
              {settings.provider === "gemini" ? "Google Gemini is connected (free tier)"
                : settings.live_provider ? "Anthropic Claude is connected" : "Built-in rules only"}
            </Text>
            <Text size="sm" c="dimmed">
              {settings.provider === "gemini"
                ? settings.candidate_data_to_ai
                  ? "Redacted text, including candidates' resumes, is sent to Gemini. Every call is recorded."
                  : "Only requirement details go to Gemini (sourcing plans, job descriptions, screening questions). Tasks that involve candidates use the built-in rules, because Google's free tier may use submitted content to improve its products."
                : settings.live_provider
                  ? "Redacted text is sent to the AI service. Every call is recorded with its cost."
                  : "No AI key is configured on the server, so suggestions use simple built-in rules and cost nothing."}
            </Text>
          </div>
        </Group>
      </Card>
      <Card withBorder padding="lg">
        <Group justify="space-between">
          <Text fw={500}>Spent this month</Text>
          <Text fw={500}>{usd(spent)} <Text span c="dimmed" size="sm">of {usd(settings.monthly_budget_usd)}</Text></Text>
        </Group>
        <Progress value={pct} mt="sm" color={pct >= 90 ? "red" : pct >= 70 ? "orange" : "teal"} />
        <Text size="xs" c="dimmed" mt={6}>
          When the budget is used up, AI features pause until next month{usage ? ` (counting from ${usage.month_start})` : ""}.
        </Text>
      </Card>
    </SimpleGrid>
  );
}

function TaskSettingsCard({ settings }: { settings: Settings }) {
  const qc = useQueryClient();
  const [budget, setBudget] = useState<number>(settings.monthly_budget_usd);
  const [tasks, setTasks] = useState<Record<string, Task>>(settings.tasks);
  const models = (settings.models as ModelInfo[]).map((m) => ({
    value: m.id, label: `${m.id} (${usd(m.input_per_million_usd)} / ${usd(m.output_per_million_usd)} per M tokens)`,
  }));
  const save = useMutation({
    mutationFn: () => api<Settings>("PUT", "/admin/ai/settings", { monthly_budget_usd: budget, tasks }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["admin", "ai"] });
      notifications.show({ color: "teal", message: "AI settings saved." });
    },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  const setTask = (key: string, patch: Partial<Task>) => setTasks((t) => ({ ...t, [key]: { ...t[key]!, ...patch } }));

  return (
    <Card withBorder padding="lg">
      <Title order={2} size="h5" mb="md">AI tasks</Title>
      <Stack>
        <NumberInput label="Monthly budget (USD)" min={0} max={10000} w={220} value={budget} prefix="$"
          onChange={(v) => setBudget(typeof v === "number" ? v : 0)} />
        <Table verticalSpacing="sm">
          <Table.Thead>
            <Table.Tr><Table.Th>Task</Table.Th><Table.Th w={90}>On</Table.Th><Table.Th>Model</Table.Th><Table.Th w={210}>Effort</Table.Th></Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {Object.entries(tasks).map(([key, t]) => (
              <Table.Tr key={key}>
                <Table.Td>
                  <Text size="sm" fw={500}>{TASKS[key]?.label ?? key}</Text>
                  <Text size="xs" c="dimmed">{TASKS[key]?.hint}</Text>
                </Table.Td>
                <Table.Td><Switch checked={t.enabled} aria-label={`Enable ${TASKS[key]?.label ?? key}`}
                  onChange={(e) => setTask(key, { enabled: e.currentTarget.checked })} /></Table.Td>
                <Table.Td><Select data={models} value={t.model} allowDeselect={false} aria-label="Model"
                  onChange={(v) => v && setTask(key, { model: v })} /></Table.Td>
                <Table.Td><Select data={EFFORT} value={t.effort} allowDeselect={false} aria-label="Effort"
                  onChange={(v) => v && setTask(key, { effort: v })} /></Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        <Group justify="flex-end"><Button loading={save.isPending} onClick={() => save.mutate()}>Save AI settings</Button></Group>
      </Stack>
    </Card>
  );
}

function WeightsCard({ profile }: { profile: Weights }) {
  const qc = useQueryClient();
  const [weights, setWeights] = useState<Record<string, number>>(profile.weights);
  const total = Object.values(weights).reduce((a, b) => a + b, 0);
  const save = useMutation({
    mutationFn: () => api<Weights>("PUT", "/admin/scoring-profile", { weights }),
    onSuccess: async (p) => {
      await qc.invalidateQueries({ queryKey: ["admin", "scoring-profile"] });
      notifications.show({ color: "teal", message: `Scoring weights saved as version ${p.version}.` });
    },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  return (
    <Card withBorder padding="lg">
      <Group justify="space-between" mb="xs">
        <Title order={2} size="h5">Match score weights</Title>
        <Badge variant="light" color="gray">Version {profile.version}</Badge>
      </Group>
      <Text size="sm" c="dimmed" mb="md">
        Scores are calculated by a fixed formula with these weights, not by the AI. They must add up to 100.
        Saving creates a new version; scores already stored on pipelines are not recalculated.
      </Text>
      <Grid>
        {Object.entries(weights).map(([key, value]) => (
          <Grid.Col key={key} span={{ base: 12, sm: 6, md: 4 }}>
            <NumberInput label={profile.labels[key] ?? key} min={0} max={100} suffix="%" value={value}
              onChange={(v) => setWeights((w) => ({ ...w, [key]: typeof v === "number" ? v : 0 }))} />
          </Grid.Col>
        ))}
      </Grid>
      <Group justify="space-between" mt="md">
        <Text size="sm" c={total === 100 ? "teal" : "red"}>Total: {total}%</Text>
        <Button disabled={total !== 100} loading={save.isPending} onClick={() => save.mutate()}>Save weights</Button>
      </Group>
    </Card>
  );
}

function UsageCard({ usage }: { usage: Usage }) {
  const rows = Object.entries(usage.by_task);
  return (
    <Card withBorder padding={0}>
      <Title order={2} size="h5" p="md" pb="xs">Usage since {usage.month_start}</Title>
      <Table verticalSpacing="sm">
        <Table.Thead><Table.Tr><Table.Th>Task</Table.Th><Table.Th>Calls</Table.Th><Table.Th>Failed or refused</Table.Th>
          <Table.Th>Cost</Table.Th></Table.Tr></Table.Thead>
        <Table.Tbody>
          {rows.map(([task, u]) => (
            <Table.Tr key={task}>
              <Table.Td>{TASKS[task]?.label ?? task}</Table.Td><Table.Td>{u.calls}</Table.Td>
              <Table.Td>{u.failed}</Table.Td><Table.Td>{usd(u.cost_usd)}</Table.Td>
            </Table.Tr>
          ))}
          {rows.length === 0 && (
            <Table.Tr><Table.Td colSpan={4}><Text size="sm" c="dimmed" ta="center" py="sm">No AI calls this month.</Text></Table.Td></Table.Tr>
          )}
        </Table.Tbody>
      </Table>
    </Card>
  );
}

export function AISettingsPage() {
  const settings = useQuery({ queryKey: ["admin", "ai", "settings"], queryFn: () => api<Settings>("GET", "/admin/ai/settings") });
  const usage = useQuery({ queryKey: ["admin", "ai", "usage"], queryFn: () => api<Usage>("GET", "/admin/ai/usage") });
  const profile = useQuery({ queryKey: ["admin", "scoring-profile"], queryFn: () => api<Weights>("GET", "/admin/scoring-profile") });

  return (
    <>
      <PageHeader title="AI and matching"
        description="AI only suggests: recruiters review every suggestion, and no candidate is rejected or hired by the AI." />
      {settings.isPending || profile.isPending ? <Stack><Skeleton h={90} /><Skeleton h={240} /></Stack>
        : settings.error ? <ErrorState error={settings.error} onRetry={() => void settings.refetch()} />
        : profile.error ? <ErrorState error={profile.error} onRetry={() => void profile.refetch()} /> : (
        <Stack gap="lg">
          <ProviderCard settings={settings.data} usage={usage.data} />
          {/* Keyed by the saved values so the form resets after a save elsewhere. */}
          <TaskSettingsCard key={JSON.stringify(settings.data.tasks) + settings.data.monthly_budget_usd} settings={settings.data} />
          <WeightsCard key={profile.data.version} profile={profile.data} />
          {usage.data ? <UsageCard usage={usage.data} />
            : usage.error ? <Alert color="orange">{errorMessage(usage.error)}</Alert> : null}
        </Stack>
      )}
    </>
  );
}
