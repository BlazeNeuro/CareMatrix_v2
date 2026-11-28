"use client"

import * as React from "react"
import { Bar, BarChart, CartesianGrid, XAxis } from "recharts"

import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  ChartContainer,
  ChartTooltip,
  ChartTooltipContent,
  type ChartConfig,
} from "@/components/ui/chart"
import {
  ToggleGroup,
  ToggleGroupItem,
} from "@/components/ui/toggle-group"
import type { RequestSummary, ResourceType } from "@/lib/api/client"

const chartConfig = {
  critical: {
    label: "Critical",
    color: "#dc2626",
  },
  standard: {
    label: "Medium / Low",
    color: "#059669",
  },
} satisfies ChartConfig

const RESOURCE_LABELS: Record<ResourceType, string> = {
  medicine: "Medicine",
  blood: "Blood",
  bed: "ICU Bed",
  equipment: "Equipment",
}

export function ChartAreaInteractive({
  requests,
}: {
  requests: RequestSummary[]
}) {
  const [filterMode, setFilterMode] = React.useState<"all" | "critical">("all")

  const chartData = React.useMemo(() => {
    const types: ResourceType[] = ["medicine", "blood", "bed", "equipment"]
    return types.map((type) => {
      const matching = requests.filter((r) => r.resource_type === type)
      const critical = matching.filter((r) => r.urgency === "critical").length
      const standard =
        filterMode === "critical"
          ? 0
          : matching.filter((r) => r.urgency !== "critical").length
      return {
        category: RESOURCE_LABELS[type],
        critical,
        standard,
      }
    })
  }, [requests, filterMode])

  return (
    <Card className="@container/card">
      <CardHeader>
        <CardTitle>Emergency Demand by Resource Category</CardTitle>
        <CardDescription>
          Live breakdown of open requests across verified network hospitals
        </CardDescription>
        <CardAction>
          <ToggleGroup
            value={[filterMode]}
            onValueChange={(vals) => {
              const next = vals[vals.length - 1]
              if (next === "all" || next === "critical") {
                setFilterMode(next)
              }
            }}
            variant="outline"
          >
            <ToggleGroupItem value="all">All Urgencies</ToggleGroupItem>
            <ToggleGroupItem value="critical">Critical Only</ToggleGroupItem>
          </ToggleGroup>
        </CardAction>
      </CardHeader>
      <CardContent className="px-2 pt-2 sm:px-6">
        <ChartContainer
          config={chartConfig}
          className="aspect-auto h-[220px] w-full"
        >
          <BarChart data={chartData}>
            <CartesianGrid vertical={false} />
            <XAxis
              dataKey="category"
              tickLine={false}
              axisLine={false}
              tickMargin={8}
            />
            <ChartTooltip
              cursor={false}
              content={<ChartTooltipContent indicator="dashed" />}
            />
            <Bar
              dataKey="critical"
              stackId="a"
              fill="var(--color-critical)"
              radius={[0, 0, 4, 4]}
            />
            <Bar
              dataKey="standard"
              stackId="a"
              fill="var(--color-standard)"
              radius={[4, 4, 0, 0]}
            />
          </BarChart>
        </ChartContainer>
      </CardContent>
    </Card>
  )
}
