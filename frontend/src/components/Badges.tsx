import { Badge, Text, Tooltip } from "@mantine/core";
import { daysUntil, formatDate, PRIORITY, STATUS } from "../lib/labels";

export function StatusBadge({ status }: { status: string }) {
  const s = STATUS[status] ?? { label: status, color: "gray" };
  return (
    <Badge color={s.color} variant="light">
      {s.label}
    </Badge>
  );
}

export function PriorityBadge({ priority }: { priority: string }) {
  const p = PRIORITY[priority] ?? { label: priority, color: "gray" };
  return (
    <Badge color={p.color} variant="dot">
      {p.label}
    </Badge>
  );
}

/** Deadline with urgency colour: red when overdue, orange within a week. */
export function Deadline({ date, live }: { date: string | null | undefined; live: boolean }) {
  if (!date) return <Text size="sm" c="dimmed">—</Text>;
  const days = daysUntil(date);
  const color = !live || days === null ? undefined : days < 0 ? "red" : days <= 7 ? "orange" : undefined;
  const hint = days === null ? "" : days < 0 ? `${-days} days overdue` : days === 0 ? "Due today" : `${days} days left`;
  return (
    <Tooltip label={hint} disabled={!live}>
      <Text size="sm" c={color} fw={color ? 600 : undefined}>
        {formatDate(date)}
      </Text>
    </Tooltip>
  );
}
