"use client";

import { useEffect, useRef, useState } from "react";
import { CloseIcon } from "@solar-icons/react/linear/close";
import { HamburgerMenuIcon } from "@solar-icons/react/linear/hamburger-menu";
import { HospitalIcon } from "@solar-icons/react/linear/hospital";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

type NavItem = {
  href: string;
  label: string;
  tone: "ghost" | "outline" | "primary";
};

const NAV_ITEMS: NavItem[] = [
  { href: "/dashboard", label: "Dashboard", tone: "ghost" },
  { href: "/patients", label: "Patients", tone: "ghost" },
  { href: "/login", label: "Sign In", tone: "outline" },
  { href: "/register", label: "Register Hospital", tone: "primary" },
];

const TONE_CLASSES: Record<NavItem["tone"], string> = {
  ghost: "text-slate-200 hover:bg-white/10 hover:text-white",
  outline: "border-white/20 bg-white/5 text-white hover:bg-white/15",
  primary: "bg-blue-600 text-white hover:bg-blue-500",
};

export function HomeNavbar() {
  const [menuOpen, setMenuOpen] = useState(false);
  const headerRef = useRef<HTMLElement>(null);

  useEffect(() => {
    if (!menuOpen) return;

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setMenuOpen(false);
      }
    };

    const handlePointerDown = (event: PointerEvent) => {
      if (
        headerRef.current &&
        !headerRef.current.contains(event.target as Node)
      ) {
        setMenuOpen(false);
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    window.addEventListener("pointerdown", handlePointerDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      window.removeEventListener("pointerdown", handlePointerDown);
    };
  }, [menuOpen]);

  const renderNavLinks = (isMobile: boolean) =>
    NAV_ITEMS.map((item) => (
      <Link
        key={item.href}
        href={item.href}
        onClick={isMobile ? () => setMenuOpen(false) : undefined}
        className={isMobile ? "w-full" : undefined}
      >
        <Button
          variant={item.tone === "primary" ? "default" : item.tone}
          className={cn(
            "rounded-full px-4",
            TONE_CLASSES[item.tone],
            isMobile && "h-10 w-full justify-center"
          )}
        >
          {item.label}
        </Button>
      </Link>
    ));

  return (
    <header ref={headerRef} className="pointer-events-auto relative z-20">
      <div className="flex items-center justify-between gap-4 rounded-full border border-white/15 bg-slate-950/55 px-4 py-2.5 backdrop-blur-md sm:px-5 sm:py-3.5">
        <Link
          href="/"
          className="flex items-center gap-2.5 font-semibold"
          onClick={() => setMenuOpen(false)}
        >
          <span className="flex size-8 items-center justify-center rounded-full bg-blue-600 text-white">
            <HospitalIcon className="size-4" />
          </span>
          <span className="text-base tracking-tight">CareMatrix</span>
        </Link>

        <nav aria-label="Primary" className="hidden items-center gap-2 md:flex">
          {renderNavLinks(false)}
        </nav>

        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label={menuOpen ? "Close navigation menu" : "Open navigation menu"}
          aria-expanded={menuOpen}
          aria-controls="home-mobile-nav"
          onClick={() => setMenuOpen((prev) => !prev)}
          className="rounded-full text-slate-200 hover:bg-white/10 hover:text-white md:hidden"
        >
          {menuOpen ? (
            <CloseIcon className="size-5" />
          ) : (
            <HamburgerMenuIcon className="size-5" />
          )}
        </Button>
      </div>

      {menuOpen && (
        <nav
          id="home-mobile-nav"
          aria-label="Mobile navigation"
          className="absolute inset-x-0 top-full mt-2 flex flex-col gap-2 rounded-3xl border border-white/15 bg-slate-950/90 p-3 shadow-2xl backdrop-blur-xl md:hidden"
        >
          {renderNavLinks(true)}
        </nav>
      )}
    </header>
  );
}
