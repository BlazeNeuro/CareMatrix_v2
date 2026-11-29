"use client";

import { CloseIcon } from "@solar-icons/react/linear/close";
import { DangerTriangleIcon } from "@solar-icons/react/linear/danger-triangle";
import { VolumeCrossIcon } from "@solar-icons/react/linear/volume-cross";
import { VolumeLoudIcon } from "@solar-icons/react/linear/volume-loud";

import { Button } from "@/components/ui/button";

interface CriticalAlertBannerProps {
  activeCount: number;
  latestMessage: string | null;
  soundEnabled: boolean;
  onToggleSound: () => void;
  onDismiss: () => void;
}

export function CriticalAlertBanner({
  activeCount,
  latestMessage,
  soundEnabled,
  onToggleSound,
  onDismiss,
}: CriticalAlertBannerProps) {
  if (activeCount === 0 && !latestMessage) {
    return null;
  }

  return (
    <div
      role="alert"
      aria-live="assertive"
      className="relative flex flex-col gap-3 rounded-xl border-2 border-red-500 bg-red-600/95 px-4 py-3 text-white shadow-lg sm:flex-row sm:items-center sm:justify-between"
    >
      <div className="flex items-start gap-3">
        <span className="relative mt-0.5 flex h-3 w-3 shrink-0">
          <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-white opacity-80" />
          <span className="relative inline-flex h-3 w-3 rounded-full bg-white" />
        </span>
        <div>
          <p className="flex items-center gap-1.5 text-sm font-bold tracking-wide uppercase">
            <DangerTriangleIcon className="h-4 w-4" />
            Critical Incoming Alert ({activeCount})
          </p>
          <p className="text-sm text-red-50">
            {latestMessage ??
              "High-priority emergency request requires immediate hospital response."}
          </p>
        </div>
      </div>

      <div className="flex items-center gap-2 self-end sm:self-auto">
        <Button
          type="button"
          size="sm"
          variant="secondary"
          onClick={onToggleSound}
          className="bg-white/15 text-white hover:bg-white/25"
        >
          {soundEnabled ? (
            <>
              <VolumeLoudIcon className="h-3.5 w-3.5" />
              Sound On
            </>
          ) : (
            <>
              <VolumeCrossIcon className="h-3.5 w-3.5" />
              Muted
            </>
          )}
        </Button>
        <Button
          type="button"
          size="icon-sm"
          variant="ghost"
          onClick={onDismiss}
          aria-label="Dismiss critical banner"
          className="text-white hover:bg-white/20 hover:text-white"
        >
          <CloseIcon className="h-4 w-4" />
        </Button>
      </div>
    </div>
  );
}
