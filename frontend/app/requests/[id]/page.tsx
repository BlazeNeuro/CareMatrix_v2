"use client";

import { ArrowLeftIcon } from "@solar-icons/react/linear/arrow-left";
import { CheckCircleIcon } from "@solar-icons/react/linear/check-circle";
import { CloseCircleIcon } from "@solar-icons/react/linear/close-circle";
import { LockIcon } from "@solar-icons/react/linear/lock";
import { PenIcon } from "@solar-icons/react/linear/pen";
import { RefreshIcon } from "@solar-icons/react/linear/refresh";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/app-shell";
import {
  ResourceTypeBadge,
  StatusBadge,
  UrgencyBadge,
} from "@/components/request-badges";
import { RequestRadiusMap } from "@/components/request-radius-map";
import { RequestTimeline } from "@/components/request-timeline";
import { Alert, Skeleton } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  closeRequest,
  fetchRequestDetail,
  respondToRequest,
  type LiveAlertMessage,
  type RequestDetail,
  type ResponseStatus,
} from "@/lib/api/client";
import { useHospitalWebSocket } from "@/hooks/use-hospital-websocket";
import { useHospitalSession } from "@/lib/hospital-session";

function RequestDetailContent() {
  const params = useParams<{ id: string }>();
  const requestId = params.id;
  const { activeHospital, accessToken } = useHospitalSession();

  const [detail, setDetail] = useState<RequestDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [closing, setClosing] = useState(false);
  const [editingDecision, setEditingDecision] = useState(false);
  const [submittingDecision, setSubmittingDecision] = useState(false);
  const [etaInput, setEtaInput] = useState("20");
  const [noteInput, setNoteInput] = useState("");

  const fetchDetailData = useCallback(async (id: string) => {
    try {
      const data = await fetchRequestDetail(id);
      setDetail(data);
      setError(null);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load request details"
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!requestId) {
      return;
    }
    let active = true;
    async function load() {
      if (active) {
        await fetchDetailData(requestId);
      }
    }
    void load();
    return () => {
      active = false;
    };
  }, [requestId, fetchDetailData]);

  // Poll every 5 seconds while request is open so map rings & timeline stay live
  useEffect(() => {
    if (!requestId || detail?.status !== "open") {
      return;
    }
    const timer = window.setInterval(() => {
      void fetchDetailData(requestId);
    }, 5000);
    return () => window.clearInterval(timer);
  }, [requestId, detail?.status, fetchDetailData]);

  const handleWsMessage = useCallback(
    (alert: LiveAlertMessage) => {
      if (requestId && alert.request_id === requestId) {
        void fetchDetailData(requestId);
      }
    },
    [requestId, fetchDetailData]
  );

  const handleWsReconnect = useCallback(() => {
    if (requestId) {
      void fetchDetailData(requestId);
    }
  }, [requestId, fetchDetailData]);

  useHospitalWebSocket({
    hospitalId: activeHospital?.id,
    accessToken,
    onMessage: handleWsMessage,
    onReconnect: handleWsReconnect,
  });

  async function handleCloseRequest() {
    if (!detail || !activeHospital) {
      return;
    }
    setClosing(true);
    setError(null);
    try {
      await closeRequest(detail.id, activeHospital.id);
      await fetchDetailData(detail.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to close request");
    } finally {
      setClosing(false);
    }
  }

  const canClose =
    detail &&
    activeHospital &&
    detail.hospital_id === activeHospital.id &&
    (detail.status === "open" || detail.status === "accepted");

  const myResponse =
    detail && activeHospital
      ? detail.responses.find(
          (r) => r.responding_hospital_id === activeHospital.id
        ) ?? null
      : null;

  const canRespondOrEdit =
    detail &&
    activeHospital &&
    detail.hospital_id !== activeHospital.id &&
    (detail.status === "open" ||
      (detail.status === "accepted" && myResponse?.status === "accepted"));

  async function handleSaveDecision(decision: ResponseStatus) {
    if (!detail || !activeHospital) {
      return;
    }
    const parsedEta = Number.parseInt(etaInput, 10);
    const etaMinutes =
      decision === "accepted"
        ? Number.isNaN(parsedEta)
          ? 20
          : Math.max(0, parsedEta)
        : null;

    setSubmittingDecision(true);
    setError(null);
    try {
      await respondToRequest(detail.id, {
        responding_hospital_id: activeHospital.id,
        status: decision,
        eta_minutes: etaMinutes,
        note: noteInput.trim() || undefined,
      });
      setEditingDecision(false);
      await fetchDetailData(detail.id);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Unable to update decision"
      );
    } finally {
      setSubmittingDecision(false);
    }
  }

  return (
    <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Link
            href="/dashboard"
            className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"
          >
            <ArrowLeftIcon className="h-4 w-4" />
            Back to Live Feed
          </Link>

          <div className="flex items-center gap-2">
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => requestId && void fetchDetailData(requestId)}
            >
              <RefreshIcon className="h-3.5 w-3.5" />
              Refresh
            </Button>
            {canClose && (
              <Button
                type="button"
                size="sm"
                variant="destructive"
                onClick={() => void handleCloseRequest()}
                disabled={closing}
              >
                <LockIcon className="h-3.5 w-3.5" />
                {closing ? "Closing..." : "Close Request"}
              </Button>
            )}
          </div>
        </div>

        {error && (
          <Alert variant="destructive" className="justify-between">
            <span>{error}</span>
            <Button
              type="button"
              size="xs"
              variant="outline"
              onClick={() => requestId && void fetchDetailData(requestId)}
            >
              Retry
            </Button>
          </Alert>
        )}

        {loading || !detail ? (
          <div className="grid gap-6 lg:grid-cols-2">
            <Skeleton className="h-96 w-full" />
            <Skeleton className="h-96 w-full" />
          </div>
        ) : (
          <>
            <Card>
              <CardHeader>
                <div className="flex flex-wrap items-center gap-2">
                  <UrgencyBadge urgency={detail.urgency} />
                  <ResourceTypeBadge type={detail.resource_type} />
                  <StatusBadge status={detail.status} />
                  <Badge variant="outline">
                    Current Radius: {detail.current_radius_km} km
                  </Badge>
                </div>
                <CardTitle className="pt-2 text-2xl">
                  {detail.quantity}x {detail.resource_name}
                </CardTitle>
                <CardDescription>
                  Raised by <strong>{detail.hospital_name}</strong> on{" "}
                  {new Date(detail.created_at).toLocaleString()}
                </CardDescription>
              </CardHeader>
            </Card>

            {canRespondOrEdit && (
              <Card>
                <CardHeader>
                  <CardTitle>Your Hospital&apos;s Decision</CardTitle>
                  <CardDescription>
                    {myResponse
                      ? `Current response from ${activeHospital?.name}`
                      : `Respond on behalf of ${activeHospital?.name}`}
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-4">
                  {myResponse && !editingDecision ? (
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <Alert
                        variant={
                          myResponse.status === "accepted"
                            ? "success"
                            : "warning"
                        }
                        className="flex-1 py-2.5"
                      >
                        {myResponse.status === "accepted" ? (
                          <CheckCircleIcon className="h-4 w-4 shrink-0" />
                        ) : (
                          <CloseCircleIcon className="h-4 w-4 shrink-0" />
                        )}
                        <div className="text-xs">
                          <span className="font-semibold uppercase">
                            {myResponse.status}
                          </span>
                          {myResponse.status === "accepted" &&
                            myResponse.eta_minutes !== null && (
                              <span>
                                {" "}
                                &middot; ETA {myResponse.eta_minutes} min
                              </span>
                            )}
                          {myResponse.note && (
                            <span className="block text-muted-foreground">
                              Note: {myResponse.note}
                            </span>
                          )}
                        </div>
                      </Alert>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={() => {
                          setEtaInput(
                            myResponse.eta_minutes !== null
                              ? String(myResponse.eta_minutes)
                              : "20"
                          );
                          setNoteInput(myResponse.note ?? "");
                          setEditingDecision(true);
                        }}
                      >
                        <PenIcon className="h-3.5 w-3.5" />
                        Edit Decision
                      </Button>
                    </div>
                  ) : (
                    <div className="space-y-3">
                      <div className="grid gap-3 sm:grid-cols-[140px_1fr]">
                        <div>
                          <label
                            htmlFor="detail-eta"
                            className="mb-1 block text-xs text-muted-foreground"
                          >
                            ETA (min, if accepting)
                          </label>
                          <Input
                            id="detail-eta"
                            type="number"
                            min={0}
                            max={1440}
                            value={etaInput}
                            onChange={(e) => setEtaInput(e.target.value)}
                          />
                        </div>
                        <div>
                          <label
                            htmlFor="detail-note"
                            className="mb-1 block text-xs text-muted-foreground"
                          >
                            Note (optional)
                          </label>
                          <Input
                            id="detail-note"
                            placeholder="e.g. Stock reserved or reason if declined"
                            value={noteInput}
                            onChange={(e) => setNoteInput(e.target.value)}
                          />
                        </div>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <Button
                          type="button"
                          size="sm"
                          disabled={submittingDecision}
                          onClick={() => void handleSaveDecision("accepted")}
                          className="bg-emerald-600 text-white hover:bg-emerald-700"
                        >
                          <CheckCircleIcon className="h-3.5 w-3.5" />
                          Accept
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          disabled={submittingDecision}
                          onClick={() => void handleSaveDecision("declined")}
                        >
                          <CloseCircleIcon className="h-3.5 w-3.5" />
                          Decline
                        </Button>
                        {editingDecision && (
                          <Button
                            type="button"
                            size="sm"
                            variant="ghost"
                            onClick={() => setEditingDecision(false)}
                          >
                            Cancel
                          </Button>
                        )}
                      </div>
                    </div>
                  )}
                </CardContent>
              </Card>
            )}

            <div className="grid gap-6 lg:grid-cols-2">
              <Card>
                <CardHeader>
                  <CardTitle>Broadcast Radius Map</CardTitle>
                  <CardDescription>
                    Expanding search rings centered on {detail.hospital_name}
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  <RequestRadiusMap
                    hospitalName={detail.hospital_name}
                    hospitalLatitude={detail.hospital_latitude}
                    hospitalLongitude={detail.hospital_longitude}
                    currentRadiusKm={detail.current_radius_km}
                    urgency={detail.urgency}
                    notifiedHospitals={detail.notified_hospitals}
                    responses={detail.responses}
                  />
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle>Audit Timeline</CardTitle>
                  <CardDescription>
                    Every state change logged for compliance & transparency
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  <RequestTimeline events={detail.audit_events} />
                </CardContent>
              </Card>
            </div>

            <Card>
              <CardHeader>
                <CardTitle>
                  Hospital Responses ({detail.responses.length})
                </CardTitle>
                <CardDescription>
                  Notified hospitals: {detail.notified_hospitals.length}
                </CardDescription>
              </CardHeader>
              <CardContent>
                {detail.responses.length === 0 ? (
                  <p className="text-sm text-muted-foreground">
                    No hospital has responded yet.
                  </p>
                ) : (
                  <div className="space-y-2">
                    {detail.responses.map((resp) => {
                      const hospName =
                        detail.notified_hospitals.find(
                          (h) => h.hospital_id === resp.responding_hospital_id
                        )?.name ?? resp.responding_hospital_id;
                      return (
                        <div
                          key={resp.id}
                          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border p-3 text-sm"
                        >
                          <div>
                            <p className="font-medium">{hospName}</p>
                            {resp.note && (
                              <p className="text-xs text-muted-foreground">
                                {resp.note}
                              </p>
                            )}
                          </div>
                          <div className="flex items-center gap-2">
                            <Badge
                              variant={
                                resp.status === "accepted" ? "success" : "muted"
                              }
                            >
                              {resp.status.toUpperCase()}
                            </Badge>
                            {resp.eta_minutes !== null && (
                              <Badge variant="outline">
                                ETA {resp.eta_minutes} min
                              </Badge>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </CardContent>
            </Card>
          </>
        )}
      </div>
  );
}

export default function RequestDetailPage() {
  return (
    <AppShell>
      <Suspense
        fallback={
          <div className="grid gap-6 lg:grid-cols-2">
            <Skeleton className="h-96 w-full" />
            <Skeleton className="h-96 w-full" />
          </div>
        }
      >
        <RequestDetailContent />
      </Suspense>
    </AppShell>
  );
}
