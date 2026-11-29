"use client"

import Link from "next/link"
import { HospitalIcon } from "@solar-icons/react/linear/hospital"
import { KeyIcon } from "@solar-icons/react/linear/key"
import { Login2Icon } from "@solar-icons/react/linear/login-2"
import { Logout2Icon } from "@solar-icons/react/linear/logout-2"
import { MenuDotsVerticalIcon } from "@solar-icons/react/linear/menu-dots-vertical"
import { ShieldCheckIcon } from "@solar-icons/react/linear/shield-check"
import { UserPlusIcon } from "@solar-icons/react/linear/user-plus"

import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "@/components/ui/sidebar"

export function NavUser({
  hospitalName,
  email,
  isAuthenticated,
  onSignOut,
}: {
  hospitalName: string
  email: string | null
  isAuthenticated: boolean
  onSignOut: () => void
}) {
  const { isMobile } = useSidebar()
  const initials = hospitalName
    .split(/\s+/)
    .slice(0, 2)
    .map((word) => word[0]?.toUpperCase() ?? "")
    .join("") || "ML"

  return (
    <SidebarMenu>
      <SidebarMenuItem>
        <DropdownMenu>
          <DropdownMenuTrigger
            render={
              <SidebarMenuButton size="lg" className="aria-expanded:bg-muted" />
            }
          >
            <Avatar className="size-8 rounded-lg">
              <AvatarFallback className="rounded-lg bg-emerald-600 text-xs font-semibold text-white">
                {initials}
              </AvatarFallback>
            </Avatar>
            <div className="grid flex-1 text-left text-sm leading-tight">
              <span className="truncate font-medium">{hospitalName}</span>
              <span className="truncate text-xs text-foreground/70">
                {email ?? "Not signed in"}
              </span>
            </div>
            <MenuDotsVerticalIcon className="ml-auto size-4" />
          </DropdownMenuTrigger>
          <DropdownMenuContent
            className="min-w-60"
            side={isMobile ? "bottom" : "right"}
            align="end"
            sideOffset={4}
          >
            <DropdownMenuGroup>
              <DropdownMenuLabel className="p-0 font-normal">
                <div className="flex items-center gap-2 px-1 py-1.5 text-left text-sm">
                  <Avatar className="size-8 rounded-lg">
                    <AvatarFallback className="rounded-lg bg-emerald-600 text-xs font-semibold text-white">
                      {initials}
                    </AvatarFallback>
                  </Avatar>
                  <div className="grid flex-1 text-left text-sm leading-tight">
                    <span className="truncate font-medium">{hospitalName}</span>
                    <span className="truncate text-xs text-muted-foreground">
                      {email ?? "Register or sign in to act"}
                    </span>
                  </div>
                </div>
              </DropdownMenuLabel>
            </DropdownMenuGroup>
            <DropdownMenuSeparator />
            <DropdownMenuGroup>
              <DropdownMenuItem render={<Link href="/register" />}>
                <UserPlusIcon />
                Register Hospital
              </DropdownMenuItem>
              <DropdownMenuItem render={<Link href="/login" />}>
                <HospitalIcon />
                Switch / Sign In Hospital
              </DropdownMenuItem>
              <DropdownMenuItem render={<Link href="/developer" />}>
                <KeyIcon />
                HIS API Keys
              </DropdownMenuItem>
              <DropdownMenuItem render={<Link href="/privacy" />}>
                <ShieldCheckIcon />
                DPDP Consents
              </DropdownMenuItem>
            </DropdownMenuGroup>
            <DropdownMenuSeparator />
            {isAuthenticated ? (
              <DropdownMenuItem onClick={onSignOut}>
                <Logout2Icon />
                Sign out
              </DropdownMenuItem>
            ) : (
              <DropdownMenuItem render={<Link href="/login" />}>
                <Login2Icon />
                Sign in
              </DropdownMenuItem>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      </SidebarMenuItem>
    </SidebarMenu>
  )
}
