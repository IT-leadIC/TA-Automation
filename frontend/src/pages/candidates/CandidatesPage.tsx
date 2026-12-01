import {
  Anchor, Badge, Button, Card, Group, MultiSelect, NumberInput, Pagination, Select, Skeleton, Stack, Switch, Table,
  Text, TextInput, Tooltip,
} from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import { IconFileCv, IconLock, IconPlus, IconSearch } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { api, type Schemas } from "../../api/client";
import { candidateKeys, useDomains, useSkillSearch } from "../../api/queries";
import { can, useMe } from "../../auth/session";
import { ErrorState } from "../../components/ErrorState";
import { PageHeader } from "../../components/PageHeader";
import { AVAILABILITY, experienceRange, noticeText, options, SOURCE } from "../../lib/labels";

const PAGE_SIZE = 25;

/** Skills filter: searches the shared skill list; selected skills are kept in the URL by id. */
function SkillFilter({ value, onChange }: { value: string[]; onChange: (ids: string[]) => void }) {
  const [search, setSearch] = useState("");
  const [debounced] = useDebouncedValue(search.trim(), 200);
  const results = useSkillSearch(debounced);
  const [known, setKnown] = useState<Record<string, string>>({});
  const data = [
    ...value.map((id) => ({ value: id, label: known[id] ?? "Selected skill" })),
    ...(results.data ?? []).filter((s) => !value.includes(s.id)).map((s) => ({ value: s.id, label: s.name })),
  ];
  return (
    <MultiSelect placeholder="Must have skills" searchable data={data} value={value} w={260} maxValues={10}
      searchValue={search} onSearchChange={setSearch} filter={({ options: o }) => o} aria-label="Skills"
      onChange={(ids) => {
        const names = Object.fromEntries((results.data ?? []).map((s) => [s.id, s.name]));
        setKnown((k) => ({ ...k, ...names }));
        onChange(ids);
      }} />
  );
}

export function CandidatesPage() {
  const { data: me } = useMe();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const domains = useDomains();

  const q = params.get("q") ?? "";
  const [debouncedQ] = useDebouncedValue(q.trim(), 300);
  const page = Math.max(1, Number(params.get("page") ?? 1));
  const skills = params.getAll("skill");
  const availability = params.getAll("availability");

  function update(changes: Record<string, string | string[] | null>) {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(changes)) {
      next.delete(key);
      if (Array.isArray(value)) value.forEach((v) => next.append(key, v));
      else if (value) next.set(key, value);
    }
    if (!("page" in changes)) next.delete("page");
    setParams(next, { replace: true });
  }

  const apiParams = useMemo(() => {
    const p = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String((page - 1) * PAGE_SIZE) });
    if (debouncedQ) p.set("q", debouncedQ);
    for (const key of ["domain_id", "exp_min", "exp_max", "location", "max_notice_days", "source"]) {
      const v = params.get(key);
      if (v) p.set(key, v);
    }
    skills.forEach((s) => p.append("skill", s));
    availability.forEach((a) => p.append("availability", a));
    if (params.get("mine") === "1") p.set("mine", "true");
    return p.toString();
  }, [params, debouncedQ, page, skills, availability]);

  const list = useQuery({
    queryKey: candidateKeys.list(apiParams),
    queryFn: () => api<Schemas["CandidatePageOut"]>("GET", `/candidates?${apiParams}`),
    placeholderData: (prev) => prev,
  });
  const pages = Math.max(1, Math.ceil((list.data?.total ?? 0) / PAGE_SIZE));
  const numParam = (key: string) => (params.get(key) ? Number(params.get(key)) : "");

  return (
    <>
      <PageHeader
        title="Candidates"
        description="LeadIC's talent database. Search it before sourcing externally."
        actions={can(me, "candidate.edit") && (
          <Button leftSection={<IconPlus size={16} />} component={Link} to="/candidates/new">Add candidate</Button>
        )}
      />
      <Card withBorder padding={0}>
        <Stack p="md" gap="sm">
          <TextInput size="md" leftSection={<IconSearch size={18} />} value={q}
            placeholder='Search name, skills, employer or resume text. Try: "physical design" primetime -fpga'
            onChange={(e) => update({ q: e.currentTarget.value })} aria-label="Search candidates" />
          <Group gap="sm" align="flex-end" wrap="wrap">
            <Select placeholder="Any domain" clearable w={200} value={params.get("domain_id")}
              data={(domains.data ?? []).map((d) => ({ value: d.id, label: d.name }))}
              onChange={(v) => update({ domain_id: v })} aria-label="Domain" />
            <SkillFilter value={skills} onChange={(ids) => update({ skill: ids })} />
            <NumberInput placeholder="Exp. from" w={100} min={0} max={50} value={numParam("exp_min")}
              onChange={(v) => update({ exp_min: v === "" ? null : String(v) })} aria-label="Minimum experience" />
            <NumberInput placeholder="to" w={80} min={0} max={50} value={numParam("exp_max")}
              onChange={(v) => update({ exp_max: v === "" ? null : String(v) })} aria-label="Maximum experience" />
            <TextInput placeholder="Location" w={140} value={params.get("location") ?? ""}
              onChange={(e) => update({ location: e.currentTarget.value })} aria-label="Location" />
            <NumberInput placeholder="Notice ≤ days" w={130} min={0} max={365} value={numParam("max_notice_days")}
              onChange={(v) => update({ max_notice_days: v === "" ? null : String(v) })} aria-label="Maximum notice" />
            <MultiSelect placeholder="Availability" w={200} data={options(AVAILABILITY)} value={availability}
              onChange={(v) => update({ availability: v })} clearable aria-label="Availability" />
            <Select placeholder="Any source" w={160} clearable data={options(SOURCE)} value={params.get("source")}
              onChange={(v) => update({ source: v })} aria-label="Source" />
            <Switch label="My candidates" checked={params.get("mine") === "1"} mb={6}
              onChange={(e) => update({ mine: e.currentTarget.checked ? "1" : null })} />
          </Group>
        </Stack>

        {list.isPending ? (
          <Stack p="md"><Skeleton h={32} /><Skeleton h={32} /><Skeleton h={32} /></Stack>
        ) : list.error ? (
          <ErrorState error={list.error} onRetry={() => void list.refetch()} />
        ) : (
          <>
            <Table.ScrollContainer minWidth={960}>
              <Table highlightOnHover verticalSpacing="sm">
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>Candidate</Table.Th>
                    <Table.Th>Experience</Table.Th>
                    <Table.Th>Skills</Table.Th>
                    <Table.Th>Location</Table.Th>
                    <Table.Th>Notice</Table.Th>
                    <Table.Th>Contact</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {list.data.items.map((c) => (
                    <Table.Tr key={c.id} style={{ cursor: "pointer" }} onClick={() => navigate(`/candidates/${c.id}`)}>
                      <Table.Td>
                        <Group gap={6} wrap="nowrap">
                          <Anchor component={Link} to={`/candidates/${c.id}`} size="sm" fw={500}
                            onClick={(e) => e.stopPropagation()}>{c.full_name}</Anchor>
                          {c.has_resume && <Tooltip label="Resume on file"><IconFileCv size={14} /></Tooltip>}
                          {c.do_not_contact && <Badge size="xs" color="red" variant="light">Do not contact</Badge>}
                        </Group>
                        <Text size="xs" c="dimmed" lineClamp={1}>
                          {[c.current_title, c.current_employer].filter(Boolean).join(" · ") || c.code}
                        </Text>
                      </Table.Td>
                      <Table.Td>
                        <Text size="sm">{experienceRange(c.total_exp_years, null).replace("+", "")}</Text>
                        <Text size="xs" c="dimmed">{c.domain_name ?? ""}</Text>
                      </Table.Td>
                      <Table.Td>
                        <Group gap={4}>
                          {c.skills.slice(0, 4).map((s) => <Badge key={s} size="sm" variant="light" tt="none">{s}</Badge>)}
                          {c.skills.length > 4 && <Text size="xs" c="dimmed">+{c.skills.length - 4}</Text>}
                        </Group>
                      </Table.Td>
                      <Table.Td><Text size="sm">{c.current_location ?? "—"}</Text></Table.Td>
                      <Table.Td>
                        <Text size="sm">{noticeText(c.notice_days)}</Text>
                        <Text size="xs" c="dimmed">{AVAILABILITY[c.availability]?.label}</Text>
                      </Table.Td>
                      <Table.Td>
                        <Group gap={4} wrap="nowrap">
                          {c.contact_masked && <Tooltip label="Hidden: open the profile to request access"><IconLock size={14} /></Tooltip>}
                          <div>
                            <Text size="xs">{c.primary_email ?? "—"}</Text>
                            <Text size="xs" c="dimmed">{c.primary_phone ?? ""}</Text>
                          </div>
                        </Group>
                      </Table.Td>
                    </Table.Tr>
                  ))}
                  {list.data.items.length === 0 && (
                    <Table.Tr><Table.Td colSpan={6}>
                      <Text c="dimmed" ta="center" py="lg">
                        No candidates match. Try fewer filters, or add the candidate if they are new.
                      </Text>
                    </Table.Td></Table.Tr>
                  )}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
            <Group justify="space-between" p="md">
              <Text size="sm" c="dimmed">{list.data.total.toLocaleString("en-IN")} candidate{list.data.total === 1 ? "" : "s"}</Text>
              {pages > 1 && <Pagination total={pages} value={page} onChange={(p) => update({ page: String(p) })} size="sm" />}
            </Group>
          </>
        )}
      </Card>
    </>
  );
}
