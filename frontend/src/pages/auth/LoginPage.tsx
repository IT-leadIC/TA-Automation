import { Alert, Anchor, Button, PasswordInput, Stack, TextInput } from "@mantine/core";
import { IconAlertCircle } from "@tabler/icons-react";
import { useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router";
import { api, type Schemas } from "../../api/client";
import { FullPageLoader } from "../../auth/guards";
import { ME_KEY, pathForStage, useMe } from "../../auth/session";
import { errorMessage } from "../../components/ErrorState";
import { AuthLayout } from "../../layout/AuthLayout";

export function LoginPage() {
  const { data: me, isPending } = useMe();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (isPending) return <FullPageLoader />;
  if (me) return <Navigate to={pathForStage(me) ?? "/"} replace />;

  const from = (location.state as { from?: string } | null)?.from ?? "/";

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { stage } = await api<Schemas["StageOut"]>("POST", "/auth/login", { email, password });
      await qc.invalidateQueries({ queryKey: ME_KEY });
      if (stage === "mfa_pending") navigate("/login/verify", { replace: true, state: { from } });
      else if (stage === "mfa_enrol") navigate("/login/setup-mfa", { replace: true, state: { from } });
      else navigate(from, { replace: true });
    } catch (err) {
      setError(errorMessage(err));
      setPassword("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthLayout title="Sign in" subtitle="Use your LeadIC work email.">
      <form onSubmit={submit} noValidate>
        <Stack>
          {error && (
            <Alert color="red" icon={<IconAlertCircle size={18} />} role="alert">
              {error}
            </Alert>
          )}
          <TextInput
            label="Work email"
            type="email"
            autoComplete="username"
            value={email}
            onChange={(e) => setEmail(e.currentTarget.value)}
            required
            autoFocus
          />
          <PasswordInput
            label="Password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.currentTarget.value)}
            required
          />
          <Button type="submit" loading={busy} disabled={!email || !password} fullWidth>
            Sign in
          </Button>
          <Anchor component={Link} to="/forgot-password" size="sm" ta="center">
            Forgot your password?
          </Anchor>
        </Stack>
      </form>
    </AuthLayout>
  );
}
