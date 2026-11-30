import { List, PasswordInput, Stack, Text } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { api, type Schemas } from "../api/client";

/** Policy hint shown next to every "choose a password" form. Server-side checks are authoritative. */
export function usePasswordPolicy() {
  return useQuery({
    queryKey: ["auth", "password-policy"],
    queryFn: () => api<Schemas["PasswordPolicyOut"]>("GET", "/auth/password-policy"),
    staleTime: Infinity,
  });
}

type Props = {
  value: string;
  confirm: string;
  onChange: (value: string) => void;
  onConfirmChange: (value: string) => void;
  problems: string[];
  label?: string;
};

export function NewPasswordFields({ value, confirm, onChange, onConfirmChange, problems, label = "New password" }: Props) {
  const { data: policy } = usePasswordPolicy();
  const min = policy?.min_length ?? 12;
  const mismatch = confirm.length > 0 && confirm !== value;
  return (
    <Stack gap="sm">
      <PasswordInput
        label={label}
        description={`At least ${min} characters. A short phrase of unrelated words works well.`}
        autoComplete="new-password"
        value={value}
        onChange={(e) => onChange(e.currentTarget.value)}
        required
      />
      <PasswordInput
        label="Repeat password"
        autoComplete="new-password"
        value={confirm}
        onChange={(e) => onConfirmChange(e.currentTarget.value)}
        error={mismatch ? "The passwords do not match." : undefined}
        required
      />
      {problems.length > 0 && (
        <Stack gap={4} role="alert">
          <Text size="sm" c="red" fw={500}>
            Choose a different password:
          </Text>
          <List size="sm" c="red">
            {problems.map((p) => (
              <List.Item key={p}>{p}</List.Item>
            ))}
          </List>
        </Stack>
      )}
    </Stack>
  );
}

export function passwordsReady(value: string, confirm: string): boolean {
  return value.length > 0 && value === confirm;
}
