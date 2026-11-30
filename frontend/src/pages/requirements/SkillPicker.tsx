import {
  ActionIcon, Alert, Badge, Button, Group, Modal, NumberInput, SegmentedControl, Select, Stack, Table, TagsInput, Text,
  TextInput,
} from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import { IconAlertCircle, IconPlus, IconTrash } from "@tabler/icons-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { api } from "../../api/client";
import { type Skill, useSkillSearch } from "../../api/queries";
import { errorMessage } from "../../components/ErrorState";
import { options, SKILL_CATEGORY } from "../../lib/labels";

export type SkillRow = {
  skill_id: string;
  name: string;
  category: string;
  importance: "mandatory" | "preferred";
  min_years: number | null;
};

function NewSkillModal({ initialName, onClose, onCreated }: {
  initialName: string; onClose: () => void; onCreated: (s: Skill) => void;
}) {
  const qc = useQueryClient();
  const [name, setName] = useState(initialName);
  const [category, setCategory] = useState<string | null>("tool");
  const [vendor, setVendor] = useState("");
  const [aliases, setAliases] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const create = useMutation({
    mutationFn: () => api<Skill>("POST", "/taxonomy/skills", { name, category, vendor: vendor || null, aliases }),
    onSuccess: async (s) => {
      await qc.invalidateQueries({ queryKey: ["taxonomy", "skills"] });
      onCreated(s);
      onClose();
    },
    onError: (err) => setError(errorMessage(err)),
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    e.stopPropagation(); // this form sits inside the requirement form
    setError(null);
    create.mutate();
  }

  return (
    <Modal opened onClose={onClose} title="Add a skill to the shared list" centered>
      <form onSubmit={submit}>
        <Stack>
          <Text size="sm" c="dimmed">Check the spelling: everyone will pick from this list, and it is used for matching.</Text>
          {error && <Alert color="red" icon={<IconAlertCircle size={18} />} role="alert">{error}</Alert>}
          <TextInput label="Name" value={name} onChange={(e) => setName(e.currentTarget.value)} required data-autofocus />
          <Select label="Type" data={options(SKILL_CATEGORY)} value={category} onChange={setCategory} allowDeselect={false} />
          <TextInput label="Vendor (tools only)" placeholder="e.g. Synopsys" value={vendor}
            onChange={(e) => setVendor(e.currentTarget.value)} />
          <TagsInput label="Other names" description="Abbreviations or spellings people use. Press Enter after each."
            value={aliases} onChange={setAliases} />
          <Group justify="flex-end">
            <Button variant="default" onClick={onClose}>Cancel</Button>
            <Button type="submit" loading={create.isPending} disabled={!name.trim() || !category}>Add skill</Button>
          </Group>
        </Stack>
      </form>
    </Modal>
  );
}

type Props = { value: SkillRow[]; onChange: (rows: SkillRow[]) => void; canAddSkills: boolean };

export function SkillPicker({ value, onChange, canAddSkills }: Props) {
  const [search, setSearch] = useState("");
  const [debounced] = useDebouncedValue(search.trim(), 200);
  const results = useSkillSearch(debounced);
  const [creating, setCreating] = useState<string | null>(null);
  const chosen = new Set(value.map((r) => r.skill_id));

  const data = (results.data ?? [])
    .filter((s) => !chosen.has(s.id))
    .map((s) => ({ value: s.id, label: s.vendor ? `${s.name} (${s.vendor})` : s.name }));

  function add(skill: Skill | undefined) {
    if (!skill || chosen.has(skill.id)) return;
    onChange([...value, { skill_id: skill.id, name: skill.name, category: skill.category, importance: "mandatory",
      min_years: null }]);
    setSearch("");
  }

  const patch = (id: string, change: Partial<SkillRow>) =>
    onChange(value.map((r) => (r.skill_id === id ? { ...r, ...change } : r)));

  return (
    <Stack gap="xs">
      <Group align="flex-end" gap="xs">
        <Select
          label="Add skills, tools and protocols"
          placeholder="Type to search, e.g. PrimeTime, UVM, PCIe"
          searchable
          data={data}
          value={null}
          searchValue={search}
          onSearchChange={setSearch}
          onChange={(id) => add(results.data?.find((s) => s.id === id))}
          nothingFoundMessage={debounced ? "Not in the list yet" : "Type to search"}
          filter={({ options: opts }) => opts} // the server already filtered, including aliases
          style={{ flex: 1 }}
        />
        {canAddSkills && (
          <Button variant="default" leftSection={<IconPlus size={16} />} onClick={() => setCreating(search.trim())}>
            New skill
          </Button>
        )}
      </Group>
      {value.length > 0 && (
        <Table verticalSpacing={6}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Skill</Table.Th>
              <Table.Th>Importance</Table.Th>
              <Table.Th w={140}>Min. years</Table.Th>
              <Table.Th w={40} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {value.map((r) => (
              <Table.Tr key={r.skill_id}>
                <Table.Td>
                  <Text size="sm" fw={500}>{r.name}</Text>
                  <Badge size="xs" variant="light" color="gray">{SKILL_CATEGORY[r.category] ?? r.category}</Badge>
                </Table.Td>
                <Table.Td>
                  <SegmentedControl size="xs" value={r.importance}
                    onChange={(v) => patch(r.skill_id, { importance: v as SkillRow["importance"] })}
                    data={[{ value: "mandatory", label: "Mandatory" }, { value: "preferred", label: "Preferred" }]} />
                </Table.Td>
                <Table.Td>
                  <NumberInput size="xs" min={0} max={40} decimalScale={1} placeholder="Any"
                    value={r.min_years ?? ""} aria-label={`Minimum years of ${r.name}`}
                    onChange={(v) => patch(r.skill_id, { min_years: v === "" ? null : Number(v) })} />
                </Table.Td>
                <Table.Td>
                  <ActionIcon variant="subtle" color="gray" aria-label={`Remove ${r.name}`}
                    onClick={() => onChange(value.filter((x) => x.skill_id !== r.skill_id))}>
                    <IconTrash size={16} />
                  </ActionIcon>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
      {creating !== null && (
        <NewSkillModal initialName={creating} onClose={() => setCreating(null)} onCreated={(s) => add(s)} />
      )}
    </Stack>
  );
}
