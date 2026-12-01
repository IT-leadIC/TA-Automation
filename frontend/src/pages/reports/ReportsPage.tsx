import { Button, Card, Group, NavLink, Select, SimpleGrid, Skeleton, Stack, Table, Text, TextInput, Title } from "@mantine/core";
import { IconDownload } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router";
import { api, downloadUrl, type Schemas } from "../../api/client";
import { useClientOptions } from "../../api/queries";
import { ErrorState } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";
import { formatDate } from "../../lib/labels";

type Report = Schemas["ReportOut"];

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

function presets(now = new Date()): { value: string; label: string; start: string; end: string }[] {
  const end = iso(now);
  const daysAgo = (n: number) => iso(new Date(now.getFullYear(), now.getMonth(), now.getDate() - n));
  const quarter = Math.floor(now.getMonth() / 3) * 3;
  const fyStartYear = now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1; // Indian financial year from April
  return [
    { value: "30d", label: "Last 30 days", start: daysAgo(29), end },
    { value: "month", label: "This month", start: iso(new Date(now.getFullYear(), now.getMonth(), 1)), end },
    { value: "quarter", label: "This quarter", start: iso(new Date(now.getFullYear(), quarter, 1)), end },
    { value: "fy", label: "This financial year", start: iso(new Date(fyStartYear, 3, 1)), end },
  ];
}

function cell(value: unknown, kind: string): string {
  if (value === null || value === undefined || value === "") return "—";
  if (kind === "pct") return `${Number(value).toFixed(1)}%`;
  if (kind === "int") return Number(value).toLocaleString("en-IN");
  if (kind === "num") return Number(value).toLocaleString("en-IN", { maximumFractionDigits: 1 });
  return String(value);
}

export function ReportsPage() {
  const [params, setParams] = useSearchParams();
  const ranges = presets();
  const fallback = ranges[0] as (typeof ranges)[number];
  const key = params.get("report") ?? "requirements";
  const start = params.get("start") ?? fallback.start;
  const end = params.get("end") ?? fallback.end;
  const clientId = params.get("client") ?? "";
  const set = (patch: Record<string, string | null>) => setParams((p) => {
    const next = new URLSearchParams(p);
    for (const [k, v] of Object.entries(patch)) {
      if (v) next.set(k, v); else next.delete(k);
    }
    return next;
  }, { replace: true });

  const list = useQuery({ queryKey: ["reports"], queryFn: () => api<Schemas["ReportInfo"][]>("GET", "/reports"), staleTime: Infinity });
  const clients = useClientOptions();
  const query = new URLSearchParams({ start, end, ...(clientId ? { client_id: clientId } : {}) }).toString();
  const report = useQuery({ queryKey: ["reports", key, query], queryFn: () => api<Report>("GET", `/reports/${key}?${query}`) });
  const info = list.data?.find((r) => r.key === key);

  return (
    <>
      <PageHeader title="Reports" description="MIS reports for any period, with Excel and CSV downloads. Reports hold counts and names, never contact details or salaries." />
      <SimpleGrid cols={{ base: 1, md: 4 }} spacing="lg">
        <Card withBorder padding="xs">
          {list.isPending ? <Skeleton h={300} /> : (list.data ?? []).map((r) => (
            <NavLink key={r.key} label={r.title} active={r.key === key} onClick={() => set({ report: r.key })}
              style={{ borderRadius: "var(--mantine-radius-sm)" }} />
          ))}
        </Card>
        <Stack style={{ gridColumn: "span 3" }} gap="md">
          <Card withBorder padding="md">
            <Group align="flex-end" wrap="wrap">
              <Select label="Period" w={190} placeholder="Custom" value={ranges.find((r) => r.start === start && r.end === end)?.value ?? null}
                data={ranges.map((r) => ({ value: r.value, label: r.label }))}
                onChange={(v) => { const r = ranges.find((x) => x.value === v); if (r) set({ start: r.start, end: r.end }); }} />
              <TextInput label="From" type="date" w={160} value={start} max={end} onChange={(e) => e.currentTarget.value && set({ start: e.currentTarget.value })} />
              <TextInput label="To" type="date" w={160} value={end} min={start} onChange={(e) => e.currentTarget.value && set({ end: e.currentTarget.value })} />
              <Select label="Client" w={220} clearable searchable placeholder="All clients" value={clientId || null}
                data={(clients.data ?? []).map((c) => ({ value: c.id, label: c.name }))} onChange={(v) => set({ client: v })} />
              <Group gap="xs" ml="auto">
                <Button component="a" variant="default" leftSection={<IconDownload size={16} />} href={downloadUrl(`/reports/${key}/export?format=xlsx&${query}`)}>Excel</Button>
                <Button component="a" variant="default" leftSection={<IconDownload size={16} />} href={downloadUrl(`/reports/${key}/export?format=csv&${query}`)}>CSV</Button>
              </Group>
            </Group>
          </Card>
          <Card withBorder padding={0}>
            <Stack gap={2} p="md" pb="xs">
              <Title order={2} size="h5">{report.data?.title ?? info?.title ?? "Report"}</Title>
              <Text size="sm" c="dimmed">
                {info?.description} {report.data && `${formatDate(report.data.start)} to ${formatDate(report.data.end)} · ${report.data.scope}.`}
              </Text>
            </Stack>
            {report.isPending ? <Skeleton h={200} m="md" /> : report.error ? <ErrorState error={report.error} onRetry={() => void report.refetch()} /> : (
              <>
                <Table.ScrollContainer minWidth={Math.max(600, report.data.columns.length * 110)}>
                  <Table verticalSpacing="xs" striped highlightOnHover>
                    <Table.Thead>
                      <Table.Tr>{report.data.columns.map((c) => <Table.Th key={c.key} ta={c.kind === "text" ? "left" : "right"}>{c.label}</Table.Th>)}</Table.Tr>
                    </Table.Thead>
                    <Table.Tbody>
                      {report.data.rows.map((r, i) => (
                        <Table.Tr key={i} fw={["Total", "All", "All rounds"].includes(String(r[report.data.columns[0]?.key ?? ""])) ? 600 : undefined}>
                          {report.data.columns.map((c) => (
                            <Table.Td key={c.key} ta={c.kind === "text" ? "left" : "right"} style={{ fontVariantNumeric: "tabular-nums" }}>{cell(r[c.key], c.kind)}</Table.Td>
                          ))}
                        </Table.Tr>
                      ))}
                      {report.data.rows.length === 0 && (
                        <Table.Tr><Table.Td colSpan={report.data.columns.length}><Text size="sm" c="dimmed" ta="center" py="md">Nothing in this period.</Text></Table.Td></Table.Tr>
                      )}
                    </Table.Tbody>
                  </Table>
                </Table.ScrollContainer>
                {report.data.notes.length > 0 && (
                  <Stack gap={2} p="md" pt="xs">{report.data.notes.map((n) => <Text key={n} size="xs" c="dimmed">{n}</Text>)}</Stack>
                )}
              </>
            )}
          </Card>
        </Stack>
      </SimpleGrid>
    </>
  );
}
