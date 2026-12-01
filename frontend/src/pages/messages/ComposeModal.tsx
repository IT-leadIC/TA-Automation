import {
  Alert, Anchor, Button, CopyButton, Group, List, Modal, NumberInput, SegmentedControl, Select, Stack, Switch,
  Text, Textarea, TextInput,
} from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { IconBrandWhatsapp, IconCopy, IconSparkles } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type Schemas } from "../../api/client";
import { type Candidate, candidateKeys } from "../../api/queries";
import { errorMessage } from "../../components/ErrorState";
import { CHANNEL, PURPOSE } from "./labels";

type Channel = "email" | "whatsapp" | "linkedin" | "phone";
type Preview = Schemas["PreviewOut"];
type Comm = Schemas["CommOut"];

export const messageKeys = {
  candidate: (id: string) => candidateKeys.part(id, "messages"),
  mine: ["messages", "mine"] as const,
  approvals: ["messages", "approvals"] as const,
};

/** India time for the invite, sent to the API with its offset. */
function istIso(local: string): string {
  return `${local}:00+05:30`;
}

export function ComposeModal({ candidate, onClose }: { candidate: Candidate; onClose: () => void }) {
  const qc = useQueryClient();
  const [channel, setChannel] = useState<Channel>("email");
  const [purpose, setPurpose] = useState("outreach");
  const [requirementId, setRequirementId] = useState<string | null>(null);
  const [templateId, setTemplateId] = useState<string | null>(null);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [aiDrafted, setAiDrafted] = useState(false);
  const [instructions, setInstructions] = useState("");
  const [withInvite, setWithInvite] = useState(false);
  const [inviteAt, setInviteAt] = useState("");
  const [duration, setDuration] = useState<number>(60);
  const [link, setLink] = useState("");
  const [direction, setDirection] = useState("outbound");

  const apps = useQuery({
    queryKey: candidateKeys.part(candidate.id, "applications"),
    queryFn: () => api<Schemas["CandidateApplicationOut"][]>("GET", `/candidates/${candidate.id}/applications`),
  });
  const templates = useQuery({
    queryKey: ["messages", "templates"],
    queryFn: () => api<Schemas["TemplateOut"][]>("GET", "/message-templates"),
  });
  const invite = channel === "email" && withInvite && inviteAt
    ? { start: istIso(inviteAt), duration_minutes: duration, url: link.startsWith("https://") ? link : null,
        location: link && !link.startsWith("https://") ? link : null }
    : null;
  const [debounced] = useDebouncedValue({ channel, requirementId, subject, body, invite }, 400);
  const preview = useQuery({
    queryKey: ["messages", "preview", candidate.id, debounced],
    queryFn: () => api<Preview>("POST", "/communications/preview", {
      candidate_id: candidate.id, channel: debounced.channel, requirement_id: debounced.requirementId,
      subject: debounced.channel === "email" ? debounced.subject : null, body: debounced.body, invite: debounced.invite,
    }),
    enabled: debounced.body.trim().length > 0 && channel !== "phone",
    retry: false,
  });

  const aiDraft = useMutation({
    mutationFn: () => api<Schemas["AIDraftOut"]>("POST", "/communications/ai-draft", {
      candidate_id: candidate.id, requirement_id: requirementId, channel, purpose, instructions }),
    onSuccess: (d) => { setSubject(d.subject); setBody(d.body); setAiDrafted(true); },
    onError: (err) => notifications.show({ color: "red", message: errorMessage(err) }),
  });

  const done = async (message: string) => {
    await qc.invalidateQueries({ queryKey: messageKeys.candidate(candidate.id) });
    await qc.invalidateQueries({ queryKey: ["messages"] });
    notifications.show({ color: "teal", message });
    onClose();
  };
  const email = useMutation({
    mutationFn: async (andSend: boolean) => {
      const draft = await api<Comm>("POST", "/communications", {
        candidate_id: candidate.id, channel: "email", purpose, requirement_id: requirementId, template_id: templateId,
        subject, body, invite, ai_drafted: aiDrafted });
      return andSend ? api<Comm>("POST", `/communications/${draft.id}/send`) : draft;
    },
    onSuccess: (m) => done({
      draft: "Saved as a draft.", pending_approval: "Sent for approval.", queued: "Scheduled: it will be sent after quiet hours.",
      sent: "Email sent.", failed: "Could not send. It is in Messages to retry.",
    }[m.status] ?? "Saved."),
  });
  const log = useMutation({
    mutationFn: (text: string) => api<Comm>("POST", "/communications/log", {
      candidate_id: candidate.id, channel, direction: channel === "phone" ? direction : "outbound", purpose,
      requirement_id: requirementId, body: text }),
    onSuccess: () => done("Logged."),
  });

  const channelTemplates = (templates.data ?? []).filter((t) => t.channel === channel);
  const blocking = (preview.data?.problems ?? []).filter((p) => p.blocking);
  const warnings = (preview.data?.problems ?? []).filter((p) => !p.blocking);
  const error = email.error ?? log.error;

  return (
    <Modal opened onClose={onClose} title={`Message ${candidate.full_name}`} size="xl" centered>
      <Stack>
        <SegmentedControl value={channel} onChange={(v) => { setChannel(v as Channel); setTemplateId(null); }}
          data={(["email", "whatsapp", "linkedin", "phone"] as const).map((c) => ({ value: c, label: CHANNEL[c]! }))} />
        <Group grow>
          <Select label="Purpose" value={purpose} allowDeselect={false} onChange={(v) => v && setPurpose(v)}
            data={Object.entries(PURPOSE).map(([value, label]) => ({ value, label }))} />
          <Select label="About requirement" placeholder="None" clearable value={requirementId} onChange={setRequirementId}
            data={(apps.data ?? []).map((a) => ({ value: a.requirement_id, label: `${a.requirement_title} (${a.client_name})` }))} />
        </Group>

        {channel === "phone" ? (
          <>
            <Select label="Call" value={direction} onChange={(v) => v && setDirection(v)} allowDeselect={false} w={240}
              data={[{ value: "outbound", label: "I called the candidate" }, { value: "inbound", label: "The candidate called" }]} />
            <Textarea label="Notes" autosize minRows={3} value={body} onChange={(e) => setBody(e.currentTarget.value)} />
          </>
        ) : (
          <>
            <Group align="flex-end" wrap="nowrap">
              <Select label="Template" placeholder={channelTemplates.length ? "Start from a template" : "No templates yet"}
                clearable style={{ flex: 1 }} value={templateId} data={channelTemplates.map((t) => ({ value: t.id, label: t.name }))}
                onChange={(id) => {
                  setTemplateId(id);
                  const t = channelTemplates.find((x) => x.id === id);
                  if (t) { setSubject(t.subject ?? ""); setBody(t.body); setPurpose(t.purpose); setAiDrafted(false); }
                }} />
              <TextInput placeholder="Optional: what to say" style={{ flex: 1 }} value={instructions}
                onChange={(e) => setInstructions(e.currentTarget.value)} aria-label="Instructions for the AI draft" />
              <Button variant="light" leftSection={<IconSparkles size={16} />} loading={aiDraft.isPending}
                onClick={() => aiDraft.mutate()}>Draft with AI</Button>
            </Group>
            {channel === "email" && (
              <TextInput label="Subject" value={subject} onChange={(e) => setSubject(e.currentTarget.value)} />
            )}
            <Textarea label="Message" autosize minRows={6} maxRows={16} value={body}
              description="Placeholders such as {{candidate.first_name}} are filled in for you."
              onChange={(e) => setBody(e.currentTarget.value)} />
            {channel === "email" && (
              <>
                <Switch label="Attach a calendar invitation (interview)" checked={withInvite}
                  onChange={(e) => { setWithInvite(e.currentTarget.checked); if (e.currentTarget.checked) setPurpose("interview_invite"); }} />
                {withInvite && (
                  <Group grow>
                    <TextInput type="datetime-local" label="Starts (India time)" value={inviteAt}
                      onChange={(e) => setInviteAt(e.currentTarget.value)} />
                    <NumberInput label="Minutes" min={15} max={480} step={15} value={duration}
                      onChange={(v) => setDuration(typeof v === "number" ? v : 60)} />
                    <TextInput label="Meeting link or venue" placeholder="https://… or office address" value={link}
                      onChange={(e) => setLink(e.currentTarget.value)} />
                  </Group>
                )}
              </>
            )}
          </>
        )}

        {preview.data && channel !== "phone" && (
          <Stack gap={6}>
            <Text size="sm" fw={500}>What the candidate will see</Text>
            <Text size="sm" p="sm" bg="var(--mantine-color-gray-0)" style={{ whiteSpace: "pre-wrap", borderRadius: 4 }}>
              {preview.data.subject && <><b>{preview.data.subject}</b>{"\n\n"}</>}
              {preview.data.body}
            </Text>
            {blocking.length > 0 && (
              <Alert color="red" py={6}><List size="sm">{blocking.map((p) => <List.Item key={p.code}>{p.message}</List.Item>)}</List></Alert>
            )}
            {warnings.map((p) => <Text key={p.code} size="xs" c="orange">{p.message}</Text>)}
          </Stack>
        )}
        {error && <Alert color="red">{errorMessage(error)}</Alert>}

        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>Close</Button>
          {channel === "email" && (
            <>
              <Button variant="light" loading={email.isPending && email.variables === false} disabled={!body.trim()}
                onClick={() => email.mutate(false)}>Save draft</Button>
              <Button loading={email.isPending && email.variables === true} disabled={!body.trim() || blocking.length > 0}
                onClick={() => email.mutate(true)}>Send</Button>
            </>
          )}
          {channel === "whatsapp" && (
            <>
              {preview.data?.whatsapp_url && (
                <Anchor href={preview.data.whatsapp_url} target="_blank" rel="noopener noreferrer">
                  <Button variant="light" color="green" leftSection={<IconBrandWhatsapp size={16} />} component="span">
                    Open in WhatsApp
                  </Button>
                </Anchor>
              )}
              <Button disabled={!preview.data || blocking.some((p) => p.code !== "no_contact_access")}
                loading={log.isPending} onClick={() => log.mutate(preview.data!.body)}>I sent it: log</Button>
            </>
          )}
          {channel === "linkedin" && (
            <>
              <CopyButton value={preview.data?.body ?? ""}>
                {({ copied, copy }) => (
                  <Button variant="light" leftSection={<IconCopy size={16} />} disabled={!preview.data} onClick={copy}>
                    {copied ? "Copied" : "Copy text"}
                  </Button>
                )}
              </CopyButton>
              <Button disabled={!preview.data} loading={log.isPending} onClick={() => log.mutate(preview.data!.body)}>
                I sent it on LinkedIn: log
              </Button>
            </>
          )}
          {channel === "phone" && (
            <Button disabled={!body.trim()} loading={log.isPending} onClick={() => log.mutate(body)}>Log call</Button>
          )}
        </Group>
      </Stack>
    </Modal>
  );
}
