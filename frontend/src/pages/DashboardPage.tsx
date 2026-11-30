import { Badge, Button, Card, Group, SimpleGrid, Stack, Text, ThemeIcon, Title } from "@mantine/core";
import { IconShieldCheck, IconShieldExclamation, IconUserCircle } from "@tabler/icons-react";
import { Link } from "react-router";
import { useMe } from "../auth/session";
import { PageHeader } from "../components/PageHeader";
import { roleLabel } from "../layout/AppLayout";

function greeting(): string {
  const hour = new Date().getHours();
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}

export function DashboardPage() {
  const { data: me } = useMe();
  if (!me) return null;
  const firstName = me.full_name.split(" ")[0];

  return (
    <>
      <PageHeader title={`${greeting()}, ${firstName}`} description="Your recruitment workspace." />
      <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
        <Card withBorder padding="lg">
          <Group gap="sm" mb="sm">
            <ThemeIcon variant="light" size="lg">
              <IconUserCircle size={20} />
            </ThemeIcon>
            <Title order={3} size="h5">
              Your access
            </Title>
          </Group>
          <Text size="sm">{roleLabel(me.roles)}</Text>
          <Text size="xs" c="dimmed" mt={4}>
            {me.permissions.length} permissions. Ask an administrator if you need more access.
          </Text>
        </Card>

        <Card withBorder padding="lg">
          <Group gap="sm" mb="sm">
            <ThemeIcon variant="light" size="lg" color={me.mfa_enabled ? "teal" : "orange"}>
              {me.mfa_enabled ? <IconShieldCheck size={20} /> : <IconShieldExclamation size={20} />}
            </ThemeIcon>
            <Title order={3} size="h5">
              Account security
            </Title>
          </Group>
          <Stack gap={6} align="flex-start">
            <Badge color={me.mfa_enabled ? "teal" : "orange"} variant="light">
              Two-step verification {me.mfa_enabled ? "on" : "off"}
            </Badge>
            {!me.mfa_enabled && (
              <Button component={Link} to="/account" size="compact-sm" variant="light">
                Turn it on
              </Button>
            )}
          </Stack>
        </Card>
      </SimpleGrid>
    </>
  );
}
