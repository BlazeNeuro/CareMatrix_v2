"use client"

import { DangerTriangleIcon } from "@solar-icons/react/linear/danger-triangle"
import { HospitalIcon } from "@solar-icons/react/linear/hospital"
import { MapPointIcon } from "@solar-icons/react/linear/map-point"
import { Pulse2Icon } from "@solar-icons/react/linear/pulse-2"

import { Badge } from "@/components/ui/badge"
import {
  Card,
  CardAction,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"

export interface MediLinkMetricsProps {
  incomingCount: number
  criticalCount: number
  nearestKm: number | null
  hospitalCount: number
  wsStatus: "connected" | "connecting" | "disconnected"
}

export function SectionCards({
  incomingCount,
  criticalCount,
  nearestKm,
  hospitalCount,
  wsStatus,
}: MediLinkMetricsProps) {
  return (
    <div className="grid grid-cols-1 gap-4 *:data-[slot=card]:bg-linear-to-t *:data-[slot=card]:from-primary/5 *:data-[slot=card]:to-card *:data-[slot=card]:shadow-xs @xl/main:grid-cols-2 @5xl/main:grid-cols-4 dark:*:data-[slot=card]:bg-card">
      <Card className="@container/card">
        <CardHeader>
          <CardDescription>Incoming Open Alerts</CardDescription>
          <CardTitle className="text-2xl font-semibold tabular-nums @[250px]/card:text-3xl">
            {incomingCount}
          </CardTitle>
          <CardAction>
            <Badge variant={incomingCount > 0 ? "medium" : "outline"}>
              <Pulse2Icon />
              {incomingCount > 0 ? "Active" : "Quiet"}
            </Badge>
          </CardAction>
        </CardHeader>
        <CardFooter className="flex-col items-start gap-1 text-sm">
          <div className="line-clamp-1 font-medium">
            Awaiting hospital response
          </div>
          <div className="text-muted-foreground">
            Progressive PostGIS ring broadcast
          </div>
        </CardFooter>
      </Card>

      <Card className="@container/card">
        <CardHeader>
          <CardDescription>Critical Emergencies</CardDescription>
          <CardTitle className="text-2xl font-semibold tabular-nums @[250px]/card:text-3xl">
            {criticalCount}
          </CardTitle>
          <CardAction>
            <Badge variant={criticalCount > 0 ? "critical" : "success"}>
              <DangerTriangleIcon />
              {criticalCount > 0 ? "Urgent" : "Clear"}
            </Badge>
          </CardAction>
        </CardHeader>
        <CardFooter className="flex-col items-start gap-1 text-sm">
          <div className="line-clamp-1 font-medium">
            {criticalCount > 0
              ? "10 km initial ring, 2 min escalation"
              : "No critical alerts active"}
          </div>
          <div className="text-muted-foreground">
            Real-time audio + banner alerts
          </div>
        </CardFooter>
      </Card>

      <Card className="@container/card">
        <CardHeader>
          <CardDescription>Nearest Alert Distance</CardDescription>
          <CardTitle className="text-2xl font-semibold tabular-nums @[250px]/card:text-3xl">
            {nearestKm !== null ? `${nearestKm} km` : "—"}
          </CardTitle>
          <CardAction>
            <Badge variant="outline">
              <MapPointIcon />
              WGS84
            </Badge>
          </CardAction>
        </CardHeader>
        <CardFooter className="flex-col items-start gap-1 text-sm">
          <div className="line-clamp-1 font-medium">
            Geodesic hospital distance
          </div>
          <div className="text-muted-foreground">
            Computed via PostGIS ST_Distance
          </div>
        </CardFooter>
      </Card>

      <Card className="@container/card">
        <CardHeader>
          <CardDescription>Verified Network Nodes</CardDescription>
          <CardTitle className="text-2xl font-semibold tabular-nums @[250px]/card:text-3xl">
            {hospitalCount}
          </CardTitle>
          <CardAction>
            <Badge
              variant={
                wsStatus === "connected"
                  ? "success"
                  : wsStatus === "connecting"
                    ? "medium"
                    : "muted"
              }
            >
              <HospitalIcon />
              {wsStatus === "connected"
                ? "Live"
                : wsStatus === "connecting"
                  ? "Sync"
                  : "Offline"}
            </Badge>
          </CardAction>
        </CardHeader>
        <CardFooter className="flex-col items-start gap-1 text-sm">
          <div className="line-clamp-1 font-medium">
            DPDP Act 2023 compliant nodes
          </div>
          <div className="text-muted-foreground">
            Zero patient PII pre-consent
          </div>
        </CardFooter>
      </Card>
    </div>
  )
}
