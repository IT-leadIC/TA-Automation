import { Button, Center, Stack, Text, ThemeIcon, Title } from "@mantine/core";
import { IconAlertTriangle } from "@tabler/icons-react";
import { ApiError } from "../api/client";

type Props = { title?: string; message?: string; error?: unknown; onRetry?: () => void };

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.userMessage;
  return "Something went wrong. Please try again.";
}

export function ErrorState({ title = "Something went wrong", message, error, onRetry }: Props) {
  const correlationId = error instanceof ApiError ? error.correlationId : undefined;
  return (
    <Center py="xl" mih={240}>
      <Stack align="center" gap="xs" maw={420} ta="center">
        <ThemeIcon variant="light" color="orange" size="xl" radius="xl">
          <IconAlertTriangle size={22} />
        </ThemeIcon>
        <Title order={3}>{title}</Title>
        <Text c="dimmed">{message ?? errorMessage(error)}</Text>
        {correlationId && (
          <Text size="xs" c="dimmed">
            Reference: {correlationId}
          </Text>
        )}
        {onRetry && (
          <Button variant="light" onClick={onRetry} mt="sm">
            Try again
          </Button>
        )}
      </Stack>
    </Center>
  );
}
