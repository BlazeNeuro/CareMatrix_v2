import { Badge } from "@/components/ui/badge";
import type {
  RequestStatus,
  RequestUrgency,
  ResourceType,
} from "@/lib/api/client";

export function UrgencyBadge({ urgency }: { urgency: RequestUrgency }) {
  const label = urgency.toUpperCase();
  return (
    <Badge
      variant={
        urgency === "critical"
          ? "critical"
          : urgency === "medium"
            ? "medium"
            : "low"
      }
      className={urgency === "critical" ? "animate-pulse" : undefined}
    >
      {label}
    </Badge>
  );
}

export function StatusBadge({ status }: { status: RequestStatus }) {
  const variant =
    status === "accepted"
      ? "success"
      : status === "open"
        ? "medium"
        : status === "expired"
          ? "critical"
          : "muted";
  return <Badge variant={variant}>{status.toUpperCase()}</Badge>;
}

export function ResourceTypeBadge({ type }: { type: ResourceType }) {
  const labels: Record<ResourceType, string> = {
    medicine: "Medicine",
    bed: "ICU / Bed",
    blood: "Blood",
    equipment: "Equipment",
  };
  return <Badge variant="outline">{labels[type]}</Badge>;
}
