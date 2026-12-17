"use client"

import { AddCircleIcon } from "@solar-icons/react/linear/add-circle"
import { ArrowRightIcon } from "@solar-icons/react/linear/arrow-right"
import { CheckCircleIcon } from "@solar-icons/react/linear/check-circle"
import { ClockCircleIcon } from "@solar-icons/react/linear/clock-circle"
import { CloseCircleIcon } from "@solar-icons/react/linear/close-circle"
import { MapPointIcon } from "@solar-icons/react/linear/map-point"
import { PenIcon } from "@solar-icons/react/linear/pen"
import { Radar2Icon } from "@solar-icons/react/linear/radar-2"
import { RefreshIcon } from "@solar-icons/react/linear/refresh"
import Link from "next/link"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"

import { AppShell } from "@/components/app-shell"
import { ChartAreaInteractive } from "@/components/chart-area-interactive"
import { CriticalAlertBanner } from "@/components/critical-alert-banner"
import {
  ResourceTypeBadge,
  StatusBadge,
  UrgencyBadge,
} from "@/components/request-badges"
import { SectionCards } from "@/components/section-cards"
import { Alert, Skeleton } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import {
  fetchRequests,
  respondToRequest,
  type LiveAlertMessage,
  type RequestSummary,
  type ResponseStatus,
} from "@/lib/api/client"
import { useHospitalWebSocket } from "@/hooks/use-hospital-websocket"
import { playCriticalAlertSound } from "@/lib/critical-alert"
import { useHospitalSession } from "@/lib/hospital-session"

function calculateDistanceKm(
  lat1: number,
  lon1: number,
  lat2: number,
  lon2: number
): number {
  const toRad = (deg: number) => (deg * Math.PI) / 180
  const earthRadiusKm = 6371
  const dLat = toRad(lat2 - lat1)
  const dLon = toRad(lon2 - lon1)
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) *
      Math.cos(toRad(lat2)) *
      Math.sin(dLon / 2) ** 2
  const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a))
  return Math.round(earthRadiusKm * c * 100) / 100
}

interface FeedItem extends RequestSummary {
  optimisticDecision?: ResponseStatus
  optimisticEta?: number | null
  optimisticNote?: string | null
  submitting?: boolean
  responseError?: string | null
}

export default function DashboardPage() {
  const {
    hospitals,
    activeHospital,
    accessToken,
    staffEmail,
    loadingHospitals,
    soundEnabled,
    setSoundEnabled,
  } = useHospitalSession()
  const hasSession = Boolean(accessToken || staffEmail)

  const [items, setItems] = useState<FeedItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [etaByRequest, setEtaByRequest] = useState<Record<string, string>>({})
  const [noteByRequest, setNoteByRequest] = useState<Record<string, string>>({})
  const [editingByRequest, setEditingByRequest] = useState<
    Record<string, boolean>
  >({})
  const [bannerMessage, setBannerMessage] = useState<string | null>(null)
  const [bannerDismissed, setBannerDismissed] = useState(false)

  const soundEnabledRef = useRef(soundEnabled)
  useEffect(() => {
    soundEnabledRef.current = soundEnabled
  }, [soundEnabled])

  const fetchFeedData = useCallback(async (hospitalId: string) => {
    try {
      const openRequests = await fetchRequests({
        status: "open",
        for_hospital_id: hospitalId,
        exclude_hospital_id: hospitalId,
        limit: 50,
      })
      setError(null)
      setItems((prev) => {
        const prevMap = new Map(prev.map((p) => [p.id, p]))
        return openRequests.map((req) => {
          const existing = prevMap.get(req.id)
          return existing?.optimisticDecision
            ? {
                ...req,
                optimisticDecision: existing.optimisticDecision,
                optimisticEta: existing.optimisticEta,
              }
            : req
        })
      })
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load incoming requests"
      )
    } finally {
      setLoading(false)
    }
  }, [])

  const handleRefresh = useCallback(async () => {
    if (!activeHospital) {
      return
    }
    setLoading(true)
    await fetchFeedData(activeHospital.id)
  }, [activeHospital, fetchFeedData])

  const activeHospitalId = activeHospital?.id ?? null

  useEffect(() => {
    if (!activeHospitalId || !hasSession) {
      return
    }
    let active = true
    async function loadInitial() {
      if (active && activeHospitalId) {
        await fetchFeedData(activeHospitalId)
      }
    }
    void loadInitial()
    return () => {
      active = false
    }
  }, [activeHospitalId, hasSession, fetchFeedData])

  const handleLiveMessage = useCallback(
    (alert: LiveAlertMessage) => {
      if (!activeHospital) {
        return
      }
      const hospitalId = activeHospital.id

      if (
        alert.event_type === "request_alert" ||
        alert.event_type === "feed_request_created"
      ) {
        const requesterHospitalId =
          alert.extra?.requester_hospital_id ?? alert.hospital_id
        if (requesterHospitalId === hospitalId) {
          return
        }

        const resolvedDistanceKm =
          typeof alert.extra?.distance_km === "number"
            ? alert.extra.distance_km
            : typeof alert.extra?.hospital_latitude === "number" &&
                typeof alert.extra?.hospital_longitude === "number"
              ? calculateDistanceKm(
                  activeHospital.latitude,
                  activeHospital.longitude,
                  alert.extra.hospital_latitude,
                  alert.extra.hospital_longitude
                )
              : null

        const resolvedHospitalName =
          alert.extra?.requester_hospital_name ??
          alert.hospital_name ??
          "Nearby Verified Hospital"

        setItems((prev) => {
          const existing = prev.find((item) => item.id === alert.request_id)
          const incomingItem: FeedItem = {
            id: alert.request_id,
            hospital_id: requesterHospitalId,
            hospital_name: resolvedHospitalName,
            resource_type: alert.resource_type,
            resource_name: alert.resource_name,
            quantity: alert.quantity,
            urgency: alert.urgency,
            status: alert.status ?? "open",
            current_radius_km: alert.current_radius_km,
            created_at: alert.created_at ?? alert.timestamp,
            expires_at:
              alert.extra?.expires_at ?? alert.expires_at ?? alert.timestamp,
            distance_km: existing?.distance_km ?? resolvedDistanceKm,
            response_count: existing?.response_count ?? 0,
            my_response_status: existing?.my_response_status,
            my_eta_minutes: existing?.my_eta_minutes,
            my_response_note: existing?.my_response_note,
            optimisticDecision: existing?.optimisticDecision,
            optimisticEta: existing?.optimisticEta,
            optimisticNote: existing?.optimisticNote,
          }
          const withoutDup = prev.filter(
            (item) => item.id !== alert.request_id
          )
          return [incomingItem, ...withoutDup]
        })

        if (
          alert.event_type === "request_alert" &&
          alert.urgency === "critical"
        ) {
          setBannerDismissed(false)
          setBannerMessage(
            alert.message ??
              `Urgent CRITICAL request for ${alert.quantity}x ${alert.resource_name}.`
          )
          if (soundEnabledRef.current) {
            void playCriticalAlertSound()
          }
        }
        return
      }

      if (
        alert.event_type === "feed_request_updated" ||
        alert.event_type === "feed_request_closed" ||
        alert.event_type === "feed_request_expired" ||
        alert.event_type === "request_accepted" ||
        alert.event_type === "request_reopened" ||
        alert.event_type === "request_expired"
      ) {
        if (
          alert.event_type === "feed_request_closed" ||
          alert.event_type === "feed_request_expired" ||
          alert.event_type === "request_expired" ||
          (alert.status && alert.status !== "open")
        ) {
          setItems((prev) =>
            prev.filter((item) => item.id !== alert.request_id)
          )
        } else {
          setItems((prev) =>
            prev.map((item) =>
              item.id === alert.request_id
                ? {
                    ...item,
                    current_radius_km: alert.current_radius_km,
                    status: alert.status ?? item.status,
                  }
                : item
            )
          )
        }
        void fetchFeedData(hospitalId)
      }
    },
    [activeHospital, fetchFeedData]
  )

  const handleWsReconnect = useCallback(() => {
    if (activeHospital) {
      void fetchFeedData(activeHospital.id)
    }
  }, [activeHospital, fetchFeedData])

  const wsStatus = useHospitalWebSocket({
    hospitalId: activeHospital?.id,
    accessToken,
    onMessage: handleLiveMessage,
    onReconnect: handleWsReconnect,
  })

  async function handleRespond(requestId: string, status: ResponseStatus) {
    if (!activeHospital) {
      return
    }

    const parsedEta = Number.parseInt(etaByRequest[requestId] ?? "20", 10)
    const etaMinutes =
      status === "accepted"
        ? Number.isNaN(parsedEta)
          ? 20
          : Math.max(0, parsedEta)
        : null
    const note = noteByRequest[requestId]?.trim() || undefined

    const existingItem = items.find((i) => i.id === requestId)
    const prevDecision =
      existingItem?.optimisticDecision ??
      existingItem?.my_response_status ??
      undefined
    const prevEta =
      existingItem?.optimisticEta !== undefined
        ? existingItem.optimisticEta
        : existingItem?.my_eta_minutes ?? null
    const prevNote =
      existingItem?.optimisticNote !== undefined
        ? existingItem.optimisticNote
        : existingItem?.my_response_note ?? null

    // Optimistic UI update
    setEditingByRequest((prev) => ({ ...prev, [requestId]: false }))
    setItems((prev) =>
      prev.map((item) =>
        item.id === requestId
          ? {
              ...item,
              optimisticDecision: status,
              optimisticEta: etaMinutes,
              optimisticNote: note ?? null,
              status: status === "accepted" ? "accepted" : "open",
              submitting: true,
              responseError: null,
            }
          : item
      )
    )

    try {
      const saved = await respondToRequest(requestId, {
        responding_hospital_id: activeHospital.id,
        status,
        eta_minutes: etaMinutes,
        note,
      })

      setItems((prev) =>
        prev.map((item) =>
          item.id === requestId
            ? {
                ...item,
                my_response_status: saved.status,
                my_eta_minutes: saved.eta_minutes ?? null,
                my_response_note: saved.note ?? null,
                submitting: false,
              }
            : item
        )
      )
    } catch (err) {
      const detail =
        err instanceof Error ? err.message : "Unable to submit response"
      setItems((prev) =>
        prev.map((item) =>
          item.id === requestId
            ? {
                ...item,
                optimisticDecision: prevDecision,
                optimisticEta: prevEta,
                optimisticNote: prevNote,
                status: prevDecision === "accepted" ? "accepted" : "open",
                submitting: false,
                responseError: detail,
              }
            : item
        )
      )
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
  )

  const nearestDistanceKm = useMemo(() => {
    const distances = items
      .map((i) => i.distance_km)
      .filter((d): d is number => typeof d === "number")
    if (distances.length === 0) {
      return null
    }
    return Math.min(...distances)
  }, [items])

  return (
    <AppShell wsStatus={wsStatus}>
      <div className="space-y-6">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-2xl font-bold tracking-tight">
              Incoming Emergency Feed
            </h2>
            <p className="text-sm text-muted-foreground">
              {activeHospital
                ? `Receiving alerts for ${activeHospital.name}`
                : "Register or select an active hospital to monitor incoming alerts."}
            </p>
          </div>

          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => void handleRefresh()}
              disabled={loading || !activeHospital || !hasSession}
            >
              <RefreshIcon
                className={`size-4 ${loading && hasSession ? "animate-spin" : ""}`}
              />
              Refresh
            </Button>
            <Button
              type="button"
              nativeButton={false}
              render={<Link href="/requests/new" />}
            >
              <AddCircleIcon className="size-4" />
              Raise Request
            </Button>
          </div>
        </div>

        <SectionCards
          incomingCount={items.length}
          criticalCount={criticalOpenCount}
          nearestKm={nearestDistanceKm}
          hospitalCount={hospitals.length}
          wsStatus={wsStatus}
        />

        {!bannerDismissed && (criticalOpenCount > 0 || bannerMessage) && (
          <CriticalAlertBanner
            activeCount={Math.max(criticalOpenCount, bannerMessage ? 1 : 0)}
            latestMessage={bannerMessage}
            soundEnabled={soundEnabled}
            onToggleSound={() => setSoundEnabled(!soundEnabled)}
            onDismiss={() => {
              setBannerDismissed(true)
              setBannerMessage(null)
            }}
          />
        )}

        {!hasSession && !loadingHospitals && (
          <Card>
            <CardHeader>
              <CardTitle>Welcome to MediLink</CardTitle>
              <CardDescription>
                Register your hospital first (or sign in to an existing node) to
                view incoming emergency alerts and raise resource requests.
              </CardDescription>
            </CardHeader>
            <CardFooter className="gap-3">
              <Button
                type="button"
                nativeButton={false}
                render={<Link href="/register" />}
              >
                Register Hospital
              </Button>
              <Button
                type="button"
                variant="outline"
                nativeButton={false}
                render={<Link href="/login" />}
              >
                Sign In
              </Button>
            </CardFooter>
          </Card>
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

        <Tabs defaultValue="feed" className="space-y-4">
          <TabsList>
            <TabsTrigger value="feed">
              Live Action Feed ({items.length})
            </TabsTrigger>
            <TabsTrigger value="table">Structured Table</TabsTrigger>
            <TabsTrigger value="analytics">Demand Chart</TabsTrigger>
          </TabsList>

          <TabsContent value="feed" className="space-y-4">
            {hasSession && (loadingHospitals || loading) ? (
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
                  <Radar2Icon className="mb-3 size-8 text-muted-foreground" />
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
                  const isCritical = item.urgency === "critical"
                  const decided =
                    item.optimisticDecision ??
                    item.my_response_status ??
                    undefined
                  const decidedEta =
                    item.optimisticEta !== undefined
                      ? item.optimisticEta
                      : item.my_eta_minutes ?? null
                  const decidedNote =
                    item.optimisticNote !== undefined
                      ? item.optimisticNote
                      : item.my_response_note ?? null
                  const isEditing = Boolean(editingByRequest[item.id])
                  const showForm = !decided || isEditing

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
                                <MapPointIcon className="size-3.5" />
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

                        {decided && !isEditing ? (
                          <Alert
                            variant={
                              decided === "accepted" ? "success" : "warning"
                            }
                            className="py-2.5"
                          >
                            {decided === "accepted" ? (
                              <CheckCircleIcon className="size-4 shrink-0" />
                            ) : (
                              <CloseCircleIcon className="size-4 shrink-0" />
                            )}
                            <div className="text-xs">
                              <span className="font-semibold uppercase">
                                {decided}
                              </span>
                              {decided === "accepted" &&
                                decidedEta !== null && (
                                  <span> &middot; ETA {decidedEta} min</span>
                                )}
                              {decidedNote && (
                                <span className="block text-muted-foreground">
                                  Note: {decidedNote}
                                </span>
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
                                value={
                                  etaByRequest[item.id] ??
                                  (decidedEta !== null
                                    ? String(decidedEta)
                                    : "20")
                                }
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
                                placeholder="e.g. Stock reserved or reason if declined"
                                value={
                                  noteByRequest[item.id] ?? decidedNote ?? ""
                                }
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
                        <div className="flex flex-wrap items-center gap-2">
                          {showForm ? (
                            <>
                              <Button
                                type="button"
                                size="sm"
                                onClick={() =>
                                  void handleRespond(item.id, "accepted")
                                }
                                disabled={item.submitting}
                                className="bg-emerald-600 text-white hover:bg-emerald-700"
                              >
                                <CheckCircleIcon className="size-3.5" />
                                Accept
                              </Button>
                              <Button
                                type="button"
                                size="sm"
                                variant="outline"
                                onClick={() =>
                                  void handleRespond(item.id, "declined")
                                }
                                disabled={item.submitting}
                              >
                                <CloseCircleIcon className="size-3.5" />
                                Decline
                              </Button>
                              {isEditing && (
                                <Button
                                  type="button"
                                  size="sm"
                                  variant="ghost"
                                  onClick={() =>
                                    setEditingByRequest((prev) => ({
                                      ...prev,
                                      [item.id]: false,
                                    }))
                                  }
                                >
                                  Cancel
                                </Button>
                              )}
                            </>
                          ) : (
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              disabled={item.submitting}
                              onClick={() => {
                                setEtaByRequest((prev) => ({
                                  ...prev,
                                  [item.id]:
                                    prev[item.id] ??
                                    (decidedEta !== null
                                      ? String(decidedEta)
                                      : "20"),
                                }))
                                setNoteByRequest((prev) => ({
                                  ...prev,
                                  [item.id]:
                                    prev[item.id] ?? decidedNote ?? "",
                                }))
                                setEditingByRequest((prev) => ({
                                  ...prev,
                                  [item.id]: true,
                                }))
                              }}
                            >
                              <PenIcon className="size-3.5" />
                              Edit Decision
                            </Button>
                          )}
                        </div>

                        <Link
                          href={`/requests/${item.id}`}
                          className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
                        >
                          <ClockCircleIcon className="size-3.5" />
                          Timeline & Map
                          <ArrowRightIcon className="size-3" />
                        </Link>
                      </CardFooter>
                    </Card>
                  )
                })}
              </div>
            )}
          </TabsContent>

          <TabsContent value="table">
            <Card>
              <CardHeader>
                <CardTitle>Incoming Emergency Requests</CardTitle>
                <CardDescription>
                  Structured overview of broadcasts reaching{" "}
                  {activeHospital?.name ?? "your hospital"}
                </CardDescription>
              </CardHeader>
              <CardContent>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Resource</TableHead>
                      <TableHead>Hospital</TableHead>
                      <TableHead>Urgency</TableHead>
                      <TableHead>Distance</TableHead>
                      <TableHead>Ring</TableHead>
                      <TableHead>Status</TableHead>
                      <TableHead className="text-right">Details</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {items.length === 0 ? (
                      <TableRow>
                        <TableCell
                          colSpan={7}
                          className="h-24 text-center text-muted-foreground"
                        >
                          No open incoming requests.
                        </TableCell>
                      </TableRow>
                    ) : (
                      items.map((item) => (
                        <TableRow key={item.id}>
                          <TableCell className="font-medium">
                            {item.quantity}x {item.resource_name}
                          </TableCell>
                          <TableCell>{item.hospital_name}</TableCell>
                          <TableCell>
                            <UrgencyBadge urgency={item.urgency} />
                          </TableCell>
                          <TableCell className="font-mono text-xs">
                            {item.distance_km !== null &&
                            item.distance_km !== undefined
                              ? `${item.distance_km} km`
                              : "—"}
                          </TableCell>
                          <TableCell className="font-mono text-xs">
                            {item.current_radius_km} km
                          </TableCell>
                          <TableCell>
                            <StatusBadge status={item.status} />
                          </TableCell>
                          <TableCell className="text-right">
                            <Link
                              href={`/requests/${item.id}`}
                              className="text-xs font-medium text-primary hover:underline"
                            >
                              Timeline & Map
                            </Link>
                          </TableCell>
                        </TableRow>
                      ))
                    )}
                  </TableBody>
                </Table>
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="analytics">
            <ChartAreaInteractive requests={items} />
          </TabsContent>
        </Tabs>
      </div>
    </AppShell>
  )
}
