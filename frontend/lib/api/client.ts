import createClient from "openapi-fetch";

import { getActiveAccessToken, setActiveAccessToken } from "@/lib/auth/pkce";
import type { components, paths } from "./schema";

export type Hospital = components["schemas"]["HospitalOut"];
export type HospitalNearby = components["schemas"]["HospitalNearbyOut"];
export type HospitalRegisterBody =
  components["schemas"]["HospitalRegisterPayload"];
export type HospitalDevLoginBody =
  components["schemas"]["HospitalDevLoginPayload"];
export type HospitalAuthResponse =
  components["schemas"]["HospitalAuthResponse"];
export type RequestSummary = components["schemas"]["RequestSummaryOut"];
export type RequestCreated = components["schemas"]["RequestCreatedOut"];
export type RequestDetail = components["schemas"]["RequestDetailOut"];
export type RequestOut = components["schemas"]["RequestOut"];
export type RequestResponse = components["schemas"]["RequestResponseOut"];
export type AuditEvent = components["schemas"]["AuditEventOut"];
export type NotifiedHospital = components["schemas"]["NotifiedHospitalOut"];
export type CreateRequestBody = components["schemas"]["CreateRequestPayload"];
export type RespondRequestBody = components["schemas"]["RespondRequestPayload"];
export type ResourceType = components["schemas"]["ResourceType"];
export type RequestUrgency = components["schemas"]["RequestUrgency"];
export type RequestStatus = components["schemas"]["RequestStatus"];
export type ResponseStatus = components["schemas"]["ResponseStatus"];
export type RegisterExternalClientBody =
  components["schemas"]["RegisterClientPayload"];
export type ExternalClientSummary = components["schemas"]["ClientSummaryOut"];
export type ExternalClientSecret = components["schemas"]["ClientSecretOut"];

export interface LiveAlertMessage {
  event_type: string;
  request_id: string;
  hospital_id: string;
  resource_type: ResourceType;
  resource_name: string;
  quantity: number;
  urgency: RequestUrgency;
  current_radius_km: number;
  message: string;
  timestamp: string;
  extra?: {
    distance_km?: number;
    responding_hospital_id?: string;
    eta_minutes?: number;
  };
}

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

export function getApiBaseUrl(): string {
  return process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
}

export function getWsBaseUrl(): string {
  if (process.env.NEXT_PUBLIC_WS_URL) {
    return process.env.NEXT_PUBLIC_WS_URL;
  }
  const httpBase = getApiBaseUrl();
  return httpBase.replace(/^http/i, "ws");
}

export function createMediLinkClient(
  baseUrl: string = getApiBaseUrl(),
  token: string | null | undefined = getActiveAccessToken()
) {
  const client = createClient<paths>({ baseUrl });
  if (token) {
    client.use({
      onRequest({ request }) {
        request.headers.set("Authorization", `Bearer ${token}`);
        return request;
      },
      onResponse({ response }) {
        if (response.status === 401) {
          setActiveAccessToken(null);
          if (typeof window !== "undefined") {
            window.dispatchEvent(new Event("medilink:unauthorized"));
          }
        }
        return response;
      },
    });
  }
  return client;
}

function extractErrorDetail(error: unknown, fallback: string): string {
  if (error && typeof error === "object" && "detail" in error) {
    const detail = (error as { detail?: unknown }).detail;
    if (typeof detail === "string") {
      return detail;
    }
    if (Array.isArray(detail)) {
      return detail
        .map((item) =>
          item && typeof item === "object" && "msg" in item
            ? String((item as { msg: unknown }).msg)
            : JSON.stringify(item)
        )
        .join("; ");
    }
  }
  return fallback;
}

export async function fetchHospitals(
  verifiedOnly: boolean = true
): Promise<Hospital[]> {
  const client = createMediLinkClient();
  const { data, error, response } = await client.GET("/api/v1/hospitals", {
    params: { query: { verified_only: verifiedOnly } },
  });
  if (error || !data) {
    throw new ApiError(
      response.status,
      extractErrorDetail(error, "Unable to fetch hospitals")
    );
  }
  return data;
}

export async function fetchHospitalDirectory(): Promise<Hospital[]> {
  const client = createMediLinkClient();
  const { data, error, response } = await client.GET(
    "/api/v1/hospitals/directory"
  );
  if (error || !data) {
    throw new ApiError(
      (response as Response).status,
      extractErrorDetail(error, "Unable to load hospital directory")
    );
  }
  return data;
}

export async function registerHospital(
  body: HospitalRegisterBody
): Promise<HospitalAuthResponse> {
  const client = createMediLinkClient();
  const { data, error, response } = await client.POST(
    "/api/v1/hospitals/register",
    { body }
  );
  if (error || !data) {
    throw new ApiError(
      (response as Response).status,
      extractErrorDetail(error, "Failed to register hospital")
    );
  }
  return data;
}

export async function devHospitalLogin(
  body: HospitalDevLoginBody
): Promise<HospitalAuthResponse> {
  const client = createMediLinkClient();
  const { data, error, response } = await client.POST(
    "/api/v1/hospitals/auth/login",
    { body }
  );
  if (error || !data) {
    throw new ApiError(
      (response as Response).status,
      extractErrorDetail(error, "Failed to sign in")
    );
  }
  return data;
}

export interface RequestListFilters {
  status?: RequestStatus;
  urgency?: RequestUrgency;
  resource_type?: ResourceType;
  hospital_id?: string;
  for_hospital_id?: string;
  exclude_hospital_id?: string;
  limit?: number;
}

export async function fetchRequests(
  filters: RequestListFilters = {}
): Promise<RequestSummary[]> {
  const client = createMediLinkClient();
  const { data, error, response } = await client.GET("/api/v1/requests", {
    params: { query: filters },
  });
  if (error || !data) {
    throw new ApiError(
      response.status,
      extractErrorDetail(error, "Unable to load requests")
    );
  }
  return data;
}

export async function fetchRequestDetail(
  requestId: string
): Promise<RequestDetail> {
  const client = createMediLinkClient();
  const { data, error, response } = await client.GET(
    "/api/v1/requests/{request_id}",
    {
      params: { path: { request_id: requestId } },
    }
  );
  if (error || !data) {
    throw new ApiError(
      response.status,
      extractErrorDetail(error, "Unable to load request timeline")
    );
  }
  return data;
}

export async function createRequest(
  body: CreateRequestBody
): Promise<RequestCreated> {
  const client = createMediLinkClient();
  const { data, error, response } = await client.POST("/api/v1/requests", {
    body,
  });
  if (error || !data) {
    throw new ApiError(
      response.status,
      extractErrorDetail(error, "Failed to raise request")
    );
  }
  return data;
}

export async function respondToRequest(
  requestId: string,
  body: RespondRequestBody
): Promise<RequestResponse> {
  const client = createMediLinkClient();
  const { data, error, response } = await client.POST(
    "/api/v1/requests/{request_id}/respond",
    {
      params: { path: { request_id: requestId } },
      body,
    }
  );
  if (error || !data) {
    throw new ApiError(
      response.status,
      extractErrorDetail(error, "Failed to submit response")
    );
  }
  return data;
}

export async function closeRequest(
  requestId: string,
  hospitalId: string
): Promise<RequestOut> {
  const client = createMediLinkClient();
  const { data, error, response } = await client.POST(
    "/api/v1/requests/{request_id}/close",
    {
      params: { path: { request_id: requestId } },
      body: { hospital_id: hospitalId },
    }
  );
  if (error || !data) {
    throw new ApiError(
      response.status,
      extractErrorDetail(error, "Failed to close request")
    );
  }
  return data;
}

export async function fetchDeveloperClients(): Promise<
  ExternalClientSummary[]
> {
  const client = createMediLinkClient();
  const { data, error, response } = await client.GET(
    "/api/v1/developer/clients"
  );
  if (error || !data) {
    throw new ApiError(
      (response as Response).status,
      extractErrorDetail(error, "Unable to fetch registered HIS clients")
    );
  }
  return data;
}

export async function registerDeveloperClient(
  body: RegisterExternalClientBody
): Promise<ExternalClientSecret> {
  const client = createMediLinkClient();
  const { data, error, response } = await client.POST(
    "/api/v1/developer/clients",
    { body }
  );
  if (error || !data) {
    throw new ApiError(
      response.status,
      extractErrorDetail(error, "Failed to register HIS client")
    );
  }
  return data;
}

export async function rotateDeveloperClientSecret(
  clientId: string
): Promise<ExternalClientSecret> {
  const client = createMediLinkClient();
  const { data, error, response } = await client.POST(
    "/api/v1/developer/clients/{client_id}/rotate",
    { params: { path: { client_id: clientId } } }
  );
  if (error || !data) {
    throw new ApiError(
      response.status,
      extractErrorDetail(error, "Failed to rotate client secret")
    );
  }
  return data;
}

export async function revokeDeveloperClient(
  clientId: string
): Promise<ExternalClientSummary> {
  const client = createMediLinkClient();
  const { data, error, response } = await client.DELETE(
    "/api/v1/developer/clients/{client_id}",
    { params: { path: { client_id: clientId } } }
  );
  if (error || !data) {
    throw new ApiError(
      response.status,
      extractErrorDetail(error, "Failed to revoke client")
    );
  }
  return data;
}
