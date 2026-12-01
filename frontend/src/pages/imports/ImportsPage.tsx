import { Anchor, Badge, Button, Card, Skeleton, Stack, Table, Text } from "@mantine/core";
import { IconFileImport } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { api, type Schemas } from "../../api/client";
import { ErrorState } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";
import { formatDateTime } from "../../lib/format";
import { SOURCE } from "../../lib/labels";
import { OutcomeCounts } from "../requirements/SourcingCard";

export const BATCH_STATUS: Record<string, { label: string; color: string }> = {
  pending: { label: "Waiting for review", color: "yellow" },
  processing: { label: "Importing", color: "blue" },
  done: { label: "Finished", color: "teal" },
  cancelled: { label: "Cancelled", color: "gray" },
};
export const KIND: Record<string, string> = { spreadsheet: "Spreadsheet", resumes: "Resumes", connector: "Platform results" };

export function ImportsPage() {
  const list = useQuery({ queryKey: ["imports"], queryFn: () => api<Schemas["BatchOut"][]>("GET", "/imports") });
  return (
    <>
      <PageHeader title="Imports" description="Spreadsheets and resumes brought in from Naukri, LinkedIn, Weekday and other sources."
        actions={<Button component={Link} to="/imports/new" leftSection={<IconFileImport size={16} />}>New import</Button>} />
      <Card withBorder padding={0}>
        {list.isPending ? <Stack p="md"><Skeleton h={28} /><Skeleton h={28} /></Stack>
          : list.error ? <ErrorState error={list.error} onRetry={() => void list.refetch()} /> : (
          <Table.ScrollContainer minWidth={820}>
            <Table verticalSpacing="sm" highlightOnHover>
              <Table.Thead>
                <Table.Tr><Table.Th>Import</Table.Th><Table.Th>Source</Table.Th><Table.Th>For</Table.Th>
                  <Table.Th>Status</Table.Th><Table.Th>Results</Table.Th><Table.Th>By</Table.Th></Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {list.data.map((b) => (
                  <Table.Tr key={b.id}>
                    <Table.Td>
                      <Anchor component={Link} to={`/imports/${b.id}`} size="sm" fw={500}>{b.file_name ?? KIND[b.kind]}</Anchor>
                      <Text size="xs" c="dimmed">{KIND[b.kind]} · {b.rows_total} · {formatDateTime(b.created_at)}</Text>
                    </Table.Td>
                    <Table.Td><Text size="sm">{SOURCE[b.source] ?? b.source}</Text></Table.Td>
                    <Table.Td>
                      {b.requirement_id
                        ? <Anchor component={Link} to={`/requirements/${b.requirement_id}`} size="sm">{b.requirement_title}</Anchor>
                        : <Text size="sm" c="dimmed">Talent database</Text>}
                    </Table.Td>
                    <Table.Td><Badge variant="light" color={BATCH_STATUS[b.status]?.color}>{BATCH_STATUS[b.status]?.label}</Badge></Table.Td>
                    <Table.Td><OutcomeCounts counts={b.counts} /></Table.Td>
                    <Table.Td><Text size="sm">{b.created_by_name ?? "—"}</Text></Table.Td>
                  </Table.Tr>
                ))}
                {list.data.length === 0 && (
                  <Table.Tr><Table.Td colSpan={6}><Text size="sm" c="dimmed" ta="center" py="md">No imports yet.</Text></Table.Td></Table.Tr>
                )}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        )}
      </Card>
    </>
  );
}
