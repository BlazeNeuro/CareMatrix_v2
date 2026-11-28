import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  createRequest,
  fetchHospitals,
  fetchRequests,
  getWsBaseUrl,
  respondToRequest,
} from "@/lib/api/client";

describe("Typed OpenAPI client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("derives WebSocket URL from NEXT_PUBLIC_API_URL", () => {
    vi.stubEnv("NEXT_PUBLIC_WS_URL", "");
    vi.stubEnv("NEXT_PUBLIC_API_URL", "https://api.medilink.in");
    expect(getWsBaseUrl()).toBe("wss://api.medilink.in");
  });

  it("fetches hospitals and parses typed JSON", async () => {
    const mockHospitals = [
      {
        id: "11111111-1111-1111-1111-111111111111",
        name: "AIIMS Delhi",
        registration_no: "DL-001",
        address: "Ansari Nagar",
        verified: true,
        contact: "+91-11-26588500",
        latitude: 28.5672,
        longitude: 77.21,
        created_at: "2026-11-28T00:00:00Z",
      },
    ];

    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(JSON.stringify(mockHospitals), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      )
    );

    const list = await fetchHospitals(true);
    expect(list).toHaveLength(1);
    expect(list[0].name).toBe("AIIMS Delhi");
  });

  it("raises ApiError with backend detail on conflict", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            detail: "Request has already been accepted by another hospital.",
          }),
          {
            status: 409,
            headers: { "Content-Type": "application/json" },
          }
        )
      )
    );

    await expect(
      respondToRequest("22222222-2222-2222-2222-222222222222", {
        responding_hospital_id: "11111111-1111-1111-1111-111111111111",
        status: "accepted",
        eta_minutes: 15,
      })
    ).rejects.toMatchObject({
      name: "ApiError",
      status: 409,
      detail: "Request has already been accepted by another hospital.",
    } satisfies Partial<ApiError>);
  });

  it("passes query filters to fetchRequests and posts createRequest", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof URL
            ? input.toString()
            : input.url;
      if (url.includes("/api/v1/requests?")) {
        return new Response(JSON.stringify([]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(
        JSON.stringify({
          id: "33333333-3333-3333-3333-333333333333",
          hospital_id: "11111111-1111-1111-1111-111111111111",
          resource_type: "medicine",
          resource_name: "Docetaxel 80mg",
          quantity: 2,
          urgency: "critical",
          status: "open",
          current_radius_km: 10,
          created_at: "2026-11-28T00:00:00Z",
          expires_at: "2026-11-28T03:00:00Z",
          notified_hospital_count: 3,
        }),
        { status: 201, headers: { "Content-Type": "application/json" } }
      );
    });
    vi.stubGlobal("fetch", fetchMock);

    await fetchRequests({ status: "open", urgency: "critical" });
    const created = await createRequest({
      hospital_id: "11111111-1111-1111-1111-111111111111",
      resource_type: "medicine",
      resource_name: "Docetaxel 80mg",
      quantity: 2,
      urgency: "critical",
    });
    expect(created.current_radius_km).toBe(10);
    expect(created.notified_hospital_count).toBe(3);
  });
});
