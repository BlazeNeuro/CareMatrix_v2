"use client";

import { ArrowRightIcon } from "@solar-icons/react/linear/arrow-right";
import { MagnifierIcon } from "@solar-icons/react/linear/magnifier";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

import { AppShell } from "@/components/app-shell";
import {
  ResourceTypeBadge,
  StatusBadge,
  UrgencyBadge,
} from "@/components/request-badges";
import { Alert, Skeleton } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  fetchRequests,
  type RequestStatus,
  type RequestSummary,
  type RequestUrgency,
  type ResourceType,
} from "@/lib/api/client";
import { useHospitalWebSocket } from "@/hooks/use-hospital-websocket";
import { useHospitalSession } from "@/lib/hospital-session";

interface FilterOption {
  value: string;
  label: string;
}

const SCOPE_OPTIONS: FilterOption[] = [
  { value: "all", label: "All Hospitals" },
  { value: "mine", label: "Raised by My Hospital" },
  { value: "incoming", label: "Incoming from Others" },
];

const STATUS_OPTIONS: FilterOption[] = [
  { value: "all", label: "All Statuses" },
  { value: "open", label: "Open" },
  { value: "accepted", label: "Accepted" },
  { value: "closed", label: "Closed" },
  { value: "expired", label: "Expired" },
];

const URGENCY_OPTIONS: FilterOption[] = [
  { value: "all", label: "All Urgencies" },
  { value: "critical", label: "Critical" },
  { value: "medium", label: "Medium" },
  { value: "low", label: "Low" },
];

const RESOURCE_OPTIONS: FilterOption[] = [
  { value: "all", label: "All Resource Types" },
  { value: "medicine", label: "Medicine" },
  { value: "blood", label: "Blood" },
  { value: "bed", label: "ICU / Bed" },
  { value: "equipment", label: "Equipment" },
];

function HistoryFilterSelect({
  ariaLabel,
  value,
  options,
  onChange,
}: {
  ariaLabel: string;
  value: string;
  options: FilterOption[];
  onChange: (value: string) => void;
}) {
  return (
    <Select
      value={value}
      onValueChange={(next) => {
        if (next) {
          onChange(next);
        }
      }}
      items={options}
    >
      <SelectTrigger aria-label={ariaLabel} className="w-full">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {options.map((opt) => (
          <SelectItem key={opt.value} value={opt.value}>
            {opt.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

export default function HistoryPage() {
  const { activeHospital, accessToken } = useHospitalSession();

  const [requests, setRequests] = useState<RequestSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [scope, setScope] = useState<"all" | "mine" | "incoming">("all");
  const [statusFilter, setStatusFilter] = useState<"" | RequestStatus>("");
  const [urgencyFilter, setUrgencyFilter] = useState<"" | RequestUrgency>("");
  const [resourceFilter, setResourceFilter] = useState<"" | ResourceType>("");
  const [searchQuery, setSearchQuery] = useState("");

  const fetchHistoryData = useCallback(async () => {
    try {
      const data = await fetchRequests({
        status: statusFilter || undefined,
        urgency: urgencyFilter || undefined,
        resource_type: resourceFilter || undefined,
        hospital_id:
          scope === "mine" && activeHospital ? activeHospital.id : undefined,
        exclude_hospital_id:
          scope === "incoming" && activeHospital
            ? activeHospital.id
            : undefined,
        for_hospital_id: activeHospital?.id,
        limit: 100,
      });
      setRequests(data);
      setError(null);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load request history"
      );
    } finally {
      setLoading(false);
    }
  }, [activeHospital, resourceFilter, scope, statusFilter, urgencyFilter]);

  useEffect(() => {
    let active = true;
    async function load() {
      if (active) {
        await fetchHistoryData();
      }
    }
    void load();
    return () => {
      active = false;
    };
  }, [fetchHistoryData]);

  const handleLiveMessage = useCallback(() => {
    void fetchHistoryData();
  }, [fetchHistoryData]);

  const wsStatus = useHospitalWebSocket({
    hospitalId: activeHospital?.id,
    accessToken,
    onMessage: handleLiveMessage,
    onReconnect: handleLiveMessage,
  });

  const filteredRequests = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) {
      return requests;
    }
    return requests.filter(
      (r) =>
        r.resource_name.toLowerCase().includes(q) ||
        r.hospital_name.toLowerCase().includes(q)
    );
  }, [requests, searchQuery]);

  return (
    <AppShell wsStatus={accessToken ? wsStatus : undefined}>
      <div className="space-y-6">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Request History</h1>
          <p className="text-sm text-muted-foreground">
            Filterable log of past and active inter-hospital resource requests.
          </p>
        </div>

        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-sm font-medium">Filters</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <div className="relative">
              <MagnifierIcon className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
              <Input
                aria-label="Search requests"
                placeholder="Search drug or hospital..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="pl-8"
              />
            </div>

            <HistoryFilterSelect
              ariaLabel="Scope filter"
              value={scope}
              options={SCOPE_OPTIONS}
              onChange={(val) => {
                setLoading(true);
                setScope(val as "all" | "mine" | "incoming");
              }}
            />

            <HistoryFilterSelect
              ariaLabel="Status filter"
              value={statusFilter || "all"}
              options={STATUS_OPTIONS}
              onChange={(val) => {
                setLoading(true);
                setStatusFilter(val === "all" ? "" : (val as RequestStatus));
              }}
            />

            <HistoryFilterSelect
              ariaLabel="Urgency filter"
              value={urgencyFilter || "all"}
              options={URGENCY_OPTIONS}
              onChange={(val) => {
                setLoading(true);
                setUrgencyFilter(val === "all" ? "" : (val as RequestUrgency));
              }}
            />

            <HistoryFilterSelect
              ariaLabel="Resource type filter"
              value={resourceFilter || "all"}
              options={RESOURCE_OPTIONS}
              onChange={(val) => {
                setLoading(true);
                setResourceFilter(val === "all" ? "" : (val as ResourceType));
              }}
            />
          </CardContent>
        </Card>

        {error && (
          <Alert variant="destructive" className="justify-between">
            <span>{error}</span>
            <Button
              type="button"
              size="xs"
              variant="outline"
              onClick={() => {
                setLoading(true);
                void fetchHistoryData();
              }}
            >
              Retry
            </Button>
          </Alert>
        )}

        {loading ? (
          <div className="space-y-3">
            {[1, 2, 3].map((idx) => (
              <Skeleton key={idx} className="h-20 w-full" />
            ))}
          </div>
        ) : filteredRequests.length === 0 ? (
          <Card>
            <CardContent className="py-10 text-center text-sm text-muted-foreground">
              No requests match the selected filters.
            </CardContent>
          </Card>
        ) : (
          <div className="space-y-3">
            {filteredRequests.map((req) => (
              <Card key={req.id}>
                <CardContent className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <UrgencyBadge urgency={req.urgency} />
                      <ResourceTypeBadge type={req.resource_type} />
                      <StatusBadge status={req.status} />
                    </div>
                    <p className="font-semibold">
                      {req.quantity}x {req.resource_name}
                    </p>
                    <p className="text-xs text-muted-foreground">
                      {req.hospital_name} &middot; Radius {req.current_radius_km}{" "}
                      km &middot; {req.response_count} response(s) &middot;{" "}
                      {new Date(req.created_at).toLocaleString()}
                    </p>
                  </div>

                  <Link href={`/requests/${req.id}`}>
                    <Button type="button" size="sm" variant="outline">
                      View Timeline
                      <ArrowRightIcon className="h-3.5 w-3.5" />
                    </Button>
                  </Link>
                </CardContent>
              </Card>
            ))}
          </div>
        )}
      </div>
    </AppShell>
  );
}
