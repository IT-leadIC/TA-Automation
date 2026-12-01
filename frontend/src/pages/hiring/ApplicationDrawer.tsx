import {
  Alert, Anchor, Badge, Button, Card, Checkbox, Drawer, Group, List, Modal, NumberInput, Rating, SegmentedControl,
  Select, Skeleton, Stack, Tabs, Text, Textarea, TextInput, Timeline, Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconSparkles } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { Link } from "react-router";
import { api, type Schemas } from "../../api/client";
import { can, useMe } from "../../auth/session";
import { ErrorState, errorMessage } from "../../components/ErrorState";
import { formatDateTime } from "../../lib/format";
import { formatDate, inr } from "../../lib/labels";

type Overview = Schemas["OverviewOut"];
export const overviewKey = (id: string) => ["applications", id, "overview"] as const;

const ROUND: Record<string, string> = { technical: "Technical", managerial: "Managerial", hr: "HR", client: "Client" };
const MODE: Record<string, string> = { video: "Video call", in_person: "In person", phone: "Phone" };
const REC: Record<string, { label: string; color: string }> = {
  hire: { label: "Hire", color: "teal" }, no_hire: { label: "No hire", color: "red" }, hold: { label: "Hold", color: "yellow" },
};
const STATUS_COLOR: Record<string, string> = {
  pending: "yellow", pending_approval: "yellow", approved: "teal", rejected: "red", withdrawn: "gray", draft: "gray",
  submitted: "blue", shortlisted: "teal", on_hold: "orange", scheduled: "blue", completed: "teal", cancelled: "gray",
  no_show: "red", released: "blue", accepted: "teal", declined: "red", revoked: "red", awaiting: "yellow", joined: "teal",
  deferred: "orange", proceed: "teal", hold: "yellow", not_proceed: "red",
};
const label = (s: string) => s.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
const StatusBadge = ({ s }: { s: string }) => <Badge size="sm" variant="light" color={STATUS_COLOR[s] ?? "gray"}>{label(s)}</Badge>;
type Call = { method?: "POST" | "PATCH"; path: string; body?: unknown };

function useAct(appId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ method = "POST", path, body }: Call) => api<unknown>(method, path, body),
    onSuccess: async (res: unknown) => {
      await qc.invalidateQueries({ queryKey: overviewKey(appId) });
      await qc.invalidateQueries({ queryKey: ["requirements", "pipeline"] });
      await qc.invalidateQueries({ queryKey: ["approvals"] });
      const invite = (res as { invite?: { sent: boolean; message: string | null } | null } | undefined)?.invite;
      if (invite && !invite.sent) notifications.show({ color: "orange", title: "Invitation not sent", message: invite.message ?? "" });
      else notifications.show({ color: "teal", message: invite?.message ?? "Saved." });
    },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
}

function Section({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <Stack gap="xs">
      <Group justify="space-between"><Title order={3} size="h6">{title}</Title>{action}</Group>
      {children}
    </Stack>
  );
}

// --- screening -------------------------------------------------------------------------------
function ScreeningTab({ o }: { o: Overview }) {
  const { data: me } = useMe();
  const act = useAct(o.application_id);
  const [qa, setQa] = useState<{ question: string; answer: string }[]>([]);
  const [rating, setRating] = useState(3);
  const [outcome, setOutcome] = useState("proceed");
  const [notes, setNotes] = useState("");
  const suggest = useMutation({
    mutationFn: () => api<Schemas["QuestionsOut"]>("POST", `/applications/${o.application_id}/screening/questions`),
    onSuccess: (d) => setQa(d.questions.map((q) => ({ question: q, answer: "" }))),
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });
  return (
    <Stack>
      {o.screenings.map((s) => (
        <Card key={s.id} withBorder padding="sm">
          <Group justify="space-between">
            <Group gap="xs"><StatusBadge s={s.outcome} /><Rating value={s.rating} readOnly size="xs" /></Group>
            <Text size="xs" c="dimmed">{s.recruiter_name} · {formatDateTime(s.created_at)}</Text>
          </Group>
          {s.notes && <Text size="sm" mt={4}>{s.notes}</Text>}
          {s.questions.length > 0 && (
            <List size="xs" mt={4}>{s.questions.map((q, i) => <List.Item key={i}><b>{q.question}</b> {q.answer}</List.Item>)}</List>
          )}
        </Card>
      ))}
      {can(me, "application.manage") && (
        <Section title="Record a screening call" action={
          <Button size="compact-xs" variant="light" leftSection={<IconSparkles size={12} />} loading={suggest.isPending}
            onClick={() => suggest.mutate()}>Suggest questions</Button>}>
          {qa.map((q, i) => (
            <TextInput key={i} label={q.question} size="xs" value={q.answer}
              onChange={(e) => { const v = e.currentTarget.value; setQa((x) => x.map((y, j) => (j === i ? { ...y, answer: v } : y))); }} />
          ))}
          <Group><Text size="sm">Rating</Text><Rating value={rating} onChange={setRating} /></Group>
          <SegmentedControl value={outcome} onChange={setOutcome} data={[
            { value: "proceed", label: "Proceed" }, { value: "hold", label: "Hold" }, { value: "not_proceed", label: "Do not proceed" }]} />
          <Textarea label={outcome === "proceed" ? "Notes" : "Notes (required)"} autosize minRows={2} value={notes}
            onChange={(e) => setNotes(e.currentTarget.value)} />
          <Group justify="flex-end">
            <Button size="xs" loading={act.isPending} disabled={outcome !== "proceed" && !notes.trim()}
              onClick={() => act.mutate({ path: `/applications/${o.application_id}/screenings`,
                body: { questions: qa.filter((q) => q.answer.trim()), rating, outcome, notes: notes || null } })}>
              Save screening
            </Button>
          </Group>
        </Section>
      )}
    </Stack>
  );
}

// --- client submission -----------------------------------------------------------------------
function SubmissionForm({ o, onDone }: { o: Overview; onDone: () => void }) {
  const act = useAct(o.application_id);
  const prep = useQuery({
    queryKey: ["applications", o.application_id, "submission-prep"],
    queryFn: () => api<Schemas["SubmissionPrepOut"]>("GET", `/applications/${o.application_id}/submission-prep`),
  });
  const [delivery, setDelivery] = useState("email");
  const [contact, setContact] = useState<string | null>(null);
  const [resume, setResume] = useState<string | null>(null);
  const [summary, setSummary] = useState<string | null>(null);
  const [ctc, setCtc] = useState(false);
  if (prep.isPending) return <Skeleton h={120} />;
  if (prep.error) return <ErrorState error={prep.error} onRetry={() => void prep.refetch()} />;
  const text = summary ?? prep.data.summary;
  return (
    <Card withBorder padding="sm">
      <Stack gap="xs">
        <SegmentedControl size="xs" value={delivery} onChange={setDelivery}
          data={[{ value: "email", label: "Email the client" }, { value: "manual", label: "Uploaded on the client's portal" }]} />
        <Select size="xs" label="Client contact" value={contact} onChange={setContact}
          data={prep.data.contacts.map((c) => ({ value: c.id, label: `${c.name}${c.email ? ` <${c.email}>` : " (no email)"}`,
            disabled: delivery === "email" && !c.email }))} />
        <Select size="xs" label="Resume" placeholder="Current resume" clearable value={resume} onChange={setResume}
          data={prep.data.resumes.map((r) => ({ value: r.id, label: `Version ${r.version}${r.is_current ? " (current)" : ""} · ${formatDate(r.created_at)}` }))} />
        <Textarea size="xs" label="Profile summary (no contact details)" autosize minRows={5} value={text}
          onChange={(e) => setSummary(e.currentTarget.value)} />
        {o.can_see_ctc && <Checkbox size="xs" label="Include current and expected CTC" checked={ctc}
          onChange={(e) => setCtc(e.currentTarget.checked)} />}
        <Group justify="flex-end">
          <Button size="xs" variant="default" onClick={onDone}>Cancel</Button>
          <Button size="xs" loading={act.isPending} disabled={delivery === "email" && !contact}
            onClick={() => act.mutate({ path: `/applications/${o.application_id}/submissions`,
              body: { contact_id: contact, resume_id: resume, summary: text, include_ctc: ctc, delivery } }, { onSuccess: onDone })}>
            Save draft
          </Button>
        </Group>
      </Stack>
    </Card>
  );
}

function SubmissionTab({ o }: { o: Overview }) {
  const { data: me } = useMe();
  const act = useAct(o.application_id);
  const [creating, setCreating] = useState(false);
  const [feedbackFor, setFeedbackFor] = useState<string | null>(null);
  const [fbOutcome, setFbOutcome] = useState("shortlisted");
  const [fbText, setFbText] = useState("");
  const open = o.submissions.find((s) => !["rejected", "withdrawn"].includes(s.status));
  const approved = o.shortlist_status === "approved";
  return (
    <Stack>
      <Group gap="xs">
        <Text size="sm">Shortlist:</Text>
        {o.shortlist_status ? <StatusBadge s={o.shortlist_status} /> : <Text size="sm" c="dimmed">not requested</Text>}
        {!approved && o.shortlist_status !== "pending" && can(me, "application.manage") && (
          <Button size="compact-xs" variant="light" loading={act.isPending}
            onClick={() => act.mutate({ path: `/applications/${o.application_id}/shortlist`, body: {} })}>
            {can(me, "shortlist.approve") ? "Approve shortlist" : "Request shortlist approval"}
          </Button>
        )}
      </Group>
      {o.submissions.map((s) => (
        <Card key={s.id} withBorder padding="sm">
          <Group justify="space-between">
            <Group gap="xs"><StatusBadge s={s.status} />
              <Text size="sm">{s.delivery === "email" ? `Email to ${s.contact_name ?? "client"}` : "Client portal"}</Text></Group>
            {s.submitted_at && <Text size="xs" c="dimmed">Sent {formatDateTime(s.submitted_at)}</Text>}
          </Group>
          <Text size="sm" mt={4} style={{ whiteSpace: "pre-wrap" }}>{s.profile_summary}</Text>
          {s.include_ctc && <Text size="xs" c="dimmed">CTC included</Text>}
          {s.client_feedback && <Text size="sm" mt={4}><b>Client:</b> {s.client_feedback}</Text>}
          <Group gap="xs" mt="xs">
            {s.status === "draft" && can(me, "submission.prepare") && (
              <Button size="compact-xs" onClick={() => act.mutate({ path: `/submissions/${s.id}/submit` })}>
                {can(me, "submission.approve") ? "Send to client" : "Send for approval"}
              </Button>
            )}
            {s.status === "approved" && can(me, "submission.approve") && (
              <Button size="compact-xs" onClick={() => act.mutate({ path: `/submissions/${s.id}/send` })}>Send again</Button>
            )}
            {["submitted", "on_hold"].includes(s.status) && can(me, "application.manage") && (
              <Button size="compact-xs" variant="light" onClick={() => setFeedbackFor(s.id)}>Record client feedback</Button>
            )}
          </Group>
        </Card>
      ))}
      {!open && approved && can(me, "submission.prepare") && (creating
        ? <SubmissionForm o={o} onDone={() => setCreating(false)} />
        : <Button size="xs" w="fit-content" onClick={() => setCreating(true)}>Prepare a submission</Button>)}
      <Modal opened={!!feedbackFor} onClose={() => setFeedbackFor(null)} title="Client feedback" centered>
        <Stack>
          <SegmentedControl value={fbOutcome} onChange={setFbOutcome} data={[
            { value: "shortlisted", label: "Shortlisted" }, { value: "on_hold", label: "On hold" }, { value: "rejected", label: "Not selected" }]} />
          <Textarea label="What the client said" autosize minRows={3} value={fbText} onChange={(e) => setFbText(e.currentTarget.value)} />
          <Group justify="flex-end">
            <Button disabled={fbOutcome === "rejected" && !fbText.trim()} loading={act.isPending}
              onClick={() => feedbackFor && act.mutate({ path: `/submissions/${feedbackFor}/feedback`,
                body: { outcome: fbOutcome, feedback: fbText || null } }, { onSuccess: () => setFeedbackFor(null) })}>Save</Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  );
}

// --- interviews ------------------------------------------------------------------------------
function InterviewForm({ o, onDone }: { o: Overview; onDone: () => void }) {
  const act = useAct(o.application_id);
  const people = useQuery({ queryKey: ["interviewers"], queryFn: () => api<Schemas["InterviewerOptionOut"][]>("GET", "/interviewers") });
  const [roundType, setRoundType] = useState("technical");
  const [mode, setMode] = useState("video");
  const [when, setWhen] = useState("");
  const [duration, setDuration] = useState(60);
  const [location, setLocation] = useState("");
  const [interviewer, setInterviewer] = useState<string | null>(null);
  const [external, setExternal] = useState("");
  const [sendInvite, setSendInvite] = useState(true);
  return (
    <Card withBorder padding="sm">
      <Stack gap="xs">
        <Group grow>
          <Select size="xs" label="Round" value={roundType} allowDeselect={false} onChange={(v) => v && setRoundType(v)}
            data={Object.entries(ROUND).map(([value, l]) => ({ value, label: l }))} />
          <Select size="xs" label="How" value={mode} allowDeselect={false} onChange={(v) => v && setMode(v)}
            data={Object.entries(MODE).map(([value, l]) => ({ value, label: l }))} />
        </Group>
        <Group grow>
          <TextInput size="xs" type="datetime-local" label="Starts (India time)" value={when} onChange={(e) => setWhen(e.currentTarget.value)} />
          <NumberInput size="xs" label="Minutes" min={15} max={480} step={15} value={duration} onChange={(v) => setDuration(Number(v) || 60)} />
        </Group>
        {mode !== "phone" && (
          <TextInput size="xs" label={mode === "video" ? "Meeting link" : "Venue"} placeholder={mode === "video" ? "https://…" : ""}
            value={location} onChange={(e) => setLocation(e.currentTarget.value)} />
        )}
        <Group grow>
          <Select size="xs" label="LeadIC interviewer" clearable searchable value={interviewer} onChange={setInterviewer}
            data={(people.data ?? []).map((u) => ({ value: u.id, label: u.full_name }))} />
          <TextInput size="xs" label="Or client interviewer" value={external} onChange={(e) => setExternal(e.currentTarget.value)} />
        </Group>
        <Checkbox size="xs" label="Email the candidate a calendar invitation" checked={sendInvite}
          onChange={(e) => setSendInvite(e.currentTarget.checked)} />
        <Group justify="flex-end">
          <Button size="xs" variant="default" onClick={onDone}>Cancel</Button>
          <Button size="xs" disabled={!when} loading={act.isPending} onClick={() => act.mutate({
            path: `/applications/${o.application_id}/interviews`,
            body: { round_type: roundType, mode, starts_at: `${when}:00+05:30`, duration_minutes: duration,
              location: location || null, send_invite: sendInvite,
              interviewers: [...(interviewer ? [{ user_id: interviewer }] : []), ...(external ? [{ name: external }] : [])] },
          }, { onSuccess: onDone })}>Schedule</Button>
        </Group>
      </Stack>
    </Card>
  );
}

function FeedbackModal({ o, interviewId, onClose }: { o: Overview; interviewId: string; onClose: () => void }) {
  const act = useAct(o.application_id);
  const [ratings, setRatings] = useState<Record<string, number>>({ technical: 3, communication: 3 });
  const [rec, setRec] = useState("hire");
  const [comments, setComments] = useState("");
  const [external, setExternal] = useState("");
  return (
    <Modal opened onClose={onClose} title="Interview feedback" centered>
      <Stack>
        <TextInput label="Interviewer (leave empty if it is you)" value={external} onChange={(e) => setExternal(e.currentTarget.value)} />
        {Object.keys(ratings).map((k) => (
          <Group key={k} justify="space-between"><Text size="sm">{label(k)}</Text>
            <Rating value={ratings[k]} onChange={(v) => setRatings({ ...ratings, [k]: v })} /></Group>
        ))}
        <SegmentedControl value={rec} onChange={setRec} data={Object.entries(REC).map(([value, r]) => ({ value, label: r.label }))} />
        <Textarea label="Comments" autosize minRows={3} value={comments} onChange={(e) => setComments(e.currentTarget.value)} />
        <Group justify="flex-end">
          <Button loading={act.isPending} disabled={rec === "no_hire" && !comments.trim()}
            onClick={() => act.mutate({ path: `/interviews/${interviewId}/feedback`,
              body: { ratings, recommendation: rec, comments: comments || null, interviewer_name: external || null } }, { onSuccess: onClose })}>
            Save feedback
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

function InterviewsTab({ o }: { o: Overview }) {
  const { data: me } = useMe();
  const act = useAct(o.application_id);
  const [adding, setAdding] = useState(false);
  const [feedbackFor, setFeedbackFor] = useState<string | null>(null);
  const [moving, setMoving] = useState<string | null>(null);
  const [when, setWhen] = useState("");
  return (
    <Stack>
      {o.interviews.map((i) => (
        <Card key={i.id} withBorder padding="sm">
          <Group justify="space-between">
            <Group gap="xs"><Text size="sm" fw={500}>Round {i.round_no}: {ROUND[i.round_type]}</Text><StatusBadge s={i.status} /></Group>
            <Text size="xs" c="dimmed">{formatDateTime(i.starts_at)} · {MODE[i.mode]}</Text>
          </Group>
          {i.location && (i.location.startsWith("https://")
            ? <Anchor size="xs" href={i.location} target="_blank" rel="noopener noreferrer">{i.location}</Anchor>
            : <Text size="xs">{i.location}</Text>)}
          {i.interviewers.length > 0 && <Text size="xs" c="dimmed">With {i.interviewers.map((x) => String(x.name)).join(", ")}</Text>}
          {i.feedback.map((f) => (
            <Text key={f.id} size="sm" mt={4}>
              <Badge size="xs" color={REC[f.recommendation]?.color}>{REC[f.recommendation]?.label}</Badge>{" "}
              <b>{f.interviewer_name}</b>: {Object.entries(f.ratings).map(([k, v]) => `${label(k)} ${v}/5`).join(", ")}
              {f.comments ? ` · ${f.comments}` : ""}
            </Text>
          ))}
          <Group gap="xs" mt="xs">
            {i.status !== "cancelled" && <Button size="compact-xs" variant="light" onClick={() => setFeedbackFor(i.id)}>Add feedback</Button>}
            {i.status === "scheduled" && can(me, "interview.manage") && (
              <>
                <Button size="compact-xs" variant="subtle" onClick={() => setMoving(i.id)}>Reschedule</Button>
                <Button size="compact-xs" variant="subtle" onClick={() => act.mutate({ path: `/interviews/${i.id}/no-show` })}>No-show</Button>
                <Button size="compact-xs" variant="subtle" color="red"
                  onClick={() => act.mutate({ path: `/interviews/${i.id}/cancel`, body: { reason: "Cancelled by recruiter", notify: true } })}>
                  Cancel
                </Button>
              </>
            )}
          </Group>
        </Card>
      ))}
      {can(me, "interview.manage") && (adding
        ? <InterviewForm o={o} onDone={() => setAdding(false)} />
        : <Button size="xs" w="fit-content" onClick={() => setAdding(true)}>Schedule an interview</Button>)}
      {feedbackFor && <FeedbackModal o={o} interviewId={feedbackFor} onClose={() => setFeedbackFor(null)} />}
      <Modal opened={!!moving} onClose={() => setMoving(null)} title="Reschedule" centered>
        <Stack>
          <TextInput type="datetime-local" label="New time (India time)" value={when} onChange={(e) => setWhen(e.currentTarget.value)} />
          <Text size="xs" c="dimmed">The candidate receives an updated calendar invitation.</Text>
          <Group justify="flex-end">
            <Button disabled={!when} loading={act.isPending} onClick={() => moving && act.mutate(
              { method: "PATCH", path: `/interviews/${moving}`, body: { starts_at: `${when}:00+05:30`, send_invite: true } },
              { onSuccess: () => setMoving(null) })}>Move</Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  );
}

// --- offer -----------------------------------------------------------------------------------
function OfferTab({ o }: { o: Overview }) {
  const { data: me } = useMe();
  const act = useAct(o.application_id);
  const [designation, setDesignation] = useState(o.requirement_title);
  const [ctc, setCtc] = useState(0);
  const [joining, setJoining] = useState("");
  const [declining, setDeclining] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const current = o.offers.find((x) => !["declined", "revoked"].includes(x.status));
  const joiningCall = (id: string, body: object): Call => ({ method: "PATCH", path: `/joining/${id}`, body });
  return (
    <Stack>
      {!o.can_see_ctc && <Alert color="gray" py={6}>CTC amounts are hidden from you for this candidate.</Alert>}
      {o.offers.map((x) => (
        <Card key={x.id} withBorder padding="sm">
          <Group justify="space-between">
            <Group gap="xs"><Text size="sm" fw={500}>{x.designation}</Text><StatusBadge s={x.status} /></Group>
            {x.offered_ctc && <Text size="sm">{inr(x.offered_ctc)} per year</Text>}
          </Group>
          <Text size="xs" c="dimmed">
            {x.expected_ctc ? `Expected ${inr(x.expected_ctc)} · ` : ""}
            {x.joining_date ? `Joining ${formatDate(x.joining_date)}` : "Joining date not set"}
          </Text>
          {x.decline_reason && <Text size="xs" c="red">{x.decline_reason}</Text>}
          {x.joining && (
            <Group gap="xs" mt={4}><Text size="xs">Joining:</Text><StatusBadge s={x.joining.status} />
              {x.joining.joined_on && <Text size="xs">{formatDate(x.joining.joined_on)}</Text>}</Group>
          )}
          <Group gap="xs" mt="xs">
            {x.status === "draft" && can(me, "offer.manage") && (
              <Button size="compact-xs" onClick={() => act.mutate({ path: `/offers/${x.id}/submit` })}>
                {can(me, "offer.approve") ? "Approve offer" : "Send for approval"}
              </Button>
            )}
            {x.status === "approved" && can(me, "offer.manage") && (
              <Button size="compact-xs" onClick={() => act.mutate({ path: `/offers/${x.id}/release` })}>Mark as given to the candidate</Button>
            )}
            {x.status === "released" && can(me, "offer.manage") && (
              <>
                <Button size="compact-xs" color="teal" onClick={() => act.mutate({ path: `/offers/${x.id}/response`, body: { accepted: true } })}>
                  Accepted
                </Button>
                <Button size="compact-xs" variant="light" color="red" onClick={() => setDeclining(x.id)}>Declined</Button>
              </>
            )}
            {x.joining && ["awaiting", "deferred"].includes(x.joining.status) && can(me, "offer.manage") && (
              <>
                {o.stage_code === "offer_accepted" && (
                  <Button size="compact-xs" variant="light" onClick={() => act.mutate(joiningCall(x.joining!.id, { status: "awaiting" }))}>
                    Serving notice
                  </Button>
                )}
                <Button size="compact-xs" color="teal" onClick={() => act.mutate(joiningCall(x.joining!.id, { status: "joined" }))}>Joined</Button>
                <Button size="compact-xs" variant="subtle" color="red"
                  onClick={() => act.mutate(joiningCall(x.joining!.id, { status: "no_show", note: "Did not join on the agreed date" }))}>
                  Did not join
                </Button>
              </>
            )}
          </Group>
        </Card>
      ))}
      {!current && can(me, "offer.manage") && o.can_see_ctc && (
        <Card withBorder padding="sm">
          <Stack gap="xs">
            <Title order={3} size="h6">Prepare an offer</Title>
            <TextInput size="xs" label="Designation" value={designation} onChange={(e) => setDesignation(e.currentTarget.value)} />
            <Group grow>
              <NumberInput size="xs" label="Annual CTC (lakh)" min={0} decimalScale={2} value={ctc} onChange={(v) => setCtc(Number(v) || 0)} />
              <TextInput size="xs" type="date" label="Joining date" value={joining} onChange={(e) => setJoining(e.currentTarget.value)} />
            </Group>
            <Group justify="flex-end">
              <Button size="xs" disabled={ctc <= 0 || !designation.trim()} loading={act.isPending}
                onClick={() => act.mutate({ path: `/applications/${o.application_id}/offers`,
                  body: { designation, offered_ctc_lakh: ctc, joining_date: joining || null } })}>Save draft</Button>
            </Group>
          </Stack>
        </Card>
      )}
      <Modal opened={!!declining} onClose={() => setDeclining(null)} title="Offer declined" centered>
        <Stack>
          <Textarea label="Reason given" autosize minRows={2} value={reason} onChange={(e) => setReason(e.currentTarget.value)} />
          <Group justify="flex-end">
            <Button disabled={!reason.trim()} onClick={() => declining && act.mutate(
              { path: `/offers/${declining}/response`, body: { accepted: false, reason } }, { onSuccess: () => setDeclining(null) })}>
              Save
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  );
}

function HistoryTab({ appId }: { appId: string }) {
  const h = useQuery({ queryKey: ["applications", appId, "history"],
    queryFn: () => api<Schemas["StageHistoryOut"][]>("GET", `/applications/${appId}/history`) });
  if (h.isPending) return <Skeleton h={80} />;
  if (h.error) return <ErrorState error={h.error} onRetry={() => void h.refetch()} />;
  return (
    <Timeline bulletSize={12} lineWidth={2} active={h.data.length}>
      {h.data.map((x, i) => (
        <Timeline.Item key={i} title={<Text size="sm" fw={500}>{x.to_stage}</Text>}>
          {x.reason && <Text size="xs">{x.reason}</Text>}
          <Text size="xs" c="dimmed">{formatDateTime(x.changed_at)}{x.changed_by_name ? ` · ${x.changed_by_name}` : ""}</Text>
        </Timeline.Item>
      ))}
    </Timeline>
  );
}

export function ApplicationDrawer({ applicationId, onClose }: { applicationId: string | null; onClose: () => void }) {
  const o = useQuery({
    queryKey: overviewKey(applicationId ?? ""),
    queryFn: () => api<Overview>("GET", `/applications/${applicationId}/overview`),
    enabled: !!applicationId,
  });
  return (
    <Drawer opened={!!applicationId} onClose={onClose} position="right" size="xl"
      title={o.data ? (
        <Stack gap={0}>
          <Anchor component={Link} to={`/candidates/${o.data.candidate_id}`} fw={600}>{o.data.candidate_name}</Anchor>
          <Text size="xs" c="dimmed">{o.data.requirement_title} · {o.data.stage_name}</Text>
        </Stack>
      ) : "Application"}>
      {o.isPending ? <Skeleton h={200} /> : o.error ? <ErrorState error={o.error} onRetry={() => void o.refetch()} /> : (
        <Tabs defaultValue="screening" keepMounted={false}>
          <Tabs.List mb="md">
            <Tabs.Tab value="screening">Screening</Tabs.Tab>
            <Tabs.Tab value="submission">Client</Tabs.Tab>
            <Tabs.Tab value="interviews">Interviews</Tabs.Tab>
            <Tabs.Tab value="offer">Offer</Tabs.Tab>
            <Tabs.Tab value="history">History</Tabs.Tab>
          </Tabs.List>
          <Tabs.Panel value="screening"><ScreeningTab o={o.data} /></Tabs.Panel>
          <Tabs.Panel value="submission"><SubmissionTab o={o.data} /></Tabs.Panel>
          <Tabs.Panel value="interviews"><InterviewsTab o={o.data} /></Tabs.Panel>
          <Tabs.Panel value="offer"><OfferTab o={o.data} /></Tabs.Panel>
          <Tabs.Panel value="history"><HistoryTab appId={o.data.application_id} /></Tabs.Panel>
        </Tabs>
      )}
    </Drawer>
  );
}
