import { ArrowRightIcon } from "@solar-icons/react/linear/arrow-right";
import { LinkMinimalistic2Icon } from "@solar-icons/react/linear/link-minimalistic-2";
import { Pulse2Icon } from "@solar-icons/react/linear/pulse-2";
import { ShieldCheckIcon } from "@solar-icons/react/linear/shield-check";
import Link from "next/link";

import GradientASCII from "@/components/GradientASCII";
import { HomeNavbar } from "@/components/home-navbar";
import { Button } from "@/components/ui/button";

const FEATURES = [
  {
    title: "Spatial Broadcast Engine",
    description:
      "Automatically alerts nearby verified hospitals within expanding 5 → 25 km PostGIS rings.",
    icon: Pulse2Icon,
    href: "/dashboard",
  },
  {
    title: "10-Digit UID Linking",
    description:
      "Enter a patient's 10-digit UID to trigger a real-time confirmation popup on their Android app.",
    icon: LinkMinimalistic2Icon,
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

      <div className="pointer-events-none relative z-10 mx-auto flex min-h-screen max-w-6xl flex-col justify-between px-4 py-6 sm:px-10 sm:py-8">
        <HomeNavbar />

        <main className="my-auto py-14 sm:py-20">
          <div className="max-w-3xl space-y-6">

            <h1 className="text-4xl font-bold tracking-tight text-white drop-shadow-sm sm:text-6xl">
              Coordinate critical care across hospitals in real time.
            </h1>

            <p className="max-w-2xl text-base leading-relaxed text-slate-200 sm:text-lg">
              Broadcast anonymized emergency resource requests across nearby
              verified hospitals, link patients securely via 10-digit UID
              consent popups, and share FHIR diagnostic PDFs &amp; imaging
              records under DPDP Act 2023 compliance.
            </p>

            <div className="pointer-events-auto flex flex-col items-stretch gap-3 pt-2 sm:flex-row sm:flex-wrap sm:items-center">
              <Link href="/dashboard" className="w-full sm:w-auto">
                <Button
                  size="lg"
                  className="h-10 w-full gap-2 rounded-full bg-blue-600 px-6 text-white hover:bg-blue-500 sm:w-auto"
                >
                  Open Command Center
                  <ArrowRightIcon className="size-4" />
                </Button>
              </Link>
              <Link href="/patients" className="w-full sm:w-auto">
                <Button
                  size="lg"
                  variant="outline"
                  className="h-10 w-full gap-2 rounded-full border-white/25 bg-slate-950/60 px-6 text-white backdrop-blur-md hover:bg-white/15 sm:w-auto"
                >
                  <LinkMinimalistic2Icon className="size-4" />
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
          <span>© 2026 BlazeNeuro. All rights reserved.</span>
        </footer>
      </div>
    </div>
  );
}
