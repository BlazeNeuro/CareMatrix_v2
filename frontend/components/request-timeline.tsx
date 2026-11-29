import { BellRingIcon } from "@solar-icons/react/linear/bell-ring";
import { CheckCircleIcon } from "@solar-icons/react/linear/check-circle";
import { ClockCircleIcon } from "@solar-icons/react/linear/clock-circle";
import { CloseCircleIcon } from "@solar-icons/react/linear/close-circle";
import { LockIcon } from "@solar-icons/react/linear/lock";
import { MaximizeIcon } from "@solar-icons/react/linear/maximize";
import { Radar2Icon } from "@solar-icons/react/linear/radar-2";
import type { Icon as SolarIcon } from "@solar-icons/react/lib/types";

import type { AuditEvent } from "@/lib/api/client";

const EVENT_CONFIG: Record<
  string,
  { label: string; colorClass: string; Icon: SolarIcon }
> = {
  raised: {
    label: "Request Raised",
    colorClass: "bg-blue-100 text-blue-700 border-blue-300",
    Icon: Radar2Icon,
  },
  notified: {
    label: "Hospitals Notified",
    colorClass: "bg-amber-100 text-amber-700 border-amber-300",
    Icon: BellRingIcon,
  },
  radius_expanded: {
    label: "Radius Expanded",
    colorClass: "bg-purple-100 text-purple-700 border-purple-300",
    Icon: MaximizeIcon,
  },
  accepted: {
    label: "Accepted",
    colorClass: "bg-emerald-100 text-emerald-700 border-emerald-300",
    Icon: CheckCircleIcon,
  },
  declined: {
    label: "Declined",
    colorClass: "bg-zinc-100 text-zinc-700 border-zinc-300",
    Icon: CloseCircleIcon,
  },
  expired: {
    label: "Expired at Max Radius",
    colorClass: "bg-red-100 text-red-700 border-red-300",
    Icon: ClockCircleIcon,
  },
  closed: {
    label: "Closed by Requester",
    colorClass: "bg-slate-100 text-slate-700 border-slate-300",
    Icon: LockIcon,
  },
};

function describeEventPayload(event: AuditEvent): string {
  const payload = event.payload_json ?? {};
  switch (event.event_type) {
    case "raised":
      return `Starting broadcast radius: ${payload.starting_radius_km ?? "?"} km (${payload.urgency ?? ""} urgency)`;
    case "notified":
      return `Notified ${payload.notified_count ?? 0} new verified hospital(s) in ${payload.radius_km ?? "?"} km ring`;
    case "radius_expanded":
      return `Expanded search radius from ${payload.from_radius_km ?? "?"} km to ${payload.to_radius_km ?? "?"} km`;
    case "accepted":
      return `Hospital accepted with ETA ${payload.eta_minutes ?? "?"} minutes`;
    case "declined":
      return payload.note
        ? `Hospital declined: "${String(payload.note)}"`
        : "Hospital declined request";
    case "expired":
      return `No hospital accepted up to ${payload.final_radius_km ?? 100} km`;
    case "closed":
      return "Request closed by originating hospital";
    default:
      return JSON.stringify(payload);
  }
}

export function RequestTimeline({ events }: { events: AuditEvent[] }) {
  if (events.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        No audit events recorded yet.
      </p>
    );
  }

  return (
    <ol className="relative space-y-5 border-l-2 border-border pl-6 ml-3">
      {events.map((event) => {
        const cfg = EVENT_CONFIG[event.event_type] ?? {
          label: event.event_type,
          colorClass: "bg-slate-100 text-slate-700 border-slate-300",
          Icon: Radar2Icon,
        };
        const Icon = cfg.Icon;
        return (
          <li key={event.id} className="relative">
            <span
              className={`absolute -left-[37px] flex h-7 w-7 items-center justify-center rounded-full border ${cfg.colorClass}`}
            >
              <Icon className="h-3.5 w-3.5" />
            </span>
            <div className="flex flex-col gap-0.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-sm font-semibold">{cfg.label}</span>
                <time className="text-xs text-muted-foreground">
                  {new Date(event.created_at).toLocaleString()}
                </time>
              </div>
              <p className="text-sm text-muted-foreground">
                {describeEventPayload(event)}
              </p>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
