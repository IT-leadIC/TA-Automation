import { Box, Center, Group, Paper, Stack, Text, Title } from "@mantine/core";
import type { ReactNode } from "react";

/** The LeadIC Design logo with the product name. */
export function Brand({ size = "md" }: { size?: "sm" | "md" }) {
  const h = size === "sm" ? 34 : 56;
  return (
    <Group gap={size === "sm" ? 10 : 14} wrap="nowrap" align="center">
      <img src="/leadic-logo.png" alt="LeadIC Design" height={h} width={Math.round(h * 2.19)} style={{ display: "block" }} />
      <Box style={{ borderLeft: "1px solid var(--mantine-color-gray-3)", paddingLeft: size === "sm" ? 10 : 14 }}>
        <Text fw={700} size={size === "sm" ? "md" : "xl"} lh={1.1} c="charcoal.7">Recruit</Text>
        {size === "md" && <Text size="xs" c="dimmed" lh={1.2}>Talent acquisition portal</Text>}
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
