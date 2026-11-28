"use client"

import * as React from "react"
import { Suspense } from "react"
import Link from "next/link"
import {
  ActivityIcon,
  BookOpenIcon,
  HistoryIcon,
  HospitalIcon,
  KeyRoundIcon,
  LogInIcon,
  PlusCircleIcon,
  ShieldCheckIcon,
  UserPlusIcon,
  UsersIcon,
} from "lucide-react"

import { NavMain } from "@/components/nav-main"
import { NavSecondary } from "@/components/nav-secondary"
import { NavUser } from "@/components/nav-user"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
} from "@/components/ui/sidebar"
import { getApiBaseUrl } from "@/lib/api/client"
import { useHospitalSession } from "@/lib/hospital-session"

const NAV_MAIN = [
  {
    title: "Live Feed",
    url: "/dashboard",
    icon: <ActivityIcon />,
  },
  {
    title: "New Request",
    url: "/requests/new",
    icon: <PlusCircleIcon />,
  },
  {
    title: "Patients",
    url: "/patients",
    icon: <UsersIcon />,
  },
  {
    title: "Request History",
    url: "/history",
    icon: <HistoryIcon />,
  },
  {
    title: "HIS API Keys",
    url: "/developer",
    icon: <KeyRoundIcon />,
  },
  {
    title: "DPDP Consents",
    url: "/privacy",
    icon: <ShieldCheckIcon />,
  },
]

export function AppSidebar({ ...props }: React.ComponentProps<typeof Sidebar>) {
  const { activeHospital, staffEmail, accessToken, signOut } =
    useHospitalSession()

  const navSecondary = [
    {
      title: "Register Hospital",
      url: "/register",
      icon: <UserPlusIcon />,
    },
    {
      title: "Hospital Sign In",
      url: "/login",
      icon: <LogInIcon />,
    },
    {
      title: "API Docs (Swagger)",
      url: `${getApiBaseUrl()}/docs`,
      icon: <BookOpenIcon />,
      external: true,
    },
  ]

  return (
    <Sidebar collapsible="offcanvas" {...props}>
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton
              size="lg"
              className="data-[slot=sidebar-menu-button]:p-1.5!"
              render={<Link href="/dashboard" />}
            >
              <span className="flex size-8 items-center justify-center rounded-lg bg-emerald-600 text-white">
                <HospitalIcon className="size-4" />
              </span>
              <div className="grid flex-1 text-left text-sm leading-tight">
                <span className="truncate font-semibold">MediLink</span>
                <span className="truncate text-[11px] text-muted-foreground">
                  DPDP India &middot; ap-south-1
                </span>
              </div>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent>
        <Suspense fallback={null}>
          <NavMain items={NAV_MAIN} />
          <NavSecondary items={navSecondary} className="mt-auto" />
        </Suspense>
      </SidebarContent>
      <SidebarFooter>
        <NavUser
          hospitalName={activeHospital?.name ?? "No Hospital Selected"}
          email={staffEmail}
          isAuthenticated={Boolean(accessToken || staffEmail)}
          onSignOut={signOut}
        />
      </SidebarFooter>
    </Sidebar>
  )
}
