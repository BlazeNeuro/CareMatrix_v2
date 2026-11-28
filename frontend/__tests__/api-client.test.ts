import { afterEach, describe, expect, it, vi } from "vitest";

import {
  addLinkedPatientReport,
  ApiError,
  createPatientLinkRequest,
  createRequest,
  fetchHospitalConsents,
  fetchHospitals,
  fetchLinkedPatientReportFile,
  fetchLinkedPatientReports,
  fetchPatientLinkStatus,
  fetchRequests,
  getWsBaseUrl,
  respondToRequest,
  uploadLinkedPatientReport,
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

  it("initiates patient UID link, polls status, lists reports, and adds report", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url =
          typeof input === "string"
            ? input
            : input instanceof URL
              ? input.toString()
              : input.url;
        const method =
          init?.method ??
          (input instanceof Request ? input.method : "GET");
        if (url.endsWith("/api/v1/hospitals/patients/link-request")) {
          return new Response(
            JSON.stringify({
              id: "44444444-4444-4444-4444-444444444444",
              hospital_id: "11111111-1111-1111-1111-111111111111",
              hospital_name: "AIIMS Delhi",
              patient_uid: "4829103847",
              status: "pending",
              patient_id: null,
              patient_name: null,
              consent_id: null,
              created_at: "2026-11-28T00:00:00Z",
              expires_at: "2026-11-28T00:15:00Z",
              responded_at: null,
            }),
            { status: 201, headers: { "Content-Type": "application/json" } }
          );
        }
        if (url.includes("/api/v1/hospitals/patients/links/")) {
          return new Response(
            JSON.stringify({
              id: "44444444-4444-4444-4444-444444444444",
              hospital_id: "11111111-1111-1111-1111-111111111111",
              hospital_name: "AIIMS Delhi",
              patient_uid: "4829103847",
              status: "confirmed",
              patient_id: "55555555-5555-5555-5555-555555555555",
              patient_name: "Ananya Sharma",
              consent_id: "66666666-6666-6666-6666-666666666666",
              created_at: "2026-11-28T00:00:00Z",
              expires_at: "2026-11-28T00:15:00Z",
              responded_at: "2026-11-28T00:01:00Z",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        if (url.includes("/reports") && method.toUpperCase() === "POST") {
          return new Response(
            JSON.stringify({
              id: "77777777-7777-7777-7777-777777777777",
              patient_id: "55555555-5555-5555-5555-555555555555",
              hospital_id: "11111111-1111-1111-1111-111111111111",
              hospital_name: "AIIMS Delhi",
              fhir_resource_type: "DiagnosticReport",
              title: "CBC & CRP",
              summary: "Normal values.",
              report_date: "2026-11-28T00:02:00Z",
              s3_region: "ap-south-1",
              sha256_hash: "a".repeat(64),
            }),
            { status: 201, headers: { "Content-Type": "application/json" } }
          );
        }
        return new Response(JSON.stringify([]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      })
    );

    const link = await createPatientLinkRequest("4829103847");
    expect(link.status).toBe("pending");

    const confirmed = await fetchPatientLinkStatus(link.id);
    expect(confirmed.status).toBe("confirmed");
    expect(confirmed.patient_name).toBe("Ananya Sharma");

    const reports = await fetchLinkedPatientReports(confirmed.patient_id!);
    expect(reports).toEqual([]);

    const added = await addLinkedPatientReport(confirmed.patient_id!, {
      fhir_resource_type: "DiagnosticReport",
      title: "CBC & CRP",
      summary: "Normal values.",
    });
    expect(added.title).toBe("CBC & CRP");

    const consents = await fetchHospitalConsents("4829103847");
    expect(consents).toEqual([]);

    const file = new File(["%PDF-1.4 sample"], "lab.pdf", {
      type: "application/pdf",
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === "string" ? input : input.toString();
        if (url.endsWith("/reports/upload")) {
          return new Response(
            JSON.stringify({
              id: "88888888-8888-8888-8888-888888888888",
              patient_id: "55555555-5555-5555-5555-555555555555",
              hospital_id: "11111111-1111-1111-1111-111111111111",
              hospital_name: "AIIMS Delhi",
              fhir_resource_type: "DocumentReference",
              title: "Lab PDF",
              summary: "Attached file",
              report_date: "2026-11-28T00:05:00Z",
              s3_region: "ap-south-1",
              sha256_hash: "b".repeat(64),
              original_filename: "lab.pdf",
              content_type: "application/pdf",
              file_size_bytes: 15,
            }),
            { status: 201, headers: { "Content-Type": "application/json" } }
          );
        }
        return new Response("%PDF-1.4 sample", {
          status: 200,
          headers: { "Content-Type": "application/pdf" },
        });
      })
    );

    const uploaded = await uploadLinkedPatientReport(confirmed.patient_id!, {
      file,
      title: "Lab PDF",
      summary: "Attached file",
    });
    expect(uploaded.original_filename).toBe("lab.pdf");

    const downloaded = await fetchLinkedPatientReportFile(
      confirmed.patient_id!,
      uploaded.id
    );
    expect(downloaded.contentType).toBe("application/pdf");
  });
});
