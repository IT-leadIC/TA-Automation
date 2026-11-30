import { Alert, Anchor, Button, Center, PinInput, Stack, Text, TextInput } from "@mantine/core";
import { IconAlertCircle } from "@tabler/icons-react";
import { useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router";
import { api, type Schemas } from "../../api/client";
import { FullPageLoader } from "../../auth/guards";
import { ME_KEY, useMe, useSignOut } from "../../auth/session";
import { errorMessage } from "../../components/ErrorState";
import { AuthLayout } from "../../layout/AuthLayout";

export function VerifyMfaPage() {
  const { data: me, isPending } = useMe();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const signOut = useSignOut();
  const [useRecovery, setUseRecovery] = useState(false);
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (isPending) return <FullPageLoader />;
  if (!me) return <Navigate to="/login" replace />;
  if (me.stage !== "mfa_pending") return <Navigate to="/" replace />;

  const from = (location.state as { from?: string } | null)?.from ?? "/";

  async function verify(value: string) {
    setBusy(true);
    setError(null);
    try {
      const body = useRecovery ? { recovery_code: value } : { code: value };
      await api<Schemas["StageOut"]>("POST", "/auth/mfa/verify", body);
      await qc.invalidateQueries({ queryKey: ME_KEY });
      navigate(from, { replace: true });
    } catch (err) {
      setError(errorMessage(err));
      setCode("");
      await qc.invalidateQueries({ queryKey: ME_KEY }); // the session may have ended after too many tries
    } finally {
      setBusy(false);
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    void verify(code);
  }

  return (
    <AuthLayout
      title="Two-step verification"
      subtitle={useRecovery ? "Enter one of your saved recovery codes." : "Enter the 6-digit code from your authenticator app."}
    >
      <form onSubmit={submit}>
        <Stack>
          {error && (
            <Alert color="red" icon={<IconAlertCircle size={18} />} role="alert">
              {error}
            </Alert>
          )}
          {useRecovery ? (
            <TextInput label="Recovery code" placeholder="XXXXX-XXXXX" value={code} autoComplete="off"
              onChange={(e) => setCode(e.currentTarget.value)} autoFocus />
          ) : (
            <Center>
              <PinInput length={6} type="number" oneTimeCode autoFocus value={code} onChange={setCode}
                onComplete={(v) => void verify(v)} aria-label="Verification code" disabled={busy} />
            </Center>
          )}
          <Button type="submit" loading={busy} disabled={useRecovery ? code.length < 10 : code.length !== 6} fullWidth>
            Verify
          </Button>
          <Text size="sm" ta="center">
            <Anchor component="button" type="button" onClick={() => { setUseRecovery(!useRecovery); setCode(""); setError(null); }}>
              {useRecovery ? "Use authenticator app instead" : "Lost your phone? Use a recovery code"}
            </Anchor>
          </Text>
          <Text size="sm" ta="center">
            <Anchor component="button" type="button" c="dimmed"
              onClick={async () => { await signOut(); navigate("/login", { replace: true }); }}>
              Cancel and sign out
            </Anchor>
          </Text>
        </Stack>
      </form>
    </AuthLayout>
  );
}
