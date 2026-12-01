import { Anchor, Badge, Button, Card, Grid, Group, SimpleGrid, Skeleton, Stack, Text, Timeline, Title, Tooltip } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconArrowLeft, IconCircleCheck, IconPencil } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { Link, Navigate, useParams } from "react-router";
import { api } from "../../api/client";
import { type Candidate, candidateKeys } from "../../api/queries";
import { can, useMe } from "../../auth/session";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { formatDateTime } from "../../lib/format";
import { AVAILABILITY, formatDate, inr, noticeText, num, SKILL_CATEGORY } from "../../lib/labels";
import { ApplicationsPanel, ConsentAndSourcesPanel, ContactPanel, NotesPanel, ResumesPanel } from "./CandidatePanels";
import { MessagesPanel } from "../messages/MessagesPanel";
import { DuplicateBanner, MergeHistoryPanel } from "./DuplicateNotices";

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <Text size="xs" c="dimmed">{label}</Text>
      <Text size="sm" component="div">{children}</Text>
    </div>
  );
}

const STALE_DAYS = 180;

/** Expected increase over current CTC, in whole percent (null when either figure is missing). */
function hike(c: Candidate): number | null {
  const now = num(c.current_ctc);
  const want = num(c.expected_ctc);
  return now && want ? Math.round(((want - now) / now) * 100) : null;
}

export function CandidateDetailPage() {
  const { candidateId = "" } = useParams();
  const { data: me } = useMe();
  const qc = useQueryClient();
  const [openedAt] = useState(() => Date.now()); // fixed for this visit, so re-renders agree
  const query = useQuery({
    queryKey: candidateKeys.detail(candidateId),
    queryFn: () => api<Candidate>("GET", `/candidates/${candidateId}`),
  });
  const verify = useMutation({
    mutationFn: () => api<Candidate>("POST", `/candidates/${candidateId}/verify`),
    onSuccess: (c) => {
      qc.setQueryData(candidateKeys.detail(candidateId), c);
      notifications.show({ color: "teal", message: "Marked as verified today." });
    },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });

  if (query.isPending) return <Stack><Skeleton h={40} w={360} /><Skeleton h={300} /></Stack>;
  if (query.error) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;
  const c = query.data;
  if (c.status === "merged" && c.merged_into_id) return <Navigate to={`/candidates/${c.merged_into_id}`} replace />;

  const verifiedDaysAgo = c.last_verified_at ? (openedAt - new Date(c.last_verified_at).getTime()) / 86_400_000 : null;
  const stale = verifiedDaysAgo === null || verifiedDaysAgo > STALE_DAYS;
  const availability = AVAILABILITY[c.availability] ?? { label: c.availability, color: "gray" };

  return (
    <>
      <Anchor component={Link} to="/candidates" size="sm" c="dimmed">
        <Group gap={4}><IconArrowLeft size={14} /> Candidates</Group>
      </Anchor>
      <Group justify="space-between" align="flex-start" my="md" wrap="wrap" gap="md">
        <div>
          <Group gap="sm">
            <Title order={1} size="h2">{c.full_name}</Title>
            <Badge color={availability.color} variant="light">{availability.label}</Badge>
            {c.do_not_contact && <Badge color="red">Do not contact</Badge>}
          </Group>
          <Text c="dimmed" size="sm">
            {[c.current_title, c.current_employer].filter(Boolean).join(" at ") || "—"} · {c.code}
          </Text>
        </div>
        <Group gap="sm">
          {can(me, "candidate.edit") && (
            <>
              <Tooltip label={stale ? "Details not confirmed with the candidate in the last 6 months" : `Verified ${formatDateTime(c.last_verified_at)}`}>
                <Button variant={stale ? "light" : "subtle"} color={stale ? "orange" : "teal"} leftSection={<IconCircleCheck size={16} />}
                  loading={verify.isPending} onClick={() => verify.mutate()}>
                  {stale ? "Mark details verified" : "Verified"}
                </Button>
              </Tooltip>
              <Button variant="default" leftSection={<IconPencil size={16} />} component={Link} to={`/candidates/${c.id}/edit`}>
                Edit
              </Button>
            </>
          )}
        </Group>
      </Group>

      <DuplicateBanner candidate={c} />
      <Grid gap="lg">
        <Grid.Col span={{ base: 12, lg: 8 }}>
          <Stack gap="lg">
            <Card withBorder padding="lg">
              <SimpleGrid cols={{ base: 2, sm: 3, md: 4 }} spacing="md">
                <Fact label="Experience">
                  {num(c.total_exp_years) !== null ? `${num(c.total_exp_years)} yrs` : "—"}
                  {num(c.relevant_exp_years) !== null && <Text span size="xs" c="dimmed"> ({num(c.relevant_exp_years)} relevant)</Text>}
                </Fact>
                <Fact label="Domain">{c.domain_name ?? "—"}{c.subdomain_name ? ` · ${c.subdomain_name}` : ""}</Fact>
                <Fact label="Location">{c.current_location ?? "—"}</Fact>
                <Fact label="Prefers">{c.preferred_locations.length ? c.preferred_locations.join(", ") : "—"}</Fact>
                <Fact label="Notice period">{noticeText(c.notice_days)}</Fact>
                <Fact label="Current CTC">{c.access.compensation ? inr(c.current_ctc) : <Text span size="sm" c="dimmed">Hidden</Text>}</Fact>
                <Fact label="Expected CTC">
                  {c.access.compensation ? <>{inr(c.expected_ctc)}{hike(c) !== null && <Text span size="xs" c="dimmed"> (+{hike(c)}%)</Text>}</>
                    : <Text span size="sm" c="dimmed">Hidden</Text>}
                </Fact>
                <Fact label="Owner">{c.owner_name ?? "—"}</Fact>
              </SimpleGrid>
              {c.summary && <Text size="sm" mt="md" style={{ whiteSpace: "pre-wrap" }}>{c.summary}</Text>}
            </Card>

            <Card withBorder padding="lg">
              <Title order={2} size="h5" mb="sm">Skills</Title>
              {c.skills.length === 0 ? <Text size="sm" c="dimmed">No skills recorded.</Text> : (
                <Group gap={6}>
                  {c.skills.map((s) => (
                    <Badge key={s.skill_id} size="lg" variant="light" tt="none" title={SKILL_CATEGORY[s.category]}>
                      {s.name}{num(s.years) ? ` · ${num(s.years)} yrs` : ""}
                    </Badge>
                  ))}
                </Group>
              )}
            </Card>

            <ApplicationsPanel candidate={c} />

            <MessagesPanel candidate={c} />

            <Card withBorder padding="lg">
              <SimpleGrid cols={{ base: 1, md: 2 }} spacing="lg">
                <div>
                  <Title order={2} size="h5" mb="sm">Experience</Title>
                  {c.employments.length === 0 ? <Text size="sm" c="dimmed">Not recorded.</Text> : (
                    <Timeline bulletSize={10} lineWidth={2} active={c.employments.length}>
                      {c.employments.map((e, i) => (
                        <Timeline.Item key={i} title={<Text size="sm" fw={500}>{e.employer}</Text>}>
                          {e.title && <Text size="sm">{e.title}</Text>}
                          <Text size="xs" c="dimmed">{formatDate(e.start_date)} – {e.end_date ? formatDate(e.end_date) : "present"}</Text>
                        </Timeline.Item>
                      ))}
                    </Timeline>
                  )}
                </div>
                <div>
                  <Title order={2} size="h5" mb="sm">Education</Title>
                  {c.educations.length === 0 ? <Text size="sm" c="dimmed">Not recorded.</Text> : (
                    <Stack gap="xs">
                      {c.educations.map((e, i) => (
                        <div key={i}>
                          <Text size="sm" fw={500}>{e.degree}{e.specialisation ? `, ${e.specialisation}` : ""}</Text>
                          <Text size="xs" c="dimmed">{[e.institute, e.grad_year].filter(Boolean).join(" · ")}</Text>
                        </div>
                      ))}
                    </Stack>
                  )}
                </div>
              </SimpleGrid>
            </Card>

            <NotesPanel candidate={c} />
          </Stack>
        </Grid.Col>
        <Grid.Col span={{ base: 12, lg: 4 }}>
          <Stack gap="lg">
            <ContactPanel candidate={c} />
            <ResumesPanel candidate={c} />
            <ConsentAndSourcesPanel candidate={c} />
            <MergeHistoryPanel candidate={c} />
            <Text size="xs" c="dimmed">
              Added {formatDateTime(c.created_at)} · Updated {formatDateTime(c.updated_at)}
            </Text>
          </Stack>
        </Grid.Col>
      </Grid>
    </>
  );
}
