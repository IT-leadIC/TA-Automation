import { Badge, Button, Card, Group, Skeleton, Spoiler, Stack, Text, ThemeIcon, Title, Tooltip } from "@mantine/core";
import {
  IconArrowBackUp, IconBrandLinkedin, IconBrandWhatsapp, IconCalendarEvent, IconMail, IconPhone, IconPlus, IconSparkles,
} from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api, type Schemas } from "../../api/client";
import type { Candidate } from "../../api/queries";
import { can, useMe } from "../../auth/session";
import { ErrorState } from "../../components/ErrorState";
import { formatDateTime } from "../../lib/format";
import { ComposeModal, messageKeys } from "./ComposeModal";
import { CHANNEL, MESSAGE_STATUS, PURPOSE } from "./labels";

const ICON = { email: IconMail, whatsapp: IconBrandWhatsapp, linkedin: IconBrandLinkedin, phone: IconPhone } as const;

export function MessageItem({ m }: { m: Schemas["CommOut"] }) {
  const Icon = m.direction === "inbound" ? IconArrowBackUp : ICON[m.channel as keyof typeof ICON] ?? IconMail;
  return (
    <Group align="flex-start" wrap="nowrap" gap="sm">
      <ThemeIcon variant="light" color={m.direction === "inbound" ? "cyan" : "gray"} size="md"><Icon size={16} /></ThemeIcon>
      <Stack gap={2} style={{ flex: 1, minWidth: 0 }}>
        <Group gap={6} wrap="wrap">
          <Text size="sm" fw={500}>
            {m.direction === "inbound" ? `Reply (${CHANNEL[m.channel]})` : `${CHANNEL[m.channel]} · ${PURPOSE[m.purpose] ?? m.purpose}`}
          </Text>
          <Badge size="xs" variant="light" color={MESSAGE_STATUS[m.status]?.color}>{MESSAGE_STATUS[m.status]?.label}</Badge>
          {m.opt_out && <Badge size="xs" color="red">Asked to stop</Badge>}
          {m.ai_drafted && <Tooltip label="Drafted with AI, edited and sent by a person"><IconSparkles size={14} /></Tooltip>}
          {m.invite && <Tooltip label="Calendar invitation attached"><IconCalendarEvent size={14} /></Tooltip>}
        </Group>
        <Text size="xs" c="dimmed">
          {formatDateTime(m.sent_at ?? m.created_at)}
          {m.created_by_name ? ` · ${m.created_by_name}` : ""}
          {m.requirement_title ? ` · ${m.requirement_title}` : ""}
          {m.status === "queued" && m.scheduled_for ? ` · sends ${formatDateTime(m.scheduled_for)}` : ""}
        </Text>
        {m.subject && <Text size="sm" fw={500}>{m.subject}</Text>}
        <Spoiler maxHeight={60} showLabel="More" hideLabel="Less">
          <Text size="sm" style={{ whiteSpace: "pre-wrap" }}>{m.body}</Text>
        </Spoiler>
        {m.error && <Text size="xs" c="red">{m.error}</Text>}
        {m.review_note && <Text size="xs" c="orange">Returned: {m.review_note}</Text>}
      </Stack>
    </Group>
  );
}

export function MessagesPanel({ candidate }: { candidate: Candidate }) {
  const { data: me } = useMe();
  const [composing, setComposing] = useState(false);
  const list = useQuery({
    queryKey: messageKeys.candidate(candidate.id),
    queryFn: () => api<Schemas["CommOut"][]>("GET", `/candidates/${candidate.id}/communications`),
  });
  return (
    <Card withBorder padding="lg">
      <Group justify="space-between" mb="sm">
        <Title order={2} size="h5">Messages</Title>
        {can(me, "message.draft") && (
          <Button size="xs" leftSection={<IconPlus size={14} />} onClick={() => setComposing(true)}
            disabled={candidate.do_not_contact} title={candidate.do_not_contact ? "Marked do not contact" : undefined}>
            New message
          </Button>
        )}
      </Group>
      {list.isPending ? <Skeleton h={60} /> : list.error ? <ErrorState error={list.error} onRetry={() => void list.refetch()} /> : (
        <Stack gap="md">
          {list.data.length === 0 && <Text size="sm" c="dimmed">No messages yet.</Text>}
          {list.data.map((m) => <MessageItem key={m.id} m={m} />)}
        </Stack>
      )}
      {composing && <ComposeModal candidate={candidate} onClose={() => setComposing(false)} />}
    </Card>
  );
}
