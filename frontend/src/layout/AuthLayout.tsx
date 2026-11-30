import { Box, Center, Group, Paper, Stack, Text, ThemeIcon, Title } from "@mantine/core";
import { IconBriefcase2 } from "@tabler/icons-react";
import type { ReactNode } from "react";

export function Brand({ size = "md" }: { size?: "sm" | "md" }) {
  return (
    <Group gap="xs" wrap="nowrap">
      <ThemeIcon size={size === "sm" ? 30 : 38} radius="md" variant="filled">
        <IconBriefcase2 size={size === "sm" ? 18 : 22} />
      </ThemeIcon>
      <Box>
        <Text fw={700} size={size === "sm" ? "md" : "lg"} lh={1.1}>
          LeadIC Recruit
        </Text>
        {size === "md" && (
          <Text size="xs" c="dimmed" lh={1.1}>
            LeadIC Design Pvt. Ltd.
          </Text>
        )}
      </Box>
    </Group>
  );
}

export function AuthLayout({ title, subtitle, children }: { title: string; subtitle?: string; children: ReactNode }) {
  return (
    <Center mih="100vh" bg="var(--mantine-color-gray-0)" p="md">
      <Stack w="100%" maw={420} gap="lg">
        <Center>
          <Brand />
        </Center>
        <Paper withBorder shadow="sm" p="xl" radius="lg">
          <Stack gap="xs" mb="lg">
            <Title order={2} size="h3">
              {title}
            </Title>
            {subtitle && (
              <Text c="dimmed" size="sm">
                {subtitle}
              </Text>
            )}
          </Stack>
          {children}
        </Paper>
        <Text size="xs" c="dimmed" ta="center">
          Internal system. Access is monitored and recorded.
        </Text>
      </Stack>
    </Center>
  );
}
