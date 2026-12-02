import {
  Alert, Anchor, Badge, Box, Button, Card, Code, CopyButton, Group, List, Modal, NumberInput, Paper, Select, SimpleGrid, Skeleton,
  Stack, Table, Tabs, Text, Textarea, TextInput, ThemeIcon, Title, Tooltip,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import {
  IconCheck, IconCopy, IconExternalLink, IconFileImport, IconFlask, IconListSearch, IconRefresh, IconSparkles,
} from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, type Schemas } from "../../api/client";
import type { Requirement } from "../../api/queries";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { formatDateTime } from "../../lib/format";
import { SOURCE } from "../../lib/labels";

type Search = Schemas["SearchOut"];
type Run = Schemas["RunOut"];
type Strategy = Schemas["StrategyOut"];

export const OUTCOME: Record<string, { label: string; color: string }> = {
  created: { label: "New", color: "teal" },
  attached: { label: "Already in database", color: "blue" },
  flagged: { label: "Duplicate review", color: "orange" },
  rejected: { label: "Not imported", color: "red" },
  skipped: { label: "Skipped", color: "gray" },
  pending: { label: "Waiting", color: "gray" },
};

export function OutcomeCounts({ counts }: { counts: Record<string, number> }) {
  const entries = Object.entries(counts).filter(([, n]) => n > 0);
  if (entries.length === 0) return <Text size="xs" c="dimmed">—</Text>;
  return (
    <Group gap={4}>
      {entries.map(([k, n]) => (
        <Badge key={k} size="xs" variant="light" color={OUTCOME[k]?.color ?? "gray"}>{OUTCOME[k]?.label ?? k}: {n}</Badge>
      ))}
    </Group>
  );
}

/** Each platform's own site, opened in LeadIC's licensed account. LeadIC never reads these sites. */
const PLATFORM: Record<string, { label: string; site: string; siteLabel: string }> = {
  naukri: { label: "Naukri", site: "https://resdex.naukri.com/", siteLabel: "Open Naukri Resdex" },
  linkedin: { label: "LinkedIn", site: "https://www.linkedin.com/talent/", siteLabel: "Open LinkedIn Recruiter" },
  weekday: { label: "Weekday", site: "https://www.weekday.works/", siteLabel: "Open Weekday" },
};

const PROVIDER: Record<string, string> = { gemini: "Google Gemini", anthropic: "Claude", mock: "Built-in rules" };

function CopyBlock({ value }: { value: string }) {
  return (
    <Box pos="relative">
      <Code block style={{ whiteSpace: "pre-wrap", paddingRight: 90, fontSize: 13 }}>{value}</Code>
      <CopyButton value={value}>
        {({ copied, copy }) => (
          <Button size="compact-xs" variant={copied ? "filled" : "default"} onClick={copy}
            leftSection={copied ? <IconCheck size={12} /> : <IconCopy size={12} />} pos="absolute" top={8} right={8}>
            {copied ? "Copied" : "Copy"}
          </Button>
        )}
      </CopyButton>
    </Box>
  );
}

function Chips({ label, items, color, variant = "light" }: {
  label: string; items: string[]; color?: string; variant?: "light" | "outline";
}) {
  if (items.length === 0) return null;
  return (
    <Stack gap={6}>
      <Text size="xs" fw={600} c="dimmed" tt="uppercase">{label}</Text>
      <Group gap={6}>{items.map((t) => <Badge key={t} variant={variant} color={color} tt="none" size="md">{t}</Badge>)}</Group>
    </Stack>
  );
}

function Steps() {
  const steps = ["Plan the search with AI", "Search on the platform with LeadIC's login", "Import the results here"];
  return (
    <Group gap="lg" wrap="wrap">
      {steps.map((s, i) => (
        <Group key={s} gap={8} wrap="nowrap">
          <ThemeIcon size={22} radius="xl" variant="filled"><Text size="xs" fw={700}>{i + 1}</Text></ThemeIcon>
          <Text size="sm">{s}</Text>
        </Group>
      ))}
    </Group>
  );
}

function LogRunModal({ requirement, search, query: initial, onClose }: {
  requirement: Requirement; search: Search; query: string; onClose: () => void;
}) {
  const qc = useQueryClient();
  const [source, setSource] = useState<string>(search.connectors[0]?.key ?? "other");
  const [query, setQuery] = useState(initial);
  const [found, setFound] = useState<number | null>(null);
  const [note, setNote] = useState("");
  const save = useMutation({
    mutationFn: () => api<Run>("POST", `/requirements/${requirement.id}/sourcing/runs`, {
      source, query, filters: search.filters, results_found: found, note: note.trim() || null,
    }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["requirements", "sourcing-runs", requirement.id] });
      notifications.show({ color: "teal", message: "Search recorded." });
      onClose();
    },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  return (
    <Modal opened onClose={onClose} title="Record a search you ran" size="lg" centered>
      <Stack>
        <Select label="Platform" data={search.connectors.map((c) => ({ value: c.key, label: c.label }))} value={source}
          onChange={(v) => v && setSource(v)} allowDeselect={false} />
        <Textarea label="Search used" autosize minRows={2} maxRows={6} value={query} onChange={(e) => setQuery(e.currentTarget.value)} />
        <NumberInput label="Profiles found" min={0} value={found ?? ""} w={200} onChange={(v) => setFound(typeof v === "number" ? v : null)} />
        <TextInput label="Note" placeholder="e.g. Resdex, active in last 3 months" value={note} onChange={(e) => setNote(e.currentTarget.value)} />
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>Cancel</Button>
          <Button loading={save.isPending} disabled={!query.trim()} onClick={() => save.mutate()}>Save</Button>
        </Group>
      </Stack>
    </Modal>
  );
}

function PlatformPanel({ requirement, connector, query, howTo }: {
  requirement: Requirement; connector: Search["connectors"][number]; query: string; howTo: string;
}) {
  const navigate = useNavigate();
  const platform = PLATFORM[connector.key];
  const mock = useMutation({
    mutationFn: () => api<Schemas["MockSearchOut"]>("POST", `/requirements/${requirement.id}/sourcing/mock-search`, { source: connector.key }),
    onSuccess: (res) => navigate(`/imports/${res.import_id}`),
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  return (
    <Stack gap="sm" pt="md">
      <CopyBlock value={query} />
      {howTo && <Text size="sm" c="dimmed">{howTo}</Text>}
      <Group justify="space-between" wrap="wrap">
        <Text size="xs" c="dimmed">Import accepts: {connector.file_hint}.</Text>
        <Group gap="xs">
          {platform && (
            <Button size="xs" variant="default" component="a" href={platform.site} target="_blank" rel="noopener noreferrer"
              rightSection={<IconExternalLink size={14} />}>{platform.siteLabel}</Button>
          )}
          {connector.mode === "mock" && (
            <Tooltip label="Test mode: creates sample profiles, never real people">
              <Button size="xs" variant="default" leftSection={<IconFlask size={14} />} loading={mock.isPending} onClick={() => mock.mutate()}>
                Sample search
              </Button>
            </Tooltip>
          )}
          <Button size="xs" leftSection={<IconFileImport size={14} />} component={Link}
            to={`/imports/new?requirement=${requirement.id}&source=${connector.key}`}>Import results</Button>
        </Group>
      </Group>
    </Stack>
  );
}

/**
 * AI sourcing assistant (ADR-010, ADR-027): the AI plans the search from the requirement only; the recruiter runs it on
 * each platform with LeadIC's own licence and imports the results. LeadIC never connects to or reads these platforms.
 */
export function SourcingCard({ requirement }: { requirement: Requirement }) {
  const qc = useQueryClient();
  const [logging, setLogging] = useState(false);
  const key = ["requirements", "sourcing-assistant", requirement.id] as const;
  const search = useQuery({
    queryKey: ["requirements", "sourcing-search", requirement.id, requirement.version],
    queryFn: () => api<Search>("GET", `/requirements/${requirement.id}/sourcing/search`),
  });
  const strategy = useQuery({ queryKey: key, queryFn: () => api<Strategy | null>("GET", `/requirements/${requirement.id}/sourcing/assistant`) });
  const runs = useQuery({
    queryKey: ["requirements", "sourcing-runs", requirement.id],
    queryFn: () => api<Run[]>("GET", `/requirements/${requirement.id}/sourcing/runs`),
  });
  const generate = useMutation({
    mutationFn: () => api<Strategy>("POST", `/requirements/${requirement.id}/sourcing/assistant`),
    onSuccess: (data) => qc.setQueryData(key, data),
    onError: (err) => notifications.show({ color: "red", title: "Could not plan the search", message: errorMessage(err) }),
  });

  const plan = strategy.data ?? null;
  const s = plan?.strategy;
  const connectors = search.data?.connectors ?? [];
  const queryFor = (k: string) => s?.queries.find((q) => q.platform === k);
  const firstQuery = s?.queries[0]?.query ?? search.data?.boolean ?? "";

  return (
    <Card withBorder padding={0}>
      <Group justify="space-between" p="md" pb="sm" wrap="wrap">
        <Group gap="sm" wrap="nowrap">
          <ThemeIcon size={36} radius="md" variant="light"><IconSparkles size={20} /></ThemeIcon>
          <div>
            <Title order={2} size="h5">AI sourcing assistant</Title>
            <Text size="xs" c="dimmed">Plans the search for Naukri, LinkedIn and Weekday from this requirement.</Text>
          </div>
        </Group>
        <Group gap="xs">
          {search.data && (
            <Button size="xs" variant="default" leftSection={<IconListSearch size={14} />} onClick={() => setLogging(true)}>Record a search</Button>
          )}
          {s && (
            <Button size="xs" variant="light" leftSection={<IconRefresh size={14} />} loading={generate.isPending} onClick={() => generate.mutate()}>
              Regenerate
            </Button>
          )}
        </Group>
      </Group>

      <Stack p="md" pt={0} gap="md">
        {strategy.isPending || search.isPending ? <Skeleton h={120} /> : strategy.error ? (
          <ErrorState error={strategy.error} onRetry={() => void strategy.refetch()} />
        ) : !s || !plan ? (
          <Paper withBorder radius="md" p="lg" bg="var(--mantine-color-leadic-0)">
            <Stack gap="md">
              <Steps />
              <Text size="sm">
                The assistant reads only this requirement (title, skills, experience, locations), never candidates' details or the
                client's name. It suggests job titles, a search string for each platform, filters and what to check in the profiles.
              </Text>
              <Group>
                <Button leftSection={<IconSparkles size={16} />} loading={generate.isPending} onClick={() => generate.mutate()}>
                  Plan the search
                </Button>
                {generate.isPending && <Text size="sm" c="dimmed">Thinking… this takes a few seconds.</Text>}
              </Group>
            </Stack>
          </Paper>
        ) : (
          <>
            <Paper withBorder radius="md" p="md" bg="var(--mantine-color-leadic-0)">
              <Group justify="space-between" align="flex-start" wrap="nowrap" mb={6}>
                <Text size="xs" fw={600} c="leadic.8" tt="uppercase">Ideal candidate</Text>
                <Tooltip label={`Model: ${plan.model}`}>
                  <Badge variant="white" color="gray" tt="none" size="sm">
                    {PROVIDER[plan.provider] ?? plan.provider} · {formatDateTime(plan.created_at)}
                  </Badge>
                </Tooltip>
              </Group>
              <Text size="sm">{s.summary}</Text>
            </Paper>

            <SimpleGrid cols={{ base: 1, md: 2 }} spacing="lg">
              <Chips label="Job titles to search" items={s.title_variants} color="charcoal" variant="outline" />
              <Chips label="Must have" items={s.must_have} color="leadic" />
              <Chips label="Good to have" items={s.nice_to_have} color="blue" />
              <Chips label="Also search for" items={s.related_terms} color="gray" />
              {s.exclude_terms.length > 0 && <Chips label="Leave out" items={s.exclude_terms} color="red" />}
            </SimpleGrid>

            {connectors.length === 0 || !search.data ? (
              <Alert color="gray">All external platforms are switched off by an administrator.</Alert>
            ) : (
              <Tabs defaultValue={connectors[0]?.key} variant="pills" radius="md">
                <Tabs.List>
                  {connectors.map((c) => <Tabs.Tab key={c.key} value={c.key}>{PLATFORM[c.key]?.label ?? c.label}</Tabs.Tab>)}
                </Tabs.List>
                {connectors.map((c) => (
                  <Tabs.Panel key={c.key} value={c.key}>
                    <PlatformPanel requirement={requirement} connector={c} query={queryFor(c.key)?.query ?? search.data?.boolean ?? ""}
                      howTo={queryFor(c.key)?.how_to_use ?? ""} />
                  </Tabs.Panel>
                ))}
              </Tabs>
            )}

            <SimpleGrid cols={{ base: 1, md: 3 }} spacing="lg">
              {s.filters.length > 0 && (
                <Stack gap={6}>
                  <Text size="xs" fw={600} c="dimmed" tt="uppercase">Filters to set</Text>
                  <Table withRowBorders={false} verticalSpacing={2} horizontalSpacing={0}>
                    <Table.Tbody>
                      {s.filters.map((f) => (
                        <Table.Tr key={f.name}>
                          <Table.Td w="45%"><Text size="sm" c="dimmed">{f.name}</Text></Table.Td>
                          <Table.Td><Text size="sm">{f.value}</Text></Table.Td>
                        </Table.Tr>
                      ))}
                    </Table.Tbody>
                  </Table>
                </Stack>
              )}
              {s.target_companies.length > 0 && <Chips label="Where such people work" items={s.target_companies} color="charcoal" />}
              {s.review_tips.length > 0 && (
                <Stack gap={6}>
                  <Text size="xs" fw={600} c="dimmed" tt="uppercase">When reviewing profiles</Text>
                  <List size="sm" spacing={4}>{s.review_tips.map((t) => <List.Item key={t}>{t}</List.Item>)}</List>
                </Stack>
              )}
            </SimpleGrid>
            <Text size="xs" c="dimmed">
              AI suggestions help you search; they never decide who is suitable. Search only within LeadIC's platform licences.{" "}
              <Anchor component={Link} to="/imports" size="xs">All imports</Anchor>
            </Text>
          </>
        )}
      </Stack>

      {(runs.data?.length ?? 0) > 0 && (
        <>
          <Text size="xs" fw={600} c="dimmed" tt="uppercase" px="md" pb={4}>Searches run</Text>
          <Table.ScrollContainer minWidth={700}>
            <Table verticalSpacing="xs">
              <Table.Thead>
                <Table.Tr><Table.Th>When</Table.Th><Table.Th>Platform</Table.Th><Table.Th>Found</Table.Th>
                  <Table.Th>Imported</Table.Th><Table.Th>By</Table.Th></Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {(runs.data ?? []).map((r) => (
                  <Table.Tr key={r.id}>
                    <Table.Td>
                      <Tooltip label={r.query} multiline maw={480}><Text size="sm">{formatDateTime(r.created_at)}</Text></Tooltip>
                      {r.note && <Text size="xs" c="dimmed">{r.note}</Text>}
                    </Table.Td>
                    <Table.Td>
                      <Text size="sm">{SOURCE[r.source] ?? r.source}</Text>
                      {r.mode === "mock" && <Badge size="xs" color="grape" variant="light">sample</Badge>}
                    </Table.Td>
                    <Table.Td><Text size="sm">{r.results_found ?? "—"}</Text></Table.Td>
                    <Table.Td><OutcomeCounts counts={r.imported} /></Table.Td>
                    <Table.Td><Text size="sm">{r.created_by_name ?? "—"}</Text></Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        </>
      )}
      {logging && search.data && (
        <LogRunModal requirement={requirement} search={search.data} query={firstQuery} onClose={() => setLogging(false)} />
      )}
    </Card>
  );
}
