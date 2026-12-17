import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import DashboardPage from "@/app/dashboard/page";
import HistoryPage from "@/app/history/page";
import { CriticalAlertBanner } from "@/components/critical-alert-banner";
import { RequestTimeline } from "@/components/request-timeline";
import * as apiClient from "@/lib/api/client";
import { playCriticalAlertSound } from "@/lib/critical-alert";

vi.mock("next/navigation", () => ({
  usePathname: () => "/dashboard",
  useRouter: () => ({ push: vi.fn() }),
  useParams: () => ({ id: "req-1" }),
}));

vi.mock("@/lib/hospital-session", () => ({
  useHospitalSession: () => ({
    hospitals: [
      {
        id: "hosp-1",
        name: "AIIMS Delhi (Demo)",
        registration_no: "DL-001",
        address: "Ansari Nagar",
        verified: true,
        contact: "+91-11-26588500",
        latitude: 28.5672,
        longitude: 77.21,
        created_at: "2026-11-28T00:00:00Z",
      },
    ],
    activeHospital: {
      id: "hosp-1",
      name: "AIIMS Delhi (Demo)",
      registration_no: "DL-001",
      address: "Ansari Nagar",
      verified: true,
      contact: "+91-11-26588500",
      latitude: 28.5672,
      longitude: 77.21,
      created_at: "2026-11-28T00:00:00Z",
    },
    loadingHospitals: false,
    hospitalsError: null,
    staffEmail: "doctor@aiims.in",
    accessToken: "mock-jwt-token",
    soundEnabled: true,
    setActiveHospitalId: vi.fn(),
    setSoundEnabled: vi.fn(),
    signInPlaceholder: vi.fn(),
    signOut: vi.fn(),
    reloadHospitals: vi.fn(),
  }),
}));

class MockWebSocket {
  static OPEN = 1;
  static instances: MockWebSocket[] = [];
  readyState = 1;
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  send = vi.fn();
  close = vi.fn();

  constructor() {
    MockWebSocket.instances.push(this);
  }
}

describe("Hospital Dashboard UI components and flows", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    MockWebSocket.instances = [];
    vi.stubGlobal("WebSocket", MockWebSocket);
  });

  it("renders RequestTimeline for all lifecycle audit events", () => {
    render(
      <RequestTimeline
        events={[
          {
            id: "e1",
            entity_type: "request",
            entity_id: "r1",
            event_type: "raised",
            payload_json: { starting_radius_km: 5, urgency: "medium" },
            chain_tx_hash: null,
            created_at: "2026-11-28T10:00:00Z",
          },
          {
            id: "e2",
            entity_type: "request",
            entity_id: "r1",
            event_type: "radius_expanded",
            payload_json: { from_radius_km: 5, to_radius_km: 10 },
            chain_tx_hash: null,
            created_at: "2026-11-28T10:10:00Z",
          },
          {
            id: "e3",
            entity_type: "request",
            entity_id: "r1",
            event_type: "accepted",
            payload_json: { eta_minutes: 15 },
            chain_tx_hash: null,
            created_at: "2026-11-28T10:12:00Z",
          },
        ]}
      />
    );

    expect(screen.getByText("Request Raised")).toBeInTheDocument();
    expect(screen.getByText("Radius Expanded")).toBeInTheDocument();
    expect(
      screen.getByText(/Expanded search radius from 5 km to 10 km/i)
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Hospital accepted with ETA 15 minutes/i)
    ).toBeInTheDocument();
  });

  it("renders CriticalAlertBanner and handles sound and audio fallback", async () => {
    const onToggleSound = vi.fn();
    const onDismiss = vi.fn();
    render(
      <CriticalAlertBanner
        activeCount={2}
        latestMessage="Urgent CRITICAL Docetaxel 80mg"
        soundEnabled={true}
        onToggleSound={onToggleSound}
        onDismiss={onDismiss}
      />
    );

    expect(screen.getByText(/Critical Incoming Alert \(2\)/i)).toBeInTheDocument();
    fireEvent.click(screen.getByText("Sound On"));
    expect(onToggleSound).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByLabelText("Dismiss critical banner"));
    expect(onDismiss).toHaveBeenCalledTimes(1);

    // Gracefully returns false when AudioContext is unavailable in jsdom
    expect(await playCriticalAlertSound()).toBe(false);
  });

  it("applies optimistic UI on Accept and rolls back on backend conflict", async () => {
    vi.spyOn(apiClient, "fetchRequests").mockResolvedValue([
      {
        id: "req-100",
        hospital_id: "hosp-2",
        hospital_name: "Safdarjung Hospital",
        resource_type: "medicine",
        resource_name: "Docetaxel 80mg",
        quantity: 3,
        urgency: "critical",
        status: "open",
        current_radius_km: 10,
        created_at: "2026-11-28T10:00:00Z",
        expires_at: "2026-11-28T13:00:00Z",
        distance_km: 1.4,
        response_count: 0,
      },
    ]);

    let rejectRespond!: (err: Error) => void;
    vi.spyOn(apiClient, "respondToRequest").mockImplementation(
      () =>
        new Promise((_, reject) => {
          rejectRespond = reject;
        })
    );

    render(<DashboardPage />);

    await screen.findByText("3x Docetaxel 80mg");
    expect(screen.getByText("1.4 km away")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Accept/i }));

    // Optimistic state shows immediately before API resolves
    expect((await screen.findAllByText(/ACCEPTED/i)).length).toBeGreaterThan(0);

    // Simulate 409 conflict rollback
    rejectRespond(new apiClient.ApiError(409, "Already accepted by another hospital"));

    await waitFor(() => {
      expect(
        screen.getByText("Already accepted by another hospital")
      ).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: /Accept/i })).toBeInTheDocument();
  });

  it("filters past requests by search query on HistoryPage", async () => {
    vi.spyOn(apiClient, "fetchRequests").mockResolvedValue([
      {
        id: "req-1",
        hospital_id: "hosp-1",
        hospital_name: "AIIMS Delhi (Demo)",
        resource_type: "medicine",
        resource_name: "Cisplatin 50mg",
        quantity: 4,
        urgency: "critical",
        status: "accepted",
        current_radius_km: 10,
        created_at: "2026-11-28T10:00:00Z",
        expires_at: "2026-11-28T13:00:00Z",
        distance_km: 0,
        response_count: 1,
      },
      {
        id: "req-2",
        hospital_id: "hosp-2",
        hospital_name: "Max Saket",
        resource_type: "blood",
        resource_name: "O-Negative RBC",
        quantity: 2,
        urgency: "medium",
        status: "expired",
        current_radius_km: 100,
        created_at: "2026-11-28T08:00:00Z",
        expires_at: "2026-11-28T11:00:00Z",
        distance_km: 4.4,
        response_count: 0,
      },
    ]);

    render(<HistoryPage />);
    await screen.findByText("4x Cisplatin 50mg");
    expect(screen.getByText("2x O-Negative RBC")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Search requests"), {
      target: { value: "Cisplatin" },
    });

    expect(screen.getByText("4x Cisplatin 50mg")).toBeInTheDocument();
    expect(screen.queryByText("2x O-Negative RBC")).not.toBeInTheDocument();
  });

  it("allows editing a declined decision without forcing acceptance", async () => {
    vi.spyOn(apiClient, "fetchRequests").mockResolvedValue([
      {
        id: "req-200",
        hospital_id: "hosp-2",
        hospital_name: "Max Saket",
        resource_type: "medicine",
        resource_name: "Paclitaxel 100mg",
        quantity: 2,
        urgency: "medium",
        status: "open",
        current_radius_km: 5,
        created_at: "2026-11-28T10:00:00Z",
        expires_at: "2026-11-28T13:00:00Z",
        distance_km: 2.1,
        response_count: 1,
        my_response_status: "declined",
        my_eta_minutes: null,
        my_response_note: "Out of stock",
      },
    ]);

    const respondSpy = vi
      .spyOn(apiClient, "respondToRequest")
      .mockResolvedValue({
        id: "resp-1",
        request_id: "req-200",
        responding_hospital_id: "hosp-1",
        status: "declined",
        eta_minutes: null,
        note: "Restocking tomorrow",
        responded_at: "2026-11-28T10:05:00Z",
      });

    render(<DashboardPage />);

    await screen.findByText("2x Paclitaxel 100mg");
    expect(screen.getByText(/DECLINED/i)).toBeInTheDocument();
    expect(screen.getByText(/Out of stock/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Edit Decision/i }));
    fireEvent.change(screen.getByLabelText(/Note \(optional\)/i), {
      target: { value: "Restocking tomorrow" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Decline/i }));

    await waitFor(() => {
      expect(respondSpy).toHaveBeenCalledWith("req-200", {
        responding_hospital_id: "hosp-1",
        status: "declined",
        eta_minutes: null,
        note: "Restocking tomorrow",
      });
    });
  });

  it("renders newly raised requests in real time via feed_request_created without refresh", async () => {
    const fetchSpy = vi
      .spyOn(apiClient, "fetchRequests")
      .mockResolvedValue([]);

    render(<DashboardPage />);

    await screen.findByText("No active incoming requests right now");
    const callsBeforeWs = fetchSpy.mock.calls.length;

    const ws = MockWebSocket.instances[0];
    expect(ws).toBeDefined();
    act(() => {
      ws.onopen?.();
      ws.onmessage?.({
        data: JSON.stringify({
          event_type: "feed_request_created",
          request_id: "req-live-1",
          hospital_id: "hosp-9",
          hospital_name: "Medanta Gurugram",
          resource_type: "medicine",
          resource_name: "Amphotericin B 50mg",
          quantity: 6,
          urgency: "medium",
          status: "open",
          current_radius_km: 5,
          created_at: "2026-12-17T03:00:00Z",
          expires_at: "2026-12-17T06:00:00Z",
          timestamp: "2026-12-17T03:00:00Z",
          extra: {
            hospital_latitude: 28.4395,
            hospital_longitude: 77.0406,
          },
        }),
      });
    });

    await screen.findByText("6x Amphotericin B 50mg");
    expect(screen.getByText(/From Medanta Gurugram/i)).toBeInTheDocument();
    expect(fetchSpy).toHaveBeenCalledTimes(callsBeforeWs);
  });
});
