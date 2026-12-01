import { ActionIcon, Badge, Button, Group, NumberInput, Select, Stack, Table, Text, TextInput } from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import { IconPlus, IconTrash } from "@tabler/icons-react";
import { useState } from "react";
import { useSkillSearch } from "../../api/queries";
import { SKILL_CATEGORY } from "../../lib/labels";

export type SkillYears = { skill_id: string; name: string; category: string; years: number | null };
export type Employment = { employer: string; title: string; start_date: string; end_date: string; summary: string };
export type Education = { degree: string; specialisation: string; institute: string; grad_year: number | null };

export function CandidateSkillsEditor({ value, onChange }: { value: SkillYears[]; onChange: (v: SkillYears[]) => void }) {
  const [search, setSearch] = useState("");
  const [debounced] = useDebouncedValue(search.trim(), 200);
  const results = useSkillSearch(debounced);
  const chosen = new Set(value.map((s) => s.skill_id));
  return (
    <Stack gap="xs">
      <Select label="Skills, tools and protocols" placeholder="Type to search, e.g. UVM, Innovus, PCIe" searchable value={null}
        searchValue={search} onSearchChange={setSearch} filter={({ options: o }) => o}
        nothingFoundMessage={debounced ? "Not in the list (a manager can add it)" : "Type to search"}
        data={(results.data ?? []).filter((s) => !chosen.has(s.id)).map((s) => ({ value: s.id, label: s.name }))}
        onChange={(id) => {
          const s = results.data?.find((x) => x.id === id);
          if (s) onChange([...value, { skill_id: s.id, name: s.name, category: s.category, years: null }]);
          setSearch("");
        }} />
      {value.length > 0 && (
        <Group gap="xs">
          {value.map((s) => (
            <Group key={s.skill_id} gap={4} wrap="nowrap" px={8} py={4}
              style={{ border: "1px solid var(--mantine-color-gray-3)", borderRadius: "var(--mantine-radius-md)" }}>
              <Text size="sm">{s.name}</Text>
              <Badge size="xs" variant="light" color="gray">{SKILL_CATEGORY[s.category] ?? s.category}</Badge>
              <NumberInput size="xs" w={70} min={0} max={50} decimalScale={1} placeholder="yrs" value={s.years ?? ""}
                aria-label={`Years of ${s.name}`}
                onChange={(v) => onChange(value.map((x) => x.skill_id === s.skill_id ? { ...x, years: v === "" ? null : Number(v) } : x))} />
              <ActionIcon size="sm" variant="subtle" color="gray" aria-label={`Remove ${s.name}`}
                onClick={() => onChange(value.filter((x) => x.skill_id !== s.skill_id))}>
                <IconTrash size={14} />
              </ActionIcon>
            </Group>
          ))}
        </Group>
      )}
    </Stack>
  );
}

export function EmploymentEditor({ value, onChange }: { value: Employment[]; onChange: (v: Employment[]) => void }) {
  const set = (i: number, patch: Partial<Employment>) => onChange(value.map((e, j) => (j === i ? { ...e, ...patch } : e)));
  return (
    <Stack gap="xs">
      {value.length > 0 && (
        <Table verticalSpacing={4}>
          <Table.Thead>
            <Table.Tr><Table.Th>Employer</Table.Th><Table.Th>Title</Table.Th><Table.Th w={150}>From</Table.Th>
              <Table.Th w={150}>To (empty = current)</Table.Th><Table.Th w={40} /></Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {value.map((e, i) => (
              <Table.Tr key={i}>
                <Table.Td><TextInput size="xs" value={e.employer} aria-label="Employer" required
                  onChange={(x) => set(i, { employer: x.currentTarget.value })} /></Table.Td>
                <Table.Td><TextInput size="xs" value={e.title} aria-label="Title"
                  onChange={(x) => set(i, { title: x.currentTarget.value })} /></Table.Td>
                <Table.Td><TextInput size="xs" type="month" value={e.start_date.slice(0, 7)} aria-label="Start month"
                  onChange={(x) => set(i, { start_date: x.currentTarget.value ? `${x.currentTarget.value}-01` : "" })} /></Table.Td>
                <Table.Td><TextInput size="xs" type="month" value={e.end_date.slice(0, 7)} aria-label="End month"
                  onChange={(x) => set(i, { end_date: x.currentTarget.value ? `${x.currentTarget.value}-01` : "" })} /></Table.Td>
                <Table.Td><ActionIcon variant="subtle" color="gray" aria-label="Remove employment"
                  onClick={() => onChange(value.filter((_, j) => j !== i))}><IconTrash size={14} /></ActionIcon></Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
      <Group>
        <Button size="compact-sm" variant="light" leftSection={<IconPlus size={14} />}
          onClick={() => onChange([...value, { employer: "", title: "", start_date: "", end_date: "", summary: "" }])}>
          Add employer
        </Button>
      </Group>
    </Stack>
  );
}

export function EducationEditor({ value, onChange }: { value: Education[]; onChange: (v: Education[]) => void }) {
  const set = (i: number, patch: Partial<Education>) => onChange(value.map((e, j) => (j === i ? { ...e, ...patch } : e)));
  return (
    <Stack gap="xs">
      {value.map((e, i) => (
        <Group key={i} gap="xs" wrap="nowrap" align="flex-end">
          <TextInput size="xs" label={i === 0 ? "Degree" : undefined} placeholder="B.E. / M.Tech" value={e.degree} w={140}
            onChange={(x) => set(i, { degree: x.currentTarget.value })} aria-label="Degree" />
          <TextInput size="xs" label={i === 0 ? "Specialisation" : undefined} placeholder="VLSI / ECE" value={e.specialisation}
            w={160} onChange={(x) => set(i, { specialisation: x.currentTarget.value })} aria-label="Specialisation" />
          <TextInput size="xs" label={i === 0 ? "Institute" : undefined} value={e.institute} style={{ flex: 1 }}
            onChange={(x) => set(i, { institute: x.currentTarget.value })} aria-label="Institute" />
          <NumberInput size="xs" label={i === 0 ? "Year" : undefined} min={1960} max={2100} w={90} value={e.grad_year ?? ""}
            onChange={(v) => set(i, { grad_year: v === "" ? null : Number(v) })} aria-label="Graduation year" />
          <ActionIcon variant="subtle" color="gray" aria-label="Remove education"
            onClick={() => onChange(value.filter((_, j) => j !== i))}><IconTrash size={14} /></ActionIcon>
        </Group>
      ))}
      <Group>
        <Button size="compact-sm" variant="light" leftSection={<IconPlus size={14} />}
          onClick={() => onChange([...value, { degree: "", specialisation: "", institute: "", grad_year: null }])}>
          Add qualification
        </Button>
      </Group>
    </Stack>
  );
}
