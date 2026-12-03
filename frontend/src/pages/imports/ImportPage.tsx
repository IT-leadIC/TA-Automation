import {
  Alert, Anchor, Badge, Button, Card, Checkbox, Group, Progress, Select, Skeleton, Stack, Switch, Table, Text, TextInput,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconAlertCircle, IconArrowLeft } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { api, type Schemas } from "../../api/client";
import { can, useMe } from "../../auth/session";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";
import { SOURCE } from "../../lib/labels";
import { OUTCOME, OutcomeCounts } from "../requirements/SourcingCard";
import { BATCH_STATUS, KIND } from "./ImportsPage";

type Batch = Schemas["BatchOut"];
type Row = Schemas["RowOut"];

const batchKey = (id: string) => ["imports", id] as const;
const rowsKey = (id: string) => ["imports", id, "rows"] as const;

function MappingTable({ batch, rows, mapping, onChange }: {
  batch: Batch; rows: Row[]; mapping: Record<string, string>; onChange: (m: Record<string, string>) => void;
}) {
  const fieldOptions = [{ value: "ignore", label: "— Do not import —" },
    ...batch.fields.map((f) => ({ value: f.key, label: f.label }))];
  const used = new Set(Object.values(mapping).filter((f) => f !== "ignore"));
  const example = (h: string) => rows.map((r) => String(r.data?.[h] ?? "")).find((v) => v) ?? "";
  return (
    <Table verticalSpacing="xs">
      <Table.Thead><Table.Tr><Table.Th>Column in the file</Table.Th><Table.Th>Example</Table.Th>
        <Table.Th w={260}>LeadIC field</Table.Th></Table.Tr></Table.Thead>
      <Table.Tbody>
        {batch.headers.map((h) => (
          <Table.Tr key={h}>
            <Table.Td><Text size="sm" fw={500}>{h}</Text></Table.Td>
            <Table.Td><Text size="sm" c="dimmed" lineClamp={1} maw={320}>{example(h) || "—"}</Text></Table.Td>
            <Table.Td>
              <Select size="xs" aria-label={`Field for ${h}`} allowDeselect={false} value={mapping[h] ?? "ignore"}
                data={fieldOptions.map((o) => ({ ...o, disabled: o.value !== "ignore" && o.value !== mapping[h] && used.has(o.value) }))}
                onChange={(v) => v && onChange({ ...mapping, [h]: v })} />
            </Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}

function PeopleTable({ batch, rows }: { batch: Batch; rows: Row[] }) {
  const qc = useQueryClient();
  const edit = useMutation({
    mutationFn: ({ row, body }: { row: Row; body: { full_name?: string; skip?: boolean } }) =>
      api<Row>("PATCH", `/imports/${batch.id}/rows/${row.id}`, body),
    onSuccess: async () => { await qc.invalidateQueries({ queryKey: rowsKey(batch.id) }); },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  return (
    <Table.ScrollContainer minWidth={760}>
      <Table verticalSpacing="xs">
        <Table.Thead><Table.Tr><Table.Th>{batch.kind === "resumes" ? "File" : "Profile"}</Table.Th><Table.Th>Name</Table.Th>
          <Table.Th>Email</Table.Th><Table.Th>Mobile</Table.Th><Table.Th w={90}>Import</Table.Th></Table.Tr></Table.Thead>
        <Table.Tbody>
          {rows.map((r) => {
            const d = (r.data ?? {}) as Record<string, string | boolean | string[] | undefined>;
            const skills = batch.kind === "resumes" && Array.isArray(d.skills) ? d.skills : [];
            const rejected = r.outcome === "rejected";
            return (
              <Table.Tr key={r.id} opacity={r.outcome ? 0.6 : 1}>
                <Table.Td>
                  <Text size="sm" lineClamp={1} maw={220}>{String(d.file_name ?? d.external_id ?? r.row_number)}</Text>
                  {rejected && <Text size="xs" c="red">{r.message}</Text>}
                  {d.text_found === false && <Text size="xs" c="orange">No text found (scanned image?)</Text>}
                  {skills.length > 0 && (
                    <Text size="xs" c="dimmed" lineClamp={2} maw={220}>Skills found: {skills.join(", ")}</Text>
                  )}
                </Table.Td>
                <Table.Td>
                  {rejected ? "—" : (
                    <TextInput size="xs" aria-label={`Name in row ${r.row_number}`} defaultValue={String(d.full_name ?? "")}
                      placeholder="Type the name" error={!d.full_name && !r.outcome ? true : undefined}
                      disabled={r.outcome === "skipped"}
                      onBlur={(e) => {
                        const v = e.currentTarget.value.trim();
                        if (v && v !== d.full_name) edit.mutate({ row: r, body: { full_name: v } });
                      }} />
                  )}
                </Table.Td>
                <Table.Td><Text size="sm">{String(d.email || "—")}</Text></Table.Td>
                <Table.Td><Text size="sm">{String(d.phone || "—")}</Text></Table.Td>
                <Table.Td>
                  {!rejected && <Checkbox aria-label={`Import row ${r.row_number}`} checked={r.outcome !== "skipped"}
                    onChange={(e) => edit.mutate({ row: r, body: { skip: !e.currentTarget.checked } })} />}
                </Table.Td>
              </Table.Tr>
            );
          })}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
}

function Review({ batch, rows }: { batch: Batch; rows: Row[] }) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const [mapping, setMapping] = useState<Record<string, string>>(batch.mapping);
  const [entitled, setEntitled] = useState(false);
  const [addToPipeline, setAddToPipeline] = useState(!!batch.requirement_id && can(me, "application.manage"));
  const unnamed = batch.kind !== "spreadsheet" && rows.some((r) => !r.outcome && !(r.data as { full_name?: string })?.full_name);
  const noName = batch.kind === "spreadsheet" && !Object.values(mapping).includes("full_name");
  const confirm = useMutation({
    mutationFn: () => api<Batch>("POST", `/imports/${batch.id}/confirm`, {
      mapping: batch.kind === "spreadsheet" ? mapping : null, entitled, add_to_pipeline: addToPipeline }),
    onSuccess: (b) => qc.setQueryData(batchKey(batch.id), b),
  });
  const cancel = useMutation({
    mutationFn: () => api<Batch>("POST", `/imports/${batch.id}/cancel`),
    onSuccess: (b) => qc.setQueryData(batchKey(batch.id), b),
  });

  return (
    <Stack>
      <Card withBorder padding={batch.kind === "spreadsheet" ? "lg" : 0}>
        {batch.kind === "spreadsheet" ? (
          <>
            <Title order={2} size="h5" mb="xs">Match the columns</Title>
            <Text size="sm" c="dimmed" mb="md">
              Columns were matched by their names{batch.source ? ` and your last ${SOURCE[batch.source] ?? ""} import` : ""}.
              Check each one. Experience, CTC ("12.5 Lacs") and notice ("30 Days") are converted for you.
            </Text>
            <MappingTable batch={batch} rows={rows} mapping={mapping} onChange={setMapping} />
          </>
        ) : <PeopleTable batch={batch} rows={rows} />}
      </Card>
      <Card withBorder padding="lg">
        <Stack gap="sm">
          <Text size="sm">
            {batch.rows_total} {batch.kind === "spreadsheet" ? "rows" : "profiles"}. People already in the database (same
            email or LinkedIn) are updated, not added twice: only empty fields are filled. Possible duplicates go to
            duplicate review.
          </Text>
          {batch.requirement_id && can(me, "application.manage") && (
            <Switch checked={addToPipeline} onChange={(e) => setAddToPipeline(e.currentTarget.checked)}
              label={`Also add everyone to the pipeline of "${batch.requirement_title}"`} />
          )}
          <Checkbox checked={entitled} onChange={(e) => setEntitled(e.currentTarget.checked)}
            label="I confirm LeadIC may use this data under the source platform's terms (for example, it was exported or downloaded within LeadIC's subscription)." />
          {confirm.error && <Alert color="red" icon={<IconAlertCircle size={18} />}>{errorMessage(confirm.error)}</Alert>}
          {unnamed && <Text size="sm" c="orange">Some resumes have no name. Type one, or untick them to skip.</Text>}
          <Group justify="space-between">
            <Button variant="subtle" color="red" loading={cancel.isPending} onClick={() => cancel.mutate()}>Cancel import</Button>
            <Button disabled={!entitled || noName || unnamed} loading={confirm.isPending} onClick={() => confirm.mutate()}>
              Start import
            </Button>
          </Group>
        </Stack>
      </Card>
    </Stack>
  );
}

function Running({ batch }: { batch: Batch }) {
  const qc = useQueryClient();
  const running = useRef(false);
  const [error, setError] = useState<unknown>(null);
  const step = useMutation({
    mutationFn: () => api<Batch>("POST", `/imports/${batch.id}/process`),
    onSuccess: async (b) => {
      qc.setQueryData(batchKey(batch.id), b);
      if (b.status !== "processing") await qc.invalidateQueries({ queryKey: rowsKey(batch.id) });
    },
  });
  useEffect(() => {
    if (running.current) return;
    running.current = true;
    (async () => {
      try {
        for (let i = 0; i < 100; i++) {
          const b = await step.mutateAsync();
          if (b.status !== "processing") break;
        }
      } catch (err) {
        setError(err);
      } finally {
        running.current = false;
      }
    })();
    // Run once per mount: each request imports the next chunk until the import is finished.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [batch.id]);
  const done = batch.rows_total - (batch.counts.pending ?? 0);
  return (
    <Card withBorder padding="lg">
      <Stack gap="xs">
        <Text fw={500}>Importing… {done} of {batch.rows_total}</Text>
        <Progress value={batch.rows_total ? (done / batch.rows_total) * 100 : 0} animated />
        <OutcomeCounts counts={Object.fromEntries(Object.entries(batch.counts).filter(([k]) => k !== "pending"))} />
        {error ? (
          <Alert color="red">{errorMessage(error)} Reload the page to continue where it stopped.</Alert>
        ) : <Text size="xs" c="dimmed">You can leave this page; open the import again to continue.</Text>}
      </Stack>
    </Card>
  );
}

function Results({ batch, rows }: { batch: Batch; rows: Row[] }) {
  const [filter, setFilter] = useState<string | null>(null);
  const shown = filter ? rows.filter((r) => (r.outcome ?? "pending") === filter) : rows;
  return (
    <Card withBorder padding={0}>
      <Group justify="space-between" p="md">
        <OutcomeCounts counts={batch.counts} />
        <Select size="xs" placeholder="All results" clearable w={220} value={filter} onChange={setFilter} aria-label="Filter results"
          data={Object.keys(batch.counts).map((k) => ({ value: k, label: OUTCOME[k]?.label ?? k }))} />
      </Group>
      <Table.ScrollContainer minWidth={760}>
        <Table verticalSpacing="xs">
          <Table.Thead><Table.Tr><Table.Th w={70}>Row</Table.Th><Table.Th>Result</Table.Th><Table.Th>Candidate</Table.Th>
            <Table.Th>Details</Table.Th></Table.Tr></Table.Thead>
          <Table.Tbody>
            {shown.map((r) => (
              <Table.Tr key={r.id}>
                <Table.Td><Text size="sm">{r.row_number}</Text></Table.Td>
                <Table.Td>
                  <Badge size="sm" variant="light" color={OUTCOME[r.outcome ?? "pending"]?.color}>
                    {OUTCOME[r.outcome ?? "pending"]?.label}
                  </Badge>
                  {r.added_to_pipeline && <Text size="xs" c="dimmed">Added to pipeline</Text>}
                </Table.Td>
                <Table.Td>
                  {r.candidate_id
                    ? <Anchor component={Link} to={`/candidates/${r.candidate_id}`} size="sm">{r.candidate_name} ({r.candidate_code})</Anchor>
                    : <Text size="sm" c="dimmed">—</Text>}
                </Table.Td>
                <Table.Td><Text size="xs" c="dimmed">{r.message ?? ""}</Text></Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      {(batch.counts.flagged ?? 0) > 0 && (
        <Text size="sm" p="md">
          <Anchor component={Link} to="/duplicates">Open duplicate review</Anchor> to decide on profiles that look like existing ones.
        </Text>
      )}
    </Card>
  );
}

export function ImportPage() {
  const { importId = "" } = useParams();
  const batch = useQuery({ queryKey: batchKey(importId), queryFn: () => api<Batch>("GET", `/imports/${importId}`) });
  const status = batch.data?.status;
  const rows = useQuery({
    queryKey: rowsKey(importId),
    queryFn: () => api<Row[]>("GET", `/imports/${importId}/rows?limit=${status === "pending" ? 200 : 500}`),
    enabled: !!status && status !== "processing",
  });

  return (
    <>
      <Anchor component={Link} to="/imports" size="sm"><Group gap={4}><IconArrowLeft size={14} />Imports</Group></Anchor>
      {batch.isPending ? <Skeleton h={200} mt="md" />
        : batch.error ? <ErrorState error={batch.error} onRetry={() => void batch.refetch()} /> : (
        <>
          <PageHeader title={batch.data.file_name ?? KIND[batch.data.kind]!}
            description={`${KIND[batch.data.kind]} from ${SOURCE[batch.data.source] ?? batch.data.source}`
              + (batch.data.requirement_title ? ` for ${batch.data.requirement_title}` : "")}
            actions={<Badge size="lg" variant="light" color={BATCH_STATUS[batch.data.status]?.color}>
              {BATCH_STATUS[batch.data.status]?.label}</Badge>} />
          {status === "processing" ? <Running batch={batch.data} />
            : rows.isPending ? <Skeleton h={200} />
            : rows.error ? <ErrorState error={rows.error} onRetry={() => void rows.refetch()} />
            : status === "pending" ? <Review batch={batch.data} rows={rows.data} />
            : <Results batch={batch.data} rows={rows.data} />}
        </>
      )}
    </>
  );
}
