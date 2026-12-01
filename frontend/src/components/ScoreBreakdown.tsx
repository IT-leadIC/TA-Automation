import { Badge, Group, Progress, Stack, Text, Tooltip } from "@mantine/core";
import type { Schemas } from "../api/client";

type Score = Schemas["ScoreOut"];

export function scoreColor(overall: number): string {
  return overall >= 75 ? "teal" : overall >= 50 ? "yellow" : "gray";
}

export function ScoreBadge({ score }: { score: number }) {
  return (
    <Badge size="lg" variant="light" color={scoreColor(score)} w={64}>
      {Math.round(score)}
    </Badge>
  );
}

/** Every component of the deterministic score, its weight and why (ADR-007: explainable). */
export function ScoreBreakdown({ score }: { score: Score }) {
  return (
    <Stack gap={6}>
      {score.components.map((c) => (
        <div key={c.key}>
          <Group justify="space-between" gap="xs">
            <Text size="xs" fw={500} c={c.included ? undefined : "dimmed"}>
              {c.label} <Text span size="xs" c="dimmed">({c.weight}%)</Text>
            </Text>
            <Text size="xs" c="dimmed">{c.included ? c.detail : "Not scored: " + c.detail.toLowerCase()}</Text>
          </Group>
          <Progress value={c.included ? c.score * 100 : 0} size="sm" color={c.included ? scoreColor(c.score * 100) : "gray"} />
        </div>
      ))}
      {score.missing_mandatory.length > 0 && (
        <Text size="xs" c="red">Missing mandatory: {score.missing_mandatory.join(", ")}</Text>
      )}
      {score.short_on_years.length > 0 && (
        <Tooltip label="Present, but fewer years than the requirement asks for (or years not recorded)">
          <Text size="xs" c="orange">Check years: {score.short_on_years.join(", ")}</Text>
        </Tooltip>
      )}
    </Stack>
  );
}
