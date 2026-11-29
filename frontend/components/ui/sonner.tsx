"use client"

import { useTheme } from "next-themes"
import { Toaster as Sonner, type ToasterProps } from "sonner"
import { CheckCircleIcon } from "@solar-icons/react/linear/check-circle"
import { DangerCircleIcon } from "@solar-icons/react/linear/danger-circle"
import { DangerTriangleIcon } from "@solar-icons/react/linear/danger-triangle"
import { InfoCircleIcon } from "@solar-icons/react/linear/info-circle"
import { LoaderIcon } from "@solar-icons/react/linear/loader"

const Toaster = ({ ...props }: ToasterProps) => {
  const { theme = "system" } = useTheme()

  return (
    <Sonner
      theme={theme as ToasterProps["theme"]}
      className="toaster group"
      icons={{
        success: (
          <CheckCircleIcon className="size-4" />
        ),
        info: (
          <InfoCircleIcon className="size-4" />
        ),
        warning: (
          <DangerTriangleIcon className="size-4" />
        ),
        error: (
          <DangerCircleIcon className="size-4" />
        ),
        loading: (
          <LoaderIcon className="size-4 animate-spin" />
        ),
      }}
      style={
        {
          "--normal-bg": "var(--popover)",
          "--normal-text": "var(--popover-foreground)",
          "--normal-border": "var(--border)",
          "--border-radius": "var(--radius)",
        } as React.CSSProperties
      }
      toastOptions={{
        classNames: {
          toast: "cn-toast",
        },
      }}
      {...props}
    />
  )
}

export { Toaster }
