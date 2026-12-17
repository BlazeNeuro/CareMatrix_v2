"use client";

import { useEffect, useRef, useState } from "react";

import { getWsBaseUrl, type LiveAlertMessage } from "@/lib/api/client";

export type WsConnectionStatus = "connected" | "connecting" | "disconnected";

interface UseHospitalWebSocketOptions {
  hospitalId?: string | null;
  accessToken?: string | null;
  onMessage?: (message: LiveAlertMessage) => void;
  onReconnect?: () => void;
}

/**
 * Subscribe to the authenticated per-hospital WebSocket channel for live alerts
 * and network-wide feed synchronization events.
 */
export function useHospitalWebSocket({
  hospitalId,
  accessToken,
  onMessage,
  onReconnect,
}: UseHospitalWebSocketOptions): WsConnectionStatus {
  const [wsStatus, setWsStatus] = useState<WsConnectionStatus>("disconnected");
  const onMessageRef = useRef(onMessage);
  const onReconnectRef = useRef(onReconnect);

  useEffect(() => {
    onMessageRef.current = onMessage;
  }, [onMessage]);

  useEffect(() => {
    onReconnectRef.current = onReconnect;
  }, [onReconnect]);

  useEffect(() => {
    if (!hospitalId || !accessToken) {
      return;
    }

    let closedByUser = false;
    let ws: WebSocket | null = null;
    let heartbeatTimer: number | null = null;
    let reconnectTimer: number | null = null;
    let hasConnectedOnce = false;

    function connect() {
      if (closedByUser) {
        return;
      }
      setWsStatus("connecting");
      const tokenQuery = accessToken
        ? `?token=${encodeURIComponent(accessToken)}`
        : "";
      const url = `${getWsBaseUrl()}/ws/hospitals/${hospitalId}${tokenQuery}`;
      ws = new WebSocket(url);

      ws.onopen = () => {
        setWsStatus("connected");
        if (hasConnectedOnce) {
          onReconnectRef.current?.();
        }
        hasConnectedOnce = true;

        heartbeatTimer = window.setInterval(() => {
          if (ws?.readyState === WebSocket.OPEN) {
            ws.send("ping");
          }
        }, 25000);
      };

      ws.onmessage = (event) => {
        if (event.data === "pong") {
          return;
        }
        try {
          const payload = JSON.parse(String(event.data)) as LiveAlertMessage;
          onMessageRef.current?.(payload);
        } catch {
          // Ignore malformed non-JSON frames
        }
      };

      ws.onclose = () => {
        setWsStatus("disconnected");
        if (heartbeatTimer !== null) {
          window.clearInterval(heartbeatTimer);
          heartbeatTimer = null;
        }
        if (!closedByUser) {
          reconnectTimer = window.setTimeout(connect, 4000);
        }
      };

      ws.onerror = () => {
        setWsStatus("disconnected");
      };
    }

    connect();

    return () => {
      closedByUser = true;
      if (heartbeatTimer !== null) {
        window.clearInterval(heartbeatTimer);
      }
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
      }
      if (ws) {
        ws.close();
      }
      setWsStatus("disconnected");
    };
  }, [hospitalId, accessToken]);

  return hospitalId && accessToken ? wsStatus : "disconnected";
}
