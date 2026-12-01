import { Alert, Badge, Button, Card, Grid, Group, NumberInput, PasswordInput, Select, Stack, Text, TextInput, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type Schemas } from "../../api/client";
import { errorMessage } from "../../components/ErrorState";
import { formatDateTime } from "../../lib/format";

type Status = Schemas["MailboxStatusOut"];
type Box = Schemas["MailboxOut"];

const STATUS: Record<string, { label: string; color: string }> = {
  ok: { label: "Connected", color: "teal" }, unverified: { label: "Not tested", color: "yellow" },
  failed: { label: "Not working", color: "red" },
};

/** GoDaddy defaults; the recruiter can change them. */
const DEFAULTS = { smtp_host: "smtpout.secureserver.net", smtp_port: 465, smtp_security: "ssl", imap_host: "imap.secureserver.net", imap_port: 993 };

export function MailboxCard({ email, name }: { email: string; name: string }) {
  const qc = useQueryClient();
  const status = useQuery({ queryKey: ["me", "mailbox"], queryFn: () => api<Status>("GET", "/me/mailbox") });
  const [editing, setEditing] = useState(false);
  const box = status.data?.mailbox;
  const [form, setForm] = useState<Omit<Box, "status" | "last_error" | "verified_at" | "last_polled_at"> & { password: string }>(
    { email, display_name: name, username: email, password: "", ...DEFAULTS });
  const set = <K extends keyof typeof form>(k: K, v: (typeof form)[K]) => setForm((f) => ({ ...f, [k]: v }));
  const refresh = () => qc.invalidateQueries({ queryKey: ["me", "mailbox"] });
  const save = useMutation({
    mutationFn: async () => {
      await api<Box>("PUT", "/me/mailbox", { ...form, password: form.password || null, imap_host: form.imap_host || null });
      return api<Box>("POST", "/me/mailbox/verify");
    },
    onSuccess: async (b) => {
      await refresh();
      setEditing(false);
      notifications.show({ color: b.status === "ok" ? "teal" : "red",
        message: b.status === "ok" ? "Mailbox connected." : `Saved, but the test failed: ${b.last_error}` });
    },
  });
  const verify = useMutation({ mutationFn: () => api<Box>("POST", "/me/mailbox/verify"), onSuccess: refresh });
  const remove = useMutation({ mutationFn: () => api("DELETE", "/me/mailbox"), onSuccess: refresh });

  return (
    <Card withBorder padding="lg">
      <Group justify="space-between" mb="xs">
        <Title order={2} size="h4">My mailbox</Title>
        {box && <Badge variant="light" color={STATUS[box.status]?.color}>{STATUS[box.status]?.label}</Badge>}
      </Group>
      {!editing ? (
        <Stack gap="sm">
          {box ? (
            <>
              <Text size="sm">Candidate emails are sent from <b>{box.email}</b> and replies are read from its inbox.</Text>
              {box.last_error && <Alert color="red" py={6}>{box.last_error}</Alert>}
              {box.last_polled_at && <Text size="xs" c="dimmed">Replies last checked {formatDateTime(box.last_polled_at)}</Text>}
              <Group>
                <Button size="xs" variant="light" loading={verify.isPending} onClick={() => verify.mutate()}>Test again</Button>
                <Button size="xs" variant="default" onClick={() => { setForm({ ...box, password: "", imap_host: box.imap_host ?? "", imap_port: box.imap_port ?? 993 }); setEditing(true); }}>Change</Button>
                <Button size="xs" variant="subtle" color="red" loading={remove.isPending} onClick={() => remove.mutate()}>Disconnect</Button>
              </Group>
            </>
          ) : (
            <>
              <Text size="sm" c="dimmed">
                {status.data?.company_mailbox
                  ? "Your candidate emails go from the company mailbox, with replies to your own address. Connect your mailbox to send from it instead."
                  : "Connect your GoDaddy mailbox to email candidates from LeadIC."}
              </Text>
              <Button size="xs" variant="light" w="fit-content" onClick={() => setEditing(true)}>Connect my mailbox</Button>
            </>
          )}
        </Stack>
      ) : (
        <Stack gap="sm">
          <Text size="xs" c="dimmed">Use an app password if your mailbox has two-step sign-in. It is stored encrypted and never shown again.</Text>
          <Grid>
            <Grid.Col span={6}><TextInput label="Email address" value={form.email} onChange={(e) => set("email", e.currentTarget.value)} /></Grid.Col>
            <Grid.Col span={6}><TextInput label="Name shown to candidates" value={form.display_name} onChange={(e) => set("display_name", e.currentTarget.value)} /></Grid.Col>
            <Grid.Col span={6}><TextInput label="Sign-in name" value={form.username} onChange={(e) => set("username", e.currentTarget.value)} /></Grid.Col>
            <Grid.Col span={6}><PasswordInput label="Password" placeholder={box ? "Leave blank to keep" : ""} value={form.password} onChange={(e) => set("password", e.currentTarget.value)} /></Grid.Col>
            <Grid.Col span={6}><TextInput label="Sending server (SMTP)" value={form.smtp_host} onChange={(e) => set("smtp_host", e.currentTarget.value)} /></Grid.Col>
            <Grid.Col span={3}><NumberInput label="Port" value={form.smtp_port} onChange={(v) => set("smtp_port", Number(v) || 465)} /></Grid.Col>
            <Grid.Col span={3}><Select label="Security" allowDeselect={false} value={form.smtp_security} onChange={(v) => v && set("smtp_security", v)}
              data={[{ value: "ssl", label: "SSL/TLS" }, { value: "starttls", label: "STARTTLS" }]} /></Grid.Col>
            <Grid.Col span={9}><TextInput label="Incoming server (IMAP), for replies" value={form.imap_host ?? ""} onChange={(e) => set("imap_host", e.currentTarget.value)} /></Grid.Col>
            <Grid.Col span={3}><NumberInput label="Port" value={form.imap_port ?? 993} onChange={(v) => set("imap_port", Number(v) || 993)} /></Grid.Col>
          </Grid>
          {save.error && <Alert color="red" py={6}>{errorMessage(save.error)}</Alert>}
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setEditing(false)}>Cancel</Button>
            <Button loading={save.isPending} onClick={() => save.mutate()}>Save and test</Button>
          </Group>
        </Stack>
      )}
    </Card>
  );
}
