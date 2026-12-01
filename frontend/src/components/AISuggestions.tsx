import { Alert, Badge, Button, Checkbox, Group, Loader, Modal, Stack, Table, Text } from "@mantine/core";
import { IconSparkles } from "@tabler/icons-react";
import { useMutation } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { api } from "../api/client";
import { errorMessage } from "./ErrorState";

export type SuggestionRow = { key: string; label: string; value: ReactNode; current?: ReactNode };

type Props<T> = {
  label: string;
  path: string;
  /** Turns the API response into reviewable rows. */
  rows: (data: T) => SuggestionRow[];
  /** Applies the rows the user kept. */
  onApply: (data: T, keys: Set<string>) => void;
  disabledReason?: string;
};

/** "Suggest with AI" button + review dialog. Nothing is applied until the user chooses what to keep. */
export function AISuggestButton<T extends { ai: { live: boolean } }>({ label, path, rows, onApply, disabledReason }: Props<T>) {
  const [open, setOpen] = useState(false);
  const [keep, setKeep] = useState<Set<string>>(new Set());
  const run = useMutation({
    mutationFn: () => api<T>("POST", path),
    onSuccess: (data) => { setKeep(new Set(rows(data).map((r) => r.key))); },
  });
  const data = run.data;
  return (
    <>
      <Button variant="light" leftSection={<IconSparkles size={16} />} disabled={!!disabledReason} title={disabledReason}
        onClick={() => { setOpen(true); run.mutate(); }}>
        {label}
      </Button>
      <Modal opened={open} onClose={() => setOpen(false)} title={label} size="xl" centered>
        {run.isPending ? <Group gap="xs"><Loader size="sm" /><Text size="sm">Reading the document…</Text></Group>
          : run.error ? <Alert color="red">{errorMessage(run.error)}</Alert> : data ? (
          <Stack>
            {!data.ai.live && (
              <Alert color="gray" py={6}>
                Built-in rules were used because no AI service is configured: they find known skill names and ranges only.
              </Alert>
            )}
            <Text size="sm" c="dimmed">Untick anything you do not want. Your changes are saved only when you save the form.</Text>
            <Table verticalSpacing={6}>
              <Table.Thead><Table.Tr><Table.Th w={36} /><Table.Th>Field</Table.Th><Table.Th>Suggestion</Table.Th>
                <Table.Th>Now</Table.Th></Table.Tr></Table.Thead>
              <Table.Tbody>
                {rows(data).map((r) => (
                  <Table.Tr key={r.key}>
                    <Table.Td><Checkbox aria-label={`Use ${r.label}`} checked={keep.has(r.key)}
                      onChange={(e) => {
                        const next = new Set(keep);
                        if (e.currentTarget.checked) next.add(r.key); else next.delete(r.key);
                        setKeep(next);
                      }} /></Table.Td>
                    <Table.Td><Text size="sm" fw={500}>{r.label}</Text></Table.Td>
                    <Table.Td><Text size="sm" component="div">{r.value}</Text></Table.Td>
                    <Table.Td><Text size="sm" c="dimmed" component="div">{r.current ?? "—"}</Text></Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
            <Group justify="flex-end">
              <Button variant="default" onClick={() => setOpen(false)}>Cancel</Button>
              <Button disabled={keep.size === 0} onClick={() => { onApply(data, keep); setOpen(false); }}>
                Apply {keep.size} to the form
              </Button>
            </Group>
          </Stack>
        ) : null}
      </Modal>
    </>
  );
}

export function SkillChips({ items }: { items: { name: string; importance?: string | null; years?: number | null }[] }) {
  return (
    <Group gap={4}>
      {items.map((s) => (
        <Badge key={s.name} size="sm" variant={s.importance === "preferred" ? "outline" : "light"} tt="none">
          {s.name}{s.years ? ` · ${s.years}y` : ""}
        </Badge>
      ))}
    </Group>
  );
}
