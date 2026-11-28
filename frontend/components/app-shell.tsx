"use client";

import {
  Activity,
  History,
  Hospital as HospitalIcon,
  KeyRound,
  LogOut,
  PlusCircle,
  ShieldCheck,
  Volume2,
  VolumeX,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, type ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/input";
import { useHospitalSession } from "@/lib/hospital-session";
import { cn } from "cn";

const NAV_ITEMS = [
  { href: "/dashboard", label: "Live Feed", icon: Activity },
  { href: "/requests/new", label: "New Request", icon: PlusCircle },
  { href: "/history", label: "History", icon: History },
  { href: "/developer", label: "HIS Keys", icon: KeyRound },
  { href: "/privacy", label: "DPDP Consents", icon: ShieldCheck },
] as const;

interface AppShellProps {
  children: ReactNode;
  wsStatus?: "connected" | "connecting" | "disconnected";
}

function NavLinks({ mobile = false }: { mobile?: boolean }) {
  const pathname = usePathname();
  return (
    <>
      {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
        const active =
          pathname === href ||
          (href !== "/dashboard" && pathname.startsWith(href));
        return (
          <Link
            key={href}
            href={href}
            className={cn(
              mobile
                ? "flex-1 inline-flex items-center justify-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium whitespace-nowrap"
                : "inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition-colors",
              active
                ? "bg-slate-900 text-white dark:bg-zinc-100 dark:text-zinc-900"
                : mobile
                  ? "text-slate-600 hover:bg-slate-100"
                  : "text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-zinc-400 dark:hover:bg-zinc-800 dark:hover:text-zinc-50"
            )}
          >
            <Icon className={mobile ? "h-3.5 w-3.5" : "h-4 w-4"} />
            {label}
          </Link>
        );
      })}
    </>
  );
}

export function AppShell({ children, wsStatus }: AppShellProps) {
  const {
    hospitals,
    activeHospital,
    setActiveHospitalId,
    staffEmail,
    soundEnabled,
    setSoundEnabled,
    signOut,
  } = useHospitalSession();

  return (
    <div className="min-h-screen flex flex-col bg-slate-50 dark:bg-zinc-950">
      <header className="sticky top-0 z-30 border-b border-border bg-white/95 backdrop-blur dark:bg-zinc-900/95">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-4">
            <Link
              href="/dashboard"
              className="flex items-center gap-2 font-semibold tracking-tight text-slate-900 dark:text-zinc-50"
            >
              <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-600 text-white">
                <HospitalIcon className="h-4 w-4" />
              </span>
              <span className="text-base">MediLink</span>
              <Badge variant="outline" className="hidden sm:inline-flex text-[10px]">
                <ShieldCheck className="mr-1 h-3 w-3 text-emerald-600" />
                DPDP ap-south-1
              </Badge>
            </Link>

            <nav className="hidden md:flex items-center gap-1">
              <Suspense fallback={null}>
                <NavLinks />
              </Suspense>
            </nav>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {wsStatus && (
              <Badge
                variant={
                  wsStatus === "connected"
                    ? "success"
                    : wsStatus === "connecting"
                      ? "medium"
                      : "muted"
                }
                className="gap-1.5"
              >
                <span
                  className={cn(
                    "h-2 w-2 rounded-full",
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
                className="h-8 w-44 sm:w-64 text-xs"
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
              aria-label={soundEnabled ? "Mute critical alerts" : "Enable critical alert sound"}
              title={soundEnabled ? "Critical alert sound enabled" : "Critical alert sound muted"}
              onClick={() => setSoundEnabled(!soundEnabled)}
            >
              {soundEnabled ? (
                <Volume2 className="h-4 w-4 text-emerald-600" />
              ) : (
                <VolumeX className="h-4 w-4 text-muted-foreground" />
              )}
            </Button>

            {staffEmail ? (
              <Link href="/login">
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={signOut}
                  className="text-xs"
                >
                  <LogOut className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">Sign out</span>
                </Button>
              </Link>
            ) : (
              <Link href="/login">
                <Button type="button" size="sm" variant="outline" className="text-xs">
                  Login
                </Button>
              </Link>
            )}
          </div>
        </div>

        {/* Mobile bottom-row nav */}
        <nav className="flex md:hidden border-t border-border px-2 py-1.5 gap-1 overflow-x-auto">
          <Suspense fallback={null}>
            <NavLinks mobile />
          </Suspense>
        </nav>
      </header>

      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6">
        {children}
      </main>
    </div>
  );
}
