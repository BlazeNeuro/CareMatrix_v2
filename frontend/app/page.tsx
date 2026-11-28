import {
  ActivityIcon,
  ArrowRightIcon,
  HospitalIcon,
  Link2Icon,
  ShieldCheckIcon,
  UsersIcon,
} from "lucide-react";
import Link from "next/link";

import GradientASCII from "@/components/GradientASCII";
import { Button } from "@/components/ui/button";

const FEATURES = [
  {
    title: "Spatial Broadcast Engine",
    description:
      "Automatically alerts nearby verified hospitals within expanding 5 → 25 km PostGIS rings.",
    icon: ActivityIcon,
    href: "/dashboard",
  },
  {
    title: "10-Digit UID Linking",
    description:
      "Enter a patient's 10-digit UID to trigger a real-time confirmation popup on their Android app.",
    icon: Link2Icon,
    href: "/patients",
  },
  {
    title: "DPDP Consent & FHIR Records",
    description:
      "View consented patient histories and attach PDF or image clinical reports under India residency.",
    icon: ShieldCheckIcon,
    href: "/privacy",
  },
];

export default function HomePage() {
  return (
    <div className="relative min-h-screen overflow-hidden bg-[#050816] text-slate-50">
      <div className="fixed inset-0 z-0">
        <GradientASCII
          colors={["#1e3fd8", "#f6f8ff", "#a5d8ff", "#38bdf8"]}
          shape="horizon"
          characters=" =+xX0S8#@"
          cellSize={18}
          density={0.8}
        />
      </div>

      <div className="pointer-events-none relative z-10 mx-auto flex min-h-screen max-w-6xl flex-col justify-between px-6 py-8 sm:px-10">
        <header className="pointer-events-auto flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-white/15 bg-slate-950/55 px-5 py-3.5 backdrop-blur-md">
          <Link href="/" className="flex items-center gap-2.5 font-semibold">
            <span className="flex size-8 items-center justify-center rounded-lg bg-blue-600 text-white">
              <HospitalIcon className="size-4" />
            </span>
            <span className="text-base tracking-tight">MediLink</span>
            <span className="hidden rounded-full border border-sky-400/30 bg-sky-400/10 px-2.5 py-0.5 text-[11px] font-medium text-sky-200 sm:inline-block">
              ABDM + DPDP Ready
            </span>
          </Link>

          <nav className="flex flex-wrap items-center gap-2">
            <Link href="/dashboard">
              <Button
                variant="ghost"
                className="text-slate-200 hover:bg-white/10 hover:text-white"
              >
                Dashboard
              </Button>
            </Link>
            <Link href="/patients">
              <Button
                variant="ghost"
                className="text-slate-200 hover:bg-white/10 hover:text-white"
              >
                Patients
              </Button>
            </Link>
            <Link href="/login">
              <Button
                variant="outline"
                className="border-white/20 bg-white/5 text-white hover:bg-white/15"
              >
                Sign In
              </Button>
            </Link>
            <Link href="/register">
              <Button className="bg-blue-600 text-white hover:bg-blue-500">
                Register Hospital
              </Button>
            </Link>
          </nav>
        </header>

        <main className="my-auto py-14 sm:py-20">
          <div className="max-w-3xl space-y-6">
            <div className="inline-flex items-center gap-2 rounded-full border border-sky-300/30 bg-slate-950/60 px-3.5 py-1 text-xs font-medium text-sky-200 backdrop-blur-md">
              <UsersIcon className="size-3.5" />
              Inter-Hospital Emergency Coordination &amp; Patient Record Exchange
            </div>

            <h1 className="text-4xl font-bold tracking-tight text-white drop-shadow-sm sm:text-6xl">
              Coordinate critical care across hospitals in real time.
            </h1>

            <p className="max-w-2xl text-base leading-relaxed text-slate-200 sm:text-lg">
              Broadcast anonymized emergency resource requests across nearby
              verified hospitals, link patients securely via 10-digit UID
              consent popups, and share FHIR diagnostic PDFs &amp; imaging
              records under DPDP Act 2023 compliance.
            </p>

            <div className="pointer-events-auto flex flex-wrap items-center gap-3 pt-2">
              <Link href="/dashboard">
                <Button
                  size="lg"
                  className="gap-2 bg-blue-600 text-white hover:bg-blue-500"
                >
                  Open Command Center
                  <ArrowRightIcon className="size-4" />
                </Button>
              </Link>
              <Link href="/patients">
                <Button
                  size="lg"
                  variant="outline"
                  className="gap-2 border-white/25 bg-slate-950/60 text-white backdrop-blur-md hover:bg-white/15"
                >
                  <Link2Icon className="size-4" />
                  Link Patient by 10-Digit UID
                </Button>
              </Link>
            </div>
          </div>

          <section className="pointer-events-auto mt-14 grid gap-4 md:grid-cols-3">
            {FEATURES.map((feature) => {
              const Icon = feature.icon;
              return (
                <Link
                  key={feature.title}
                  href={feature.href}
                  className="group rounded-2xl border border-white/15 bg-slate-950/60 p-5 backdrop-blur-md transition-colors hover:border-sky-300/40 hover:bg-slate-900/75"
                >
                  <div className="mb-3 inline-flex size-9 items-center justify-center rounded-lg bg-blue-500/20 text-sky-300">
                    <Icon className="size-4" />
                  </div>
                  <h2 className="text-sm font-semibold text-white">
                    {feature.title}
                  </h2>
                  <p className="mt-1.5 text-xs leading-relaxed text-slate-300">
                    {feature.description}
                  </p>
                </Link>
              );
            })}
          </section>
        </main>

        <footer className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-300/80">
          <span>MediLink CareMatrix v2</span>
          <span>Move cursor or click background for ASCII wave interaction</span>
        </footer>
      </div>
    </div>
  );
}
