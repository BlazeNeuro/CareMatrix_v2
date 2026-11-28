"use client";

import {
  ArrowRight,
  CheckCircle2,
  Clock,
  MapPin,
  Radio,
  RefreshCw,
  XCircle,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { AppShell } from "@/components/app-shell";
import { CriticalAlertBanner } from "@/components/critical-alert-banner";
import {
  ResourceTypeBadge,
  StatusBadge,
  UrgencyBadge,
} from "@/components/request-badges";
import { Alert, Skeleton } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  fetchRequests,
  getWsBaseUrl,
  respondToRequest,
  type LiveAlertMessage,
  type RequestSummary,
  type ResponseStatus,
} from "@/lib/api/client";
import { playCriticalAlertSound } from "@/lib/critical-alert";
import { useHospitalSession } from "@/lib/hospital-session";

interface FeedItem extends RequestSummary {
  optimisticDecision?: ResponseStatus;
  optimisticEta?: number | null;
  submitting?: boolean;
  responseError?: string | null;
}

export default function DashboardPage() {
  const {
    activeHospital,
    accessToken,
    loadingHospitals,
    soundEnabled,
    setSoundEnabled,
  } = useHospitalSession();

  const [items, setItems] = useState<FeedItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [wsStatus, setWsStatus] = useState<
    "connected" | "connecting" | "disconnected"
  >("disconnected");
  const [etaByRequest, setEtaByRequest] = useState<Record<string, string>>({});
  const [noteByRequest, setNoteByRequest] = useState<Record<string, string>>({});
  const [bannerMessage, setBannerMessage] = useState<string | null>(null);
  const [bannerDismissed, setBannerDismissed] = useState(false);

  const soundEnabledRef = useRef(soundEnabled);
  useEffect(() => {
    soundEnabledRef.current = soundEnabled;
  }, [soundEnabled]);

  const fetchFeedData = useCallback(async (hospitalId: string) => {
    try {
      const openRequests = await fetchRequests({
        status: "open",
        for_hospital_id: hospitalId,
        exclude_hospital_id: hospitalId,
        limit: 50,
      });
      setError(null);
      setItems((prev) => {
        const prevMap = new Map(prev.map((p) => [p.id, p]));
        return openRequests.map((req) => {
          const existing = prevMap.get(req.id);
          return existing?.optimisticDecision
            ? {
                ...req,
                optimisticDecision: existing.optimisticDecision,
                optimisticEta: existing.optimisticEta,
              }
            : req;
        });
      });
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load incoming requests"
      );
    } finally {
      setLoading(false);
    }
  }, []);

  const handleRefresh = useCallback(async () => {
    if (!activeHospital) {
      return;
    }
    setLoading(true);
    await fetchFeedData(activeHospital.id);
  }, [activeHospital, fetchFeedData]);

  useEffect(() => {
    if (!activeHospital) {
      return;
    }
    let active = true;
    async function loadInitial() {
      if (active && activeHospital) {
        await fetchFeedData(activeHospital.id);
      }
    }
    void loadInitial();
    return () => {
      active = false;
    };
  }, [activeHospital, fetchFeedData]);

  // WebSocket live feed subscription per active hospital
  useEffect(() => {
    if (!activeHospital) {
      return;
    }
    const hospitalId = activeHospital.id;

    let closedByUser = false;
    let ws: WebSocket | null = null;
    let heartbeatTimer: number | null = null;
    let reconnectTimer: number | null = null;

    function connect() {
      if (closedByUser) {
        return;
      }
      setWsStatus("connecting");
      const tokenQuery = accessToken
        ? `?token=${encodeURIComponent(accessToken)}`
        : "";
      const url = `${getWsBaseUrl()}/ws/hospitals/${hospitalId}${tokenQuery}`;
      ws = new WebSocket(url);

      ws.onopen = () => {
        setWsStatus("connected");
        heartbeatTimer = window.setInterval(() => {
          if (ws?.readyState === WebSocket.OPEN) {
            ws.send("ping");
          }
        }, 25000);
      };

      ws.onmessage = (event) => {
        if (event.data === "pong") {
          return;
        }
        try {
          const alert = JSON.parse(String(event.data)) as LiveAlertMessage;
          if (alert.event_type === "request_alert") {
            setItems((prev) => {
              const incomingItem: FeedItem = {
                id: alert.request_id,
                hospital_id: alert.hospital_id,
                hospital_name: "Nearby Verified Hospital",
                resource_type: alert.resource_type,
                resource_name: alert.resource_name,
                quantity: alert.quantity,
                urgency: alert.urgency,
                status: "open",
                current_radius_km: alert.current_radius_km,
                created_at: alert.timestamp,
                expires_at: alert.timestamp,
                distance_km: alert.extra?.distance_km ?? null,
                response_count: 0,
              };
              const withoutDup = prev.filter(
                (item) => item.id !== alert.request_id
              );
              return [incomingItem, ...withoutDup];
            });

            if (alert.urgency === "critical") {
              setBannerDismissed(false);
              setBannerMessage(alert.message);
              if (soundEnabledRef.current) {
                void playCriticalAlertSound();
              }
            }
          } else if (
            alert.event_type === "request_accepted" ||
            alert.event_type === "request_expired"
          ) {
            void fetchFeedData(hospitalId);
          }
        } catch {
          // Ignore malformed non-JSON frames
        }
      };

      ws.onclose = () => {
        setWsStatus("disconnected");
        if (heartbeatTimer !== null) {
          window.clearInterval(heartbeatTimer);
          heartbeatTimer = null;
        }
        if (!closedByUser) {
          reconnectTimer = window.setTimeout(connect, 4000);
        }
      };

      ws.onerror = () => {
        setWsStatus("disconnected");
      };
    }

    connect();

    return () => {
      closedByUser = true;
      if (heartbeatTimer !== null) {
        window.clearInterval(heartbeatTimer);
      }
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
      }
      if (ws) {
        ws.close();
      }
    };
  }, [activeHospital, accessToken, fetchFeedData]);

  async function handleRespond(requestId: string, status: ResponseStatus) {
    if (!activeHospital) {
      return;
    }

    const parsedEta = Number.parseInt(etaByRequest[requestId] ?? "20", 10);
    const etaMinutes =
      status === "accepted"
        ? Number.isNaN(parsedEta)
          ? 20
          : Math.max(0, parsedEta)
        : null;
    const note = noteByRequest[requestId]?.trim() || undefined;

    // Optimistic UI update
    setItems((prev) =>
      prev.map((item) =>
        item.id === requestId
          ? {
              ...item,
              optimisticDecision: status,
              optimisticEta: etaMinutes,
              status: status === "accepted" ? "accepted" : item.status,
              submitting: true,
              responseError: null,
            }
          : item
      )
    );

    try {
      await respondToRequest(requestId, {
        responding_hospital_id: activeHospital.id,
        status,
        eta_minutes: etaMinutes,
        note,
      });

      setItems((prev) =>
        prev.map((item) =>
          item.id === requestId ? { ...item, submitting: false } : item
        )
      );
    } catch (err) {
      // Roll back optimistic state on conflict or network error
      const detail =
        err instanceof Error ? err.message : "Unable to submit response";
      setItems((prev) =>
        prev.map((item) =>
          item.id === requestId
            ? {
                ...item,
                optimisticDecision: undefined,
                optimisticEta: undefined,
                status: "open",
                submitting: false,
                responseError: detail,
              }
            : item
        )
      );
    }
  }

  const criticalOpenCount = useMemo(
    () =>
      items.filter(
        (i) =>
          i.urgency === "critical" &&
          i.status === "open" &&
          !i.optimisticDecision
      ).length,
    [items]
  );

  return (
    <AppShell wsStatus={wsStatus}>
      <div className="space-y-6">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h1 className="text-2xl font-bold tracking-tight">
              Incoming Emergency Feed
            </h1>
            <p className="text-sm text-muted-foreground">
              {activeHospital
                ? `Receiving alerts for ${activeHospital.name}`
                : "Select an active hospital to monitor incoming alerts."}
            </p>
          </div>

          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => void handleRefresh()}
              disabled={loading || !activeHospital}
            >
              <RefreshCw
                className={`h-4 w-4 ${loading ? "animate-spin" : ""}`}
              />
              Refresh
            </Button>
            <Link href="/requests/new">
              <Button type="button">Raise Request</Button>
            </Link>
          </div>
        </div>

        {!bannerDismissed && (criticalOpenCount > 0 || bannerMessage) && (
          <CriticalAlertBanner
            activeCount={Math.max(criticalOpenCount, bannerMessage ? 1 : 0)}
            latestMessage={bannerMessage}
            soundEnabled={soundEnabled}
            onToggleSound={() => setSoundEnabled(!soundEnabled)}
            onDismiss={() => {
              setBannerDismissed(true);
              setBannerMessage(null);
            }}
          />
        )}

        {error && (
          <Alert variant="destructive" className="justify-between">
            <span>{error}</span>
            <Button
              type="button"
              size="xs"
              variant="outline"
              onClick={() => void handleRefresh()}
            >
              Retry
            </Button>
          </Alert>
        )}

        {loadingHospitals || loading ? (
          <div className="grid gap-4 md:grid-cols-2">
            {[1, 2, 3, 4].map((idx) => (
              <Card key={idx}>
                <CardHeader>
                  <Skeleton className="h-5 w-48" />
                  <Skeleton className="h-4 w-32" />
                </CardHeader>
                <CardContent className="space-y-2">
                  <Skeleton className="h-4 w-full" />
                  <Skeleton className="h-9 w-full" />
                </CardContent>
              </Card>
            ))}
          </div>
        ) : items.length === 0 ? (
          <Card>
            <CardContent className="flex flex-col items-center justify-center py-12 text-center">
              <Radio className="mb-3 h-8 w-8 text-muted-foreground" />
              <p className="text-base font-medium">
                No active incoming requests right now
              </p>
              <p className="mt-1 text-sm text-muted-foreground">
                This feed updates automatically via WebSocket when nearby
                hospitals broadcast an urgent need.
              </p>
            </CardContent>
          </Card>
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {items.map((item) => {
              const isCritical = item.urgency === "critical";
              const decided = item.optimisticDecision;
              return (
                <Card
                  key={item.id}
                  className={
                    isCritical && !decided
                      ? "border-red-400 ring-1 ring-red-400/50"
                      : undefined
                  }
                >
                  <CardHeader className="pb-3">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <UrgencyBadge urgency={item.urgency} />
                        <ResourceTypeBadge type={item.resource_type} />
                        <StatusBadge status={item.status} />
                      </div>
                      {item.distance_km !== null &&
                        item.distance_km !== undefined && (
                          <span className="inline-flex items-center gap-1 text-xs font-medium text-muted-foreground">
                            <MapPin className="h-3.5 w-3.5" />
                            {item.distance_km} km away
                          </span>
                        )}
                    </div>

                    <CardTitle className="pt-2 text-lg">
                      {item.quantity}x {item.resource_name}
                    </CardTitle>
                    <CardDescription>
                      From {item.hospital_name} &middot; Search ring:{" "}
                      {item.current_radius_km} km
                    </CardDescription>
                  </CardHeader>

                  <CardContent className="space-y-3">
                    {item.responseError && (
                      <Alert variant="destructive" className="py-2 text-xs">
                        {item.responseError}
                      </Alert>
                    )}

                    {decided ? (
                      <Alert
                        variant={decided === "accepted" ? "success" : "warning"}
                        className="py-2.5"
                      >
                        {decided === "accepted" ? (
                          <CheckCircle2 className="h-4 w-4 shrink-0" />
                        ) : (
                          <XCircle className="h-4 w-4 shrink-0" />
                        )}
                        <div className="text-xs">
                          <span className="font-semibold uppercase">
                            {decided}
                          </span>
                          {decided === "accepted" &&
                            item.optimisticEta !== null && (
                              <span> &middot; ETA {item.optimisticEta} min</span>
                            )}
                          {item.submitting && <span> (Syncing...)</span>}
                        </div>
                      </Alert>
                    ) : (
                      <div className="grid gap-2 sm:grid-cols-[110px_1fr]">
                        <div>
                          <label
                            htmlFor={`eta-${item.id}`}
                            className="mb-1 block text-xs text-muted-foreground"
                          >
                            ETA (min)
                          </label>
                          <Input
                            id={`eta-${item.id}`}
                            type="number"
                            min={0}
                            max={1440}
                            value={etaByRequest[item.id] ?? "20"}
                            onChange={(e) =>
                              setEtaByRequest((prev) => ({
                                ...prev,
                                [item.id]: e.target.value,
                              }))
                            }
                          />
                        </div>
                        <div>
                          <label
                            htmlFor={`note-${item.id}`}
                            className="mb-1 block text-xs text-muted-foreground"
                          >
                            Note (optional)
                          </label>
                          <Input
                            id={`note-${item.id}`}
                            placeholder="e.g. Stock reserved at pharmacy"
                            value={noteByRequest[item.id] ?? ""}
                            onChange={(e) =>
                              setNoteByRequest((prev) => ({
                                ...prev,
                                [item.id]: e.target.value,
                              }))
                            }
                          />
                        </div>
                      </div>
                    )}
                  </CardContent>

                  <CardFooter className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      {!decided && (
                        <>
                          <Button
                            type="button"
                            size="sm"
                            onClick={() => void handleRespond(item.id, "accepted")}
                            disabled={item.submitting}
                            className="bg-emerald-600 text-white hover:bg-emerald-700"
                          >
                            <CheckCircle2 className="h-3.5 w-3.5" />
                            Accept
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={() => void handleRespond(item.id, "declined")}
                            disabled={item.submitting}
                          >
                            <XCircle className="h-3.5 w-3.5" />
                            Decline
                          </Button>
                        </>
                      )}
                    </div>

                    <Link
                      href={`/requests/${item.id}`}
                      className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
                    >
                      <Clock className="h-3.5 w-3.5" />
                      Timeline & Map
                      <ArrowRight className="h-3 w-3" />
                    </Link>
                  </CardFooter>
                </Card>
              );
            })}
          </div>
        )}
      </div>
    </AppShell>
  );
}
