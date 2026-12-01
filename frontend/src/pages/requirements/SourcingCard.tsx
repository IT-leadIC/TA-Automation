import {
  Alert, Badge, Button, Card, Code, CopyButton, Group, Modal, NumberInput, Select, Skeleton, Stack, Table, Tabs, Text,
  Textarea, TextInput, Title, Tooltip,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconCheck, IconCopy, IconFileImport, IconFlask, IconListSearch } from "@tabler/icons-react";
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

function SearchString({ label, value, hint }: { label: string; value: string; hint: string }) {
  return (
    <div>
      <Group justify="space-between" mb={4}>
        <Text size="sm" fw={500}>{label} <Text span size="xs" c="dimmed">{hint}</Text></Text>
        <CopyButton value={value}>
          {({ copied, copy }) => (
            <Button size="compact-xs" variant="subtle" onClick={copy}
              leftSection={copied ? <IconCheck size={12} /> : <IconCopy size={12} />}>
              {copied ? "Copied" : "Copy"}
            </Button>
          )}
        </CopyButton>
      </Group>
      <Code block style={{ whiteSpace: "pre-wrap" }}>{value || "Add a title and mandatory skills to the requirement first."}</Code>
    </div>
  );
}

function LogRunModal({ requirement, search, onClose }: { requirement: Requirement; search: Search; onClose: () => void }) {
  const qc = useQueryClient();
  const [source, setSource] = useState<string>(search.connectors[0]?.key ?? "other");
  const [query, setQuery] = useState(search.boolean);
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
        <Textarea label="Search used" autosize minRows={2} maxRows={6} value={query}
          onChange={(e) => setQuery(e.currentTarget.value)} />
        <NumberInput label="Profiles found" min={0} value={found ?? ""} w={200}
          onChange={(v) => setFound(typeof v === "number" ? v : null)} />
        <TextInput label="Note" placeholder="e.g. Resdex, active in last 3 months" value={note}
          onChange={(e) => setNote(e.currentTarget.value)} />
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>Cancel</Button>
          <Button loading={save.isPending} disabled={!query.trim()} onClick={() => save.mutate()}>Save</Button>
        </Group>
      </Stack>
    </Modal>
  );
}

/** Assisted sourcing (ADR-010): LeadIC writes the search, the recruiter runs it on the platform and imports results. */
export function SourcingCard({ requirement }: { requirement: Requirement }) {
  const navigate = useNavigate();
  const [logging, setLogging] = useState(false);
  const search = useQuery({
    queryKey: ["requirements", "sourcing-search", requirement.id, requirement.version],
    queryFn: () => api<Search>("GET", `/requirements/${requirement.id}/sourcing/search`),
  });
  const runs = useQuery({
    queryKey: ["requirements", "sourcing-runs", requirement.id],
    queryFn: () => api<Run[]>("GET", `/requirements/${requirement.id}/sourcing/runs`),
  });
  const mock = useMutation({
    mutationFn: (source: string) =>
      api<Schemas["MockSearchOut"]>("POST", `/requirements/${requirement.id}/sourcing/mock-search`, { source }),
    onSuccess: (res) => navigate(`/imports/${res.import_id}`),
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  const importUrl = (source: string) => `/imports/new?requirement=${requirement.id}&source=${source}`;

  return (
    <Card withBorder padding={0}>
      <Group justify="space-between" p="md" pb="xs">
        <Title order={2} size="h5">External sourcing</Title>
        {search.data && (
          <Button size="xs" variant="light" leftSection={<IconListSearch size={14} />} onClick={() => setLogging(true)}>
            Record a search
          </Button>
        )}
      </Group>
      {search.isPending ? <Stack p="md"><Skeleton h={60} /></Stack>
        : search.error ? <ErrorState error={search.error} onRetry={() => void search.refetch()} /> : (
        <Stack p="md" pt={0} gap="md">
          <Text size="sm" c="dimmed">
            Search with LeadIC's own licence on each platform, then import the results here. LeadIC does not connect
            to these platforms or read their pages.
          </Text>
          <SearchString label="Search string" hint="title and every mandatory skill" value={search.data.boolean} />
          <SearchString label="Broader search" hint="when the first finds too few" value={search.data.broad} />
          {Object.keys(search.data.filters).length > 0 && (
            <Table withRowBorders={false} verticalSpacing={2}>
              <Table.Tbody>
                {Object.entries(search.data.filters).map(([k, v]) => (
                  <Table.Tr key={k}><Table.Td w={220}><Text size="sm" c="dimmed">{k}</Text></Table.Td>
                    <Table.Td><Text size="sm">{v}</Text></Table.Td></Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          )}
          {search.data.connectors.length === 0 ? (
            <Alert color="gray">All external platforms are switched off by an administrator.</Alert>
          ) : (
            <Tabs defaultValue={search.data.connectors[0]!.key} variant="outline">
              <Tabs.List>
                {search.data.connectors.map((c) => <Tabs.Tab key={c.key} value={c.key}>{c.label}</Tabs.Tab>)}
              </Tabs.List>
              {search.data.connectors.map((c) => (
                <Tabs.Panel key={c.key} value={c.key} pt="sm">
                  <Group justify="space-between" wrap="wrap">
                    <Text size="sm" c="dimmed">Import: {c.file_hint}.</Text>
                    <Group gap="xs">
                      {c.mode === "mock" && (
                        <Tooltip label="Test mode: creates sample profiles, never real people">
                          <Button size="xs" variant="default" leftSection={<IconFlask size={14} />}
                            loading={mock.isPending && mock.variables === c.key} onClick={() => mock.mutate(c.key)}>
                            Sample search
                          </Button>
                        </Tooltip>
                      )}
                      <Button size="xs" leftSection={<IconFileImport size={14} />} component={Link} to={importUrl(c.key)}>
                        Import results
                      </Button>
                    </Group>
                  </Group>
                </Tabs.Panel>
              ))}
            </Tabs>
          )}
        </Stack>
      )}
      {(runs.data?.length ?? 0) > 0 && (
        <Table.ScrollContainer minWidth={700}>
          <Table verticalSpacing="xs">
            <Table.Thead>
              <Table.Tr><Table.Th>When</Table.Th><Table.Th>Platform</Table.Th><Table.Th>Found</Table.Th>
                <Table.Th>Imported</Table.Th><Table.Th>By</Table.Th></Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {runs.data!.map((r) => (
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
      )}
      {logging && search.data && <LogRunModal requirement={requirement} search={search.data} onClose={() => setLogging(false)} />}
    </Card>
  );
}
