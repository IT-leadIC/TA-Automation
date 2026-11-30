import { Alert, Anchor, Button, Stack } from "@mantine/core";
import { IconAlertCircle, IconCircleCheck } from "@tabler/icons-react";
import { type FormEvent, useState } from "react";
import { Link } from "react-router";
import { ApiError, api } from "../../api/client";
import { errorMessage } from "../../components/ErrorState";
import { NewPasswordFields, passwordsReady } from "../../components/NewPasswordFields";
import { AuthLayout } from "../../layout/AuthLayout";

/**
 * Invitation and reset links look like /set-password#token=...  The token is in the URL
 * fragment, so it is never sent to the server in a request line or logged by a proxy.
 * It is read once and removed from the address bar and browser history.
 */
export function readAndClearToken(): string {
  const params = new URLSearchParams(window.location.hash.slice(1));
  const token = params.get("token") ?? "";
  if (window.location.hash) {
    window.history.replaceState(null, "", window.location.pathname);
  }
  return token;
}

export function SetPasswordPage() {
  const [token] = useState(readAndClearToken);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [problems, setProblems] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setProblems([]);
    try {
      await api("POST", "/auth/password/reset", { token, new_password: password });
      setDone(true);
    } catch (err) {
      if (err instanceof ApiError && err.code === "weak_password") setProblems(err.problems);
      else setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  if (!token) {
    return (
      <AuthLayout title="Link not valid">
        <Stack>
          <Alert color="orange" icon={<IconAlertCircle size={18} />}>
            This page needs the link from your email. Open the latest email again, or request a new link.
          </Alert>
          <Anchor component={Link} to="/forgot-password" size="sm">
            Request a new link
          </Anchor>
        </Stack>
      </AuthLayout>
    );
  }

  if (done) {
    return (
      <AuthLayout title="Password saved">
        <Stack>
          <Alert color="teal" icon={<IconCircleCheck size={18} />}>
            Your password is set. For your security, you have been signed out everywhere.
          </Alert>
          <Button component={Link} to="/login" fullWidth>
            Sign in
          </Button>
        </Stack>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout title="Choose your password">
      <form onSubmit={submit}>
        <Stack>
          {error && (
            <Alert color="red" icon={<IconAlertCircle size={18} />} role="alert">
              {error}
            </Alert>
          )}
          <NewPasswordFields value={password} confirm={confirm} onChange={setPassword}
            onConfirmChange={setConfirm} problems={problems} />
          <Button type="submit" loading={busy} disabled={!passwordsReady(password, confirm)} fullWidth>
            Save password
          </Button>
        </Stack>
      </form>
    </AuthLayout>
  );
}
