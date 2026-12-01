import { Alert, Anchor, Button, Card, FileButton, Group, List, SegmentedControl, Select, Stack, Text, Title } from "@mantine/core";
import { IconAlertCircle, IconFileSpreadsheet, IconFileZip } from "@tabler/icons-react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { api, apiForm, type Schemas } from "../../api/client";
import type { Requirement } from "../../api/queries";
import { errorMessage } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";
import { options, SOURCE } from "../../lib/labels";

const IMPORT_SOURCES = ["naukri", "linkedin", "weekday", "referral", "direct", "other"];

export function ImportNewPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const requirementId = params.get("requirement");
  const [source, setSource] = useState(params.get("source") ?? "naukri");
  const [kind, setKind] = useState<"spreadsheet" | "resumes">("spreadsheet");
  const requirement = useQuery({
    queryKey: ["requirements", "detail", requirementId],
    queryFn: () => api<Requirement>("GET", `/requirements/${requirementId}`),
    enabled: !!requirementId,
  });

  const upload = useMutation({
    mutationFn: (files: File[]) => {
      const form = new FormData();
      form.append("source", source);
      if (requirementId) form.append("requirement_id", requirementId);
      if (kind === "spreadsheet") {
        form.append("file", files[0]!);
        return apiForm<Schemas["BatchOut"]>("/imports/spreadsheet", form);
      }
      files.forEach((f) => form.append("files", f));
      return apiForm<Schemas["BatchOut"]>("/imports/resumes", form);
    },
    onSuccess: (batch) => navigate(`/imports/${batch.id}`),
  });

  return (
    <>
      <PageHeader title="New import" description="Nothing is saved to the talent database until you review the file and start the import." />
      <Card withBorder padding="lg" maw={760}>
        <Stack>
          {requirementId && (
            <Text size="sm">
              For requirement{" "}
              <Anchor component={Link} to={`/requirements/${requirementId}`}>{requirement.data?.title ?? "…"}</Anchor>
              {requirement.data?.client_name ? ` (${requirement.data.client_name})` : ""}
            </Text>
          )}
          <Select label="Where the candidates came from" data={options(Object.fromEntries(IMPORT_SOURCES.map((s) => [s, SOURCE[s]!])))}
            value={source} onChange={(v) => v && setSource(v)} allowDeselect={false} w={320} />
          <div>
            <Text size="sm" fw={500} mb={4}>What are you importing?</Text>
            <SegmentedControl value={kind} onChange={(v) => setKind(v as typeof kind)} data={[
              { value: "spreadsheet", label: "Spreadsheet (Excel or CSV)" }, { value: "resumes", label: "Resumes" }]} />
          </div>
          {kind === "spreadsheet" ? (
            <List size="sm" c="dimmed">
              <List.Item>An export from the platform, or your own tracker: one row per candidate, column names in the first row.</List.Item>
              <List.Item>Excel .xlsx or CSV, up to 2,000 rows. You will match the columns to LeadIC fields next.</List.Item>
            </List>
          ) : (
            <List size="sm" c="dimmed">
              <List.Item>PDF, Word (.docx) or text resumes, or one ZIP file of them (up to 100 resumes).</List.Item>
              <List.Item>Each file is virus-checked. Names are read from the resume; you can correct them before importing.</List.Item>
            </List>
          )}
          {upload.error && (
            <Alert color="red" icon={<IconAlertCircle size={18} />} role="alert">{errorMessage(upload.error)}</Alert>
          )}
          <Group>
            {kind === "spreadsheet" ? (
              <FileButton accept=".xlsx,.csv" onChange={(f) => f && upload.mutate([f])}>
                {(props) => <Button {...props} loading={upload.isPending} leftSection={<IconFileSpreadsheet size={16} />}>Choose spreadsheet</Button>}
              </FileButton>
            ) : (
              <FileButton multiple accept=".pdf,.docx,.txt,.zip" onChange={(f) => f.length && upload.mutate(f)}>
                {(props) => <Button {...props} loading={upload.isPending} leftSection={<IconFileZip size={16} />}>Choose resumes or a ZIP</Button>}
              </FileButton>
            )}
          </Group>
          <Title order={3} size="h6" mt="sm">Before you import</Title>
          <Text size="sm" c="dimmed">
            Import only data LeadIC may use under the platform's terms (for example, CVs downloaded within LeadIC's Naukri
            subscription). Do not copy data from LinkedIn pages or other sites by hand or with tools.
          </Text>
        </Stack>
      </Card>
    </>
  );
}
