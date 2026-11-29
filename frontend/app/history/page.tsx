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
import { Input, Select } from "@/components/ui/input";
import {
  fetchRequests,
  type RequestStatus,
  type RequestSummary,
  type RequestUrgency,
  type ResourceType,
} from "@/lib/api/client";
import { useHospitalSession } from "@/lib/hospital-session";

export default function HistoryPage() {
  const { activeHospital } = useHospitalSession();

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
    <AppShell>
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

            <Select
              aria-label="Scope filter"
              value={scope}
              onChange={(e) => {
                setLoading(true);
                setScope(e.target.value as "all" | "mine" | "incoming");
              }}
            >
              <option value="all">All Hospitals</option>
              <option value="mine">Raised by My Hospital</option>
              <option value="incoming">Incoming from Others</option>
            </Select>

            <Select
              aria-label="Status filter"
              value={statusFilter}
              onChange={(e) => {
                setLoading(true);
                setStatusFilter(e.target.value as "" | RequestStatus);
              }}
            >
              <option value="">All Statuses</option>
              <option value="open">Open</option>
              <option value="accepted">Accepted</option>
              <option value="closed">Closed</option>
              <option value="expired">Expired</option>
            </Select>

            <Select
              aria-label="Urgency filter"
              value={urgencyFilter}
              onChange={(e) => {
                setLoading(true);
                setUrgencyFilter(e.target.value as "" | RequestUrgency);
              }}
            >
              <option value="">All Urgencies</option>
              <option value="critical">Critical</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
            </Select>

            <Select
              aria-label="Resource type filter"
              value={resourceFilter}
              onChange={(e) => {
                setLoading(true);
                setResourceFilter(e.target.value as "" | ResourceType);
              }}
            >
              <option value="">All Resource Types</option>
              <option value="medicine">Medicine</option>
              <option value="blood">Blood</option>
              <option value="bed">ICU / Bed</option>
              <option value="equipment">Equipment</option>
            </Select>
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
