import { Anchor, Badge, Button, Card, FileButton, Group, Stack, Text, Title, Tooltip } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconFileText, IconUpload } from "@tabler/icons-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { apiUpload, downloadUrl, type Schemas } from "../../api/client";
import type { Requirement } from "../../api/queries";
import { errorMessage } from "../../components/ErrorState";
import { formatDateTime } from "../../lib/format";
import { fileSize } from "../../lib/labels";

const SCAN: Record<string, { label: string; color: string; hint: string }> = {
  clean: { label: "Scanned", color: "teal", hint: "Checked by the virus scanner" },
  not_scanned: { label: "Not scanned", color: "yellow", hint: "No virus scanner is configured on this server (development)" },
};

export function DocumentsCard({ requirement, canUpload }: { requirement: Requirement; canUpload: boolean }) {
  const qc = useQueryClient();
  const editable = ["draft", "active", "on_hold"].includes(requirement.status);

  const upload = useMutation({
    mutationFn: (file: File) => apiUpload<Schemas["UploadOut"]>(`/requirements/${requirement.id}/documents`, file),
    onSuccess: async (res) => {
      await qc.invalidateQueries({ queryKey: ["requirements"] });
      notifications.show({
        color: "teal",
        title: "JD uploaded",
        message: res.applied_to_requirement
          ? "Its text was copied into the job description. Review it on the edit page."
          : res.extracted_text
            ? "The job description already has text, so it was not replaced."
            : "No text could be read from this file. Type or paste the description instead.",
      });
    },
    onError: (err) => notifications.show({ color: "red", title: "Upload failed", message: errorMessage(err) }),
  });

  return (
    <Card withBorder padding="lg">
      <Group justify="space-between" mb="sm">
        <Title order={2} size="h5">JD documents</Title>
        {canUpload && editable && (
          <FileButton onChange={(f) => f && upload.mutate(f)} accept=".pdf,.docx,.txt,application/pdf,text/plain">
            {(props) => (
              <Button {...props} size="compact-sm" variant="light" leftSection={<IconUpload size={14} />}
                loading={upload.isPending}>
                Upload
              </Button>
            )}
          </FileButton>
        )}
      </Group>
      <Stack gap="sm">
        {requirement.documents.length === 0 && (
          <Text size="sm" c="dimmed">No files. PDF, Word (.docx) or text, up to 10 MB.</Text>
        )}
        {requirement.documents.map((d) => {
          const scan = SCAN[d.scan_status] ?? { label: d.scan_status, color: "gray", hint: "" };
          return (
            <Group key={d.id} gap="sm" wrap="nowrap" align="flex-start">
              <IconFileText size={20} style={{ flexShrink: 0, marginTop: 2 }} />
              <div style={{ minWidth: 0 }}>
                <Anchor href={downloadUrl(`/requirements/${requirement.id}/documents/${d.id}/download`)} size="sm"
                  style={{ wordBreak: "break-all" }}>
                  {d.file_name}
                </Anchor>
                <Group gap={6}>
                  <Text size="xs" c="dimmed">
                    {fileSize(d.size_bytes)} · {d.uploaded_by_name ?? "Unknown"} · {formatDateTime(d.created_at)}
                  </Text>
                  <Tooltip label={scan.hint} disabled={!scan.hint}>
                    <Badge size="xs" variant="light" color={scan.color}>{scan.label}</Badge>
                  </Tooltip>
                </Group>
              </div>
            </Group>
          );
        })}
      </Stack>
    </Card>
  );
}
