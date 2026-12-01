import { Box, Card, Group, Progress, Stack, Text, Tooltip } from "@mantine/core";

/**
 * Small, dependency-free charts for dashboards. Each is a single series in one hue (no legend:
 * the card title names it), every mark has a hover value, and the numbers are also printed as
 * text so nothing depends on colour alone.
 */

export function StatTile({ label, value, hint }: { label: string; value: number | string; hint?: string }) {
  return (
    <Card withBorder padding="md">
      <Text size="xs" c="dimmed" tt="uppercase" fw={600}>{label}</Text>
      <Text fz={28} fw={600} lh={1.2} mt={4} style={{ fontVariantNumeric: "tabular-nums" }}>{value}</Text>
      {hint && <Text size="xs" c="dimmed" mt={2}>{hint}</Text>}
    </Card>
  );
}

const MONTH = new Intl.DateTimeFormat("en-IN", { month: "short" });
const MONTH_YEAR = new Intl.DateTimeFormat("en-IN", { month: "long", year: "numeric" });

/** Vertical bars, one per month, with the value on hover and the latest value labelled. */
export function MonthBars({ data, unit, height = 120 }: { data: { month: string; count: number }[]; unit: string; height?: number }) {
  const max = Math.max(1, ...data.map((d) => d.count));
  return (
    <Box role="img" aria-label={`${unit} per month: ${data.map((d) => `${MONTH_YEAR.format(new Date(d.month))} ${d.count}`).join(", ")}`}>
      <Group gap={2} align="flex-end" h={height} wrap="nowrap" style={{ borderBottom: "1px solid var(--mantine-color-gray-3)" }}>
        {data.map((d, i) => (
          <Tooltip key={d.month} label={`${MONTH_YEAR.format(new Date(d.month))}: ${d.count} ${unit}`} withArrow>
            <Box style={{ flex: 1, height: "100%", display: "flex", flexDirection: "column", justifyContent: "flex-end", cursor: "default" }}>
              {i === data.length - 1 && <Text size="xs" ta="center" fw={600}>{d.count}</Text>}
              <Box h={`${(d.count / max) * (height - 18)}px`} mih={d.count ? 2 : 0} bg="var(--mantine-primary-color-filled)"
                style={{ borderRadius: "4px 4px 0 0" }} />
            </Box>
          </Tooltip>
        ))}
      </Group>
      <Group gap={2} wrap="nowrap" mt={4}>
        {data.map((d, i) => (
          <Text key={d.month} size="10px" c="dimmed" ta="center" style={{ flex: 1 }}>{i % 2 === data.length % 2 ? MONTH.format(new Date(d.month)) : ""}</Text>
        ))}
      </Group>
    </Box>
  );
}

/** Horizontal bars for steps of the hiring funnel; each bar shows its count. */
export function FunnelBars({ steps }: { steps: { label: string; value: number }[] }) {
  const max = Math.max(1, ...steps.map((s) => s.value));
  return (
    <Stack gap={6}>
      {steps.map((s) => (
        <Group key={s.label} gap="sm" wrap="nowrap">
          <Text size="sm" w={150} style={{ flexShrink: 0 }}>{s.label}</Text>
          <Tooltip label={`${s.label}: ${s.value}`} withArrow>
            <Box style={{ flex: 1 }}>
              <Box h={14} w={`${Math.max(s.value ? 1 : 0, (s.value / max) * 100)}%`} bg="var(--mantine-primary-color-filled)"
                style={{ borderRadius: "0 4px 4px 0" }} />
            </Box>
          </Tooltip>
          <Text size="sm" w={40} ta="right" fw={500} style={{ fontVariantNumeric: "tabular-nums" }}>{s.value}</Text>
        </Group>
      ))}
    </Stack>
  );
}

/** Progress towards a target, with the numbers written out. */
export function TargetBar({ label, done, target }: { label: string; done: number; target: number }) {
  const pct = target ? Math.min(100, Math.round((done / target) * 100)) : 0;
  return (
    <Stack gap={4}>
      <Group justify="space-between">
        <Text size="sm">{label}</Text>
        <Text size="sm" fw={500} style={{ fontVariantNumeric: "tabular-nums" }}>{done} / {target || "—"}</Text>
      </Group>
      <Progress value={pct} color={target && done >= target ? "teal" : undefined} aria-label={`${label}: ${done} of ${target}`} />
    </Stack>
  );
}
