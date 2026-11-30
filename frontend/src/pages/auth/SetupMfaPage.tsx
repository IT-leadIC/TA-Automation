import {
  Alert, Button, Center, Checkbox, Code, CopyButton, Group, Image, List, PinInput, SimpleGrid, Stack, Text,
} from "@mantine/core";
import { IconAlertCircle, IconCheck, IconCopy, IconDownload } from "@tabler/icons-react";
import { useQueryClient } from "@tanstack/react-query";
import QRCode from "qrcode";
import { useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router";
import { api, type Schemas } from "../../api/client";
import { FullPageLoader } from "../../auth/guards";
import { ME_KEY, useMe } from "../../auth/session";
import { errorMessage } from "../../components/ErrorState";
import { AuthLayout } from "../../layout/AuthLayout";

type Step = "intro" | "scan" | "codes";

/** Download recovery codes as a text file (generated in the browser; never sent anywhere). */
function downloadCodes(codes: string[], email: string) {
  const text = `LeadIC Recruit recovery codes for ${email}\nEach code works once.\n\n${codes.join("\n")}\n`;
  const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: "leadic-recruit-recovery-codes.txt" });
  a.click();
  URL.revokeObjectURL(url);
}

export function SetupMfaPage() {
  const { data: me, isPending } = useMe();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const [step, setStep] = useState<Step>("intro");
  const [secret, setSecret] = useState("");
  const [qr, setQr] = useState("");
  const [code, setCode] = useState("");
  const [codes, setCodes] = useState<string[]>([]);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (isPending) return <FullPageLoader />;
  if (!me) return <Navigate to="/login" replace />;
  // Allowed during first sign-in (mfa_enrol) or voluntarily from an active session; the server
  // refuses if MFA is already on. A session waiting for its MFA code must verify, not enrol.
  if (me.stage === "mfa_pending") return <Navigate to="/login/verify" replace />;

  // Started by a button (not on page load) so a page refresh never silently replaces the secret.
  async function begin() {
    setBusy(true);
    setError(null);
    try {
      const res = await api<Schemas["MfaEnrolStartOut"]>("POST", "/auth/mfa/enrol/start");
      setSecret(res.secret);
      setQr(await QRCode.toDataURL(res.otpauth_uri, { margin: 1, width: 200 }));
      setStep("scan");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function confirm(value: string) {
    setBusy(true);
    setError(null);
    try {
      const res = await api<Schemas["MfaEnrolConfirmOut"]>("POST", "/auth/mfa/enrol/confirm", { code: value });
      setCodes(res.recovery_codes);
      setStep("codes");
    } catch (err) {
      setError(errorMessage(err));
      setCode("");
    } finally {
      setBusy(false);
    }
  }

  async function finish() {
    await qc.invalidateQueries({ queryKey: ME_KEY });
    navigate((location.state as { from?: string } | null)?.from ?? "/", { replace: true });
  }

  const alert = error && (
    <Alert color="red" icon={<IconAlertCircle size={18} />} role="alert">
      {error}
    </Alert>
  );

  if (step === "intro") {
    return (
      <AuthLayout title="Set up two-step verification" subtitle="Your role requires a second step when you sign in.">
        <Stack>
          {alert}
          <List size="sm" spacing="xs" type="ordered">
            <List.Item>Install an authenticator app on your phone (Microsoft Authenticator or Google Authenticator).</List.Item>
            <List.Item>Scan the code shown on the next screen.</List.Item>
            <List.Item>Enter the 6-digit code the app shows, then save your recovery codes.</List.Item>
          </List>
          <Button onClick={() => void begin()} loading={busy} fullWidth>
            Continue
          </Button>
        </Stack>
      </AuthLayout>
    );
  }

  if (step === "scan") {
    return (
      <AuthLayout title="Scan this code" subtitle="Open your authenticator app and add an account.">
        <Stack>
          {alert}
          <Center>{qr && <Image src={qr} alt="QR code for your authenticator app" w={200} h={200} />}</Center>
          <Text size="xs" c="dimmed" ta="center">
            Cannot scan? Enter this key manually:
          </Text>
          <Group justify="center" gap="xs">
            <Code style={{ letterSpacing: 1 }}>{secret.match(/.{1,4}/g)?.join(" ")}</Code>
            <CopyButton value={secret}>
              {({ copied, copy }) => (
                <Button size="compact-xs" variant="subtle" onClick={copy} leftSection={copied ? <IconCheck size={14} /> : <IconCopy size={14} />}>
                  {copied ? "Copied" : "Copy"}
                </Button>
              )}
            </CopyButton>
          </Group>
          <Text size="sm" fw={500} ta="center" mt="sm">
            Enter the 6-digit code from the app
          </Text>
          <Center>
            <PinInput length={6} type="number" oneTimeCode value={code} onChange={setCode}
              onComplete={(v) => void confirm(v)} disabled={busy} aria-label="Verification code" />
          </Center>
          <Button onClick={() => void confirm(code)} loading={busy} disabled={code.length !== 6} fullWidth>
            Verify and turn on
          </Button>
        </Stack>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout title="Save your recovery codes" subtitle="Use one if you lose your phone. Each code works once.">
      <Stack>
        <SimpleGrid cols={2} spacing="xs">
          {codes.map((c) => (
            <Code key={c} block ta="center" fz="sm">
              {c}
            </Code>
          ))}
        </SimpleGrid>
        <Group grow>
          <CopyButton value={codes.join("\n")}>
            {({ copied, copy }) => (
              <Button variant="default" onClick={copy} leftSection={copied ? <IconCheck size={16} /> : <IconCopy size={16} />}>
                {copied ? "Copied" : "Copy"}
              </Button>
            )}
          </CopyButton>
          <Button variant="default" leftSection={<IconDownload size={16} />} onClick={() => downloadCodes(codes, me.email)}>
            Download
          </Button>
        </Group>
        <Checkbox
          label="I have stored these codes somewhere safe"
          checked={saved}
          onChange={(e) => setSaved(e.currentTarget.checked)}
        />
        <Button onClick={() => void finish()} disabled={!saved} fullWidth>
          Finish
        </Button>
      </Stack>
    </AuthLayout>
  );
}
