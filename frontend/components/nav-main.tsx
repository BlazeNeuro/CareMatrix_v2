"use client"

import Link from "next/link"
import { usePathname } from "next/navigation"
import { AddCircleIcon } from "@solar-icons/react/linear/add-circle"
import { Pulse2Icon } from "@solar-icons/react/linear/pulse-2"

import { Button } from "@/components/ui/button"
import {
  SidebarGroup,
  SidebarGroupContent,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
} from "@/components/ui/sidebar"

export function NavMain({
  items,
}: {
  items: {
    title: string
    url: string
    icon?: React.ReactNode
  }[]
}) {
  const pathname = usePathname()

  return (
    <SidebarGroup>
      <SidebarGroupContent className="flex flex-col gap-2">
        <SidebarMenu>
          <SidebarMenuItem className="flex items-center gap-2">
            <SidebarMenuButton
              tooltip="Raise Emergency Request"
              className="min-w-8 bg-emerald-600 text-white duration-200 ease-linear hover:bg-emerald-700 hover:text-white active:bg-emerald-700 active:text-white"
              render={<Link href="/requests/new" />}
            >
              <AddCircleIcon />
              <span>Raise Request</span>
            </SidebarMenuButton>
            <Button
              size="icon"
              className="size-8 group-data-[collapsible=icon]:opacity-0"
              variant="outline"
              nativeButton={false}
              render={<Link href="/dashboard" aria-label="Live Feed" />}
            >
              <Pulse2Icon />
              <span className="sr-only">Live Feed</span>
            </Button>
          </SidebarMenuItem>
        </SidebarMenu>
        <SidebarMenu>
          {items.map((item) => {
            const isActive =
              pathname === item.url ||
              (item.url !== "/dashboard" && pathname.startsWith(item.url))
            return (
              <SidebarMenuItem key={item.title}>
                <SidebarMenuButton
                  tooltip={item.title}
                  isActive={isActive}
                  render={<Link href={item.url} />}
                >
                  {item.icon}
                  <span>{item.title}</span>
                </SidebarMenuButton>
              </SidebarMenuItem>
            )
          })}
        </SidebarMenu>
      </SidebarGroupContent>
    </SidebarGroup>
  )
}
