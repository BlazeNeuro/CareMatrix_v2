"use client";

import { useEffect, useRef } from "react";

import type { NotifiedHospital, RequestResponse, RequestUrgency } from "@/lib/api/client";

const RING_STEPS_KM = [5, 10, 25, 50, 100] as const;

interface RequestRadiusMapProps {
  hospitalName: string;
  hospitalLatitude: number;
  hospitalLongitude: number;
  currentRadiusKm: number;
  urgency: RequestUrgency;
  notifiedHospitals: NotifiedHospital[];
  responses: RequestResponse[];
}

export function RequestRadiusMap({
  hospitalName,
  hospitalLatitude,
  hospitalLongitude,
  currentRadiusKm,
  urgency,
  notifiedHospitals,
  responses,
}: RequestRadiusMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let cancelled = false;
    let mapInstance: import("leaflet").Map | null = null;

    async function renderMap() {
      if (!containerRef.current) {
        return;
      }

      const L = (await import("leaflet")).default;
      if (cancelled || !containerRef.current) {
        return;
      }

      mapInstance = L.map(containerRef.current, {
        center: [hospitalLatitude, hospitalLongitude],
        zoom: 12,
        scrollWheelZoom: false,
      });

      L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: "&copy; OpenStreetMap contributors",
        maxZoom: 19,
      }).addTo(mapInstance);

      const responseByHospital = new Map<string, RequestResponse>();
      for (const r of responses) {
        responseByHospital.set(r.responding_hospital_id, r);
      }

      const activeRingColor = urgency === "critical" ? "#dc2626" : "#059669";
      const minStart = urgency === "critical" ? 10 : 5;
      const visibleRings = RING_STEPS_KM.filter(
        (km) => km >= minStart && km <= currentRadiusKm
      );
      if (visibleRings.length === 0) {
        visibleRings.push(currentRadiusKm as (typeof RING_STEPS_KM)[number]);
      }

      let outerBounds: import("leaflet").LatLngBounds | null = null;
      for (const ringKm of visibleRings) {
        const isCurrent = ringKm === currentRadiusKm;
        const circle = L.circle([hospitalLatitude, hospitalLongitude], {
          radius: ringKm * 1000,
          color: isCurrent ? activeRingColor : "#64748b",
          weight: isCurrent ? 2.5 : 1.25,
          dashArray: isCurrent ? undefined : "6 6",
          fillColor: isCurrent ? activeRingColor : "#94a3b8",
          fillOpacity: isCurrent ? 0.1 : 0.03,
        })
          .bindTooltip(`${ringKm} km search ring`, { sticky: true })
          .addTo(mapInstance);

        if (isCurrent) {
          outerBounds = circle.getBounds();
        }
      }

      // Requesting hospital center marker
      L.circleMarker([hospitalLatitude, hospitalLongitude], {
        radius: 8,
        color: "#0f172a",
        weight: 2,
        fillColor: "#2563eb",
        fillOpacity: 1,
      })
        .bindPopup(
          `<strong>${hospitalName}</strong><br/>Requesting Hospital`
        )
        .addTo(mapInstance);

      // Notified hospital markers
      for (const hosp of notifiedHospitals) {
        const resp = responseByHospital.get(hosp.hospital_id);
        const markerColor =
          resp?.status === "accepted"
            ? "#16a34a"
            : resp?.status === "declined"
              ? "#9ca3af"
              : "#f59e0b";
        const statusLabel = resp
          ? `${resp.status.toUpperCase()}${resp.eta_minutes !== null ? ` (ETA ${resp.eta_minutes}m)` : ""}`
          : `NOTIFIED (${hosp.radius_km} km ring)`;

        L.circleMarker([hosp.latitude, hosp.longitude], {
          radius: 7,
          color: "#1e293b",
          weight: 1.5,
          fillColor: markerColor,
          fillOpacity: 0.95,
        })
          .bindPopup(
            `<strong>${hosp.name}</strong><br/>Distance: ${hosp.distance_km} km<br/>Status: ${statusLabel}`
          )
          .addTo(mapInstance);
      }

      if (outerBounds) {
        mapInstance.fitBounds(outerBounds, { padding: [24, 24] });
      }
    }

    void renderMap();

    return () => {
      cancelled = true;
      if (mapInstance) {
        mapInstance.remove();
        mapInstance = null;
      }
    };
  }, [
    hospitalName,
    hospitalLatitude,
    hospitalLongitude,
    currentRadiusKm,
    urgency,
    notifiedHospitals,
    responses,
  ]);

  return (
    <div className="space-y-2">
      <div
        ref={containerRef}
        aria-label="Expanding radius map"
        className="h-80 w-full rounded-xl border border-border bg-slate-100 dark:bg-zinc-900 z-0"
      />
      <div className="flex flex-wrap items-center gap-4 text-xs text-muted-foreground">
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-blue-600" />
          Requester
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-amber-500" />
          Notified
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-emerald-600" />
          Accepted
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-zinc-400" />
          Declined
        </span>
      </div>
    </div>
  );
}
