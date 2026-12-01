import { Alert, Badge, Card, Select, Skeleton, Stack, Table, Text } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Schemas } from "../../api/client";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";

type Integration = Schemas["IntegrationOut"];

const MODE_HELP: Record<string, string> = {
  disabled: "Hidden from recruiters.",
  assisted: "LeadIC writes the search; recruiters run it on the platform and import the results.",
  mock: "Test only: a sample search creates made-up profiles.",
  live: "Direct connection through the platform's API.",
};

export function IntegrationsPage() {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["admin", "integrations"], queryFn: () => api<Integration[]>("GET", "/admin/integrations") });
  const save = useMutation({
    mutationFn: ({ key, mode }: { key: string; mode: string }) => api<Integration[]>("PUT", `/admin/integrations/${key}`, { mode }),
    onSuccess: (data) => {
      qc.setQueryData(["admin", "integrations"], data);
      notifications.show({ color: "teal", message: "Saved." });
    },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });

  return (
    <>
      <PageHeader title="Sourcing platforms"
        description="How Naukri, LinkedIn and Weekday are used. LeadIC never scrapes these sites or guesses their APIs." />
      {list.isPending ? <Skeleton h={200} />
        : list.error ? <ErrorState error={list.error} onRetry={() => void list.refetch()} /> : (
        <Stack>
          <Card withBorder padding={0}>
            <Table verticalSpacing="md">
              <Table.Thead><Table.Tr><Table.Th>Platform</Table.Th><Table.Th w={220}>Mode</Table.Th>
                <Table.Th>Direct connection</Table.Th></Table.Tr></Table.Thead>
              <Table.Tbody>
                {list.data.map((i) => (
                  <Table.Tr key={i.key}>
                    <Table.Td>
                      <Text size="sm" fw={500}>{i.label}</Text>
                      <Text size="xs" c="dimmed">Import: {i.file_hint}</Text>
                    </Table.Td>
                    <Table.Td>
                      <Select size="sm" allowDeselect={false} value={i.mode} aria-label={`Mode for ${i.label}`}
                        data={[
                          { value: "assisted", label: "Assisted" }, { value: "disabled", label: "Off" },
                          { value: "mock", label: "Test (sample data)", disabled: !i.mock_allowed },
                          { value: "live", label: "Live API", disabled: !i.live_available },
                        ]}
                        onChange={(mode) => mode && mode !== i.mode && save.mutate({ key: i.key, mode })} />
                      <Text size="xs" c="dimmed" mt={4}>{MODE_HELP[i.mode]}</Text>
                    </Table.Td>
                    <Table.Td>
                      {i.live_available ? <Badge color="teal" variant="light">Available</Badge>
                        : <><Badge color="gray" variant="light">Not available</Badge>
                          <Text size="xs" c="dimmed" mt={4} maw={420}>{i.live_status}</Text></>}
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Card>
          <Alert color="gray">
            A live connection is built only after the platform gives LeadIC written API access and documentation.
            Until then, assisted mode and imports work for every platform.
          </Alert>
        </Stack>
      )}
    </>
  );
}
