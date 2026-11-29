"use client"

import { Suspense } from "react"
import Link from "next/link"
import { usePathname } from "next/navigation"
import { Logout2Icon } from "@solar-icons/react/linear/logout-2"
import { VolumeCrossIcon } from "@solar-icons/react/linear/volume-cross"
import { VolumeLoudIcon } from "@solar-icons/react/linear/volume-loud"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Select } from "@/components/ui/input"
import { Separator } from "@/components/ui/separator"
import { SidebarTrigger } from "@/components/ui/sidebar"
import { useHospitalSession } from "@/lib/hospital-session"
import { cn } from "@/lib/utils"

function resolvePageTitle(pathname: string): string {
  if (pathname.startsWith("/requests/new")) {
    return "Raise Emergency Request"
  }
  if (pathname.startsWith("/requests/")) {
    return "Request Timeline & Radius Map"
  }
  if (pathname.startsWith("/patients")) {
    return "Patient Link & Medical Reports"
  }
  if (pathname.startsWith("/history")) {
    return "Request History"
  }
  if (pathname.startsWith("/developer")) {
    return "HIS Developer Keys"
  }
  if (pathname.startsWith("/privacy")) {
    return "DPDP Consents & Erasure"
  }
  return "Hospital Command Center"
}

function HeaderPageTitle() {
  const pathname = usePathname()
  return (
    <h1 className="truncate text-sm font-semibold sm:text-base">
      {resolvePageTitle(pathname)}
    </h1>
  )
}

export function SiteHeader({
  wsStatus,
}: {
  wsStatus?: "connected" | "connecting" | "disconnected"
}) {
  const {
    hospitals,
    activeHospital,
    setActiveHospitalId,
    staffEmail,
    soundEnabled,
    setSoundEnabled,
    signOut,
  } = useHospitalSession()

  return (
    <header className="flex h-(--header-height) shrink-0 items-center gap-2 border-b bg-background/95 backdrop-blur transition-[width,height] ease-linear group-has-data-[collapsible=icon]/sidebar-wrapper:h-(--header-height)">
      <div className="flex w-full items-center justify-between gap-2 px-4 lg:px-6">
        <div className="flex min-w-0 items-center gap-1 lg:gap-2">
          <SidebarTrigger className="-ml-1" />
          <Separator
            orientation="vertical"
            className="mx-2 h-4 data-vertical:self-auto"
          />
          <Suspense
            fallback={
              <h1 className="truncate text-sm font-semibold sm:text-base">
                MediLink
              </h1>
            }
          >
            <HeaderPageTitle />
          </Suspense>
        </div>

        <div className="flex items-center gap-2">
          {wsStatus && (
            <Badge
              variant={
                wsStatus === "connected"
                  ? "success"
                  : wsStatus === "connecting"
                    ? "medium"
                    : "muted"
              }
              className="hidden sm:inline-flex gap-1.5"
            >
              <span
                className={cn(
                  "size-2 rounded-full",
                  wsStatus === "connected"
                    ? "bg-emerald-600"
                    : wsStatus === "connecting"
                      ? "bg-amber-500 animate-pulse"
                      : "bg-zinc-400"
                )}
              />
              {wsStatus === "connected"
                ? "WS Live"
                : wsStatus === "connecting"
                  ? "Connecting"
                  : "WS Offline"}
            </Badge>
          )}

          {hospitals.length > 0 && (
            <Select
              aria-label="Active hospital"
              value={activeHospital?.id ?? ""}
              onChange={(e) => setActiveHospitalId(e.target.value)}
              className="h-8 w-36 sm:w-56 text-xs"
            >
              {hospitals.map((h) => (
                <option key={h.id} value={h.id}>
                  {h.name}
                </option>
              ))}
            </Select>
          )}

          <Button
            type="button"
            size="icon-sm"
            variant="outline"
            aria-label={
              soundEnabled
                ? "Mute critical alerts"
                : "Enable critical alert sound"
            }
            title={
              soundEnabled
                ? "Critical alert sound enabled"
                : "Critical alert sound muted"
            }
            onClick={() => setSoundEnabled(!soundEnabled)}
          >
            {soundEnabled ? (
              <VolumeLoudIcon className="size-4 text-emerald-600" />
            ) : (
              <VolumeCrossIcon className="size-4 text-muted-foreground" />
            )}
          </Button>

          {staffEmail ? (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={signOut}
              className="text-xs"
              nativeButton={false}
              render={<Link href="/login" />}
            >
              <Logout2Icon className="size-3.5" />
              <span className="hidden md:inline">Sign out</span>
            </Button>
          ) : (
            <div className="flex items-center gap-1.5">
              <Button
                type="button"
                size="sm"
                variant="default"
                className="text-xs"
                nativeButton={false}
                render={<Link href="/register" />}
              >
                Register
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="hidden sm:inline-flex text-xs"
                nativeButton={false}
                render={<Link href="/login" />}
              >
                Login
              </Button>
            </div>
          )}
        </div>
      </div>
    </header>
  )
}
