import { Alert, Badge, Button, Card, Group, PasswordInput, SimpleGrid, Stack, Text, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconAlertCircle, IconInfoCircle } from "@tabler/icons-react";
import { type FormEvent, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { ApiError, api } from "../api/client";
import { can, useMe, useRefreshMe } from "../auth/session";
import { errorMessage } from "../components/ErrorState";
import { NewPasswordFields, passwordsReady } from "../components/NewPasswordFields";
import { MailboxCard } from "./messages/MailboxCard";
import { PageHeader } from "../components/PageHeader";
import { roleLabel } from "../layout/AppLayout";

function ChangePasswordCard() {
  const refreshMe = useRefreshMe();
  const [current, setCurrent] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [problems, setProblems] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setProblems([]);
    try {
      await api("POST", "/auth/password/change", { current_password: current, new_password: password });
      setCurrent("");
      setPassword("");
      setConfirm("");
      notifications.show({ color: "teal", title: "Password changed", message: "Your other sessions were signed out." });
      await refreshMe();
    } catch (err) {
      if (err instanceof ApiError && err.code === "weak_password") setProblems(err.problems);
      else setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card withBorder padding="lg">
      <Title order={2} size="h4" mb="md">
        Change password
      </Title>
      <form onSubmit={submit}>
        <Stack>
          {error && (
            <Alert color="red" icon={<IconAlertCircle size={18} />} role="alert">
              {error}
            </Alert>
          )}
          <PasswordInput label="Current password" autoComplete="current-password" value={current}
            onChange={(e) => setCurrent(e.currentTarget.value)} required />
          <NewPasswordFields value={password} confirm={confirm} onChange={setPassword}
            onConfirmChange={setConfirm} problems={problems} />
          <Group>
            <Button type="submit" loading={busy} disabled={!current || !passwordsReady(password, confirm)}>
              Change password
            </Button>
          </Group>
        </Stack>
      </form>
    </Card>
  );
}

export function AccountPage() {
  const { data: me } = useMe();
  const [params] = useSearchParams();
  if (!me) return null;
  const forced = params.get("change-password") === "required" || me.must_change_password;

  return (
    <>
      <PageHeader title="My account" />
      {forced && (
        <Alert color="orange" icon={<IconInfoCircle size={18} />} mb="lg">
          Please choose a new password before continuing.
        </Alert>
      )}
      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="lg">
        <Stack gap="lg">
          <Card withBorder padding="lg">
            <Title order={2} size="h4" mb="md">
              Profile
            </Title>
            <Stack gap={6}>
              <Text>{me.full_name}</Text>
              <Text size="sm" c="dimmed">
                {me.email}
              </Text>
              <Text size="sm">{roleLabel(me.roles)}</Text>
              <Text size="xs" c="dimmed" mt="xs">
                Name, email and role are managed by an administrator.
              </Text>
            </Stack>
          </Card>
          <Card withBorder padding="lg">
            <Group justify="space-between" mb="xs">
              <Title order={2} size="h4">
                Two-step verification
              </Title>
              <Badge color={me.mfa_enabled ? "teal" : "gray"} variant="light">
                {me.mfa_enabled ? "On" : "Off"}
              </Badge>
            </Group>
            {me.mfa_enabled ? (
              <Text size="sm" c="dimmed">
                Lost your phone and your recovery codes? An administrator can reset two-step verification for you.
              </Text>
            ) : (
              <Stack gap="sm" align="flex-start">
                <Text size="sm" c="dimmed">
                  Protect your account with a code from your phone each time you sign in.
                </Text>
                <Button component={Link} to="/login/setup-mfa" variant="light">
                  Set up two-step verification
                </Button>
              </Stack>
            )}
          </Card>
        </Stack>
        <Stack gap="lg">
          <ChangePasswordCard />
          {can(me, "message.draft") && <MailboxCard email={me.email} name={me.full_name} />}
        </Stack>
      </SimpleGrid>
    </>
  );
}
