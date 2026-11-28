import { createHash } from "node:crypto";
import { afterEach, describe, expect, it, vi } from "vitest";

import { createMediLinkClient } from "@/lib/api/client";
import {
  buildKeycloakAuthorizeUrl,
  exchangeAuthorizationCode,
  generateCodeChallenge,
  generateCodeVerifier,
  parseJwtClaims,
  setActiveAccessToken,
} from "@/lib/auth/pkce";

describe("Keycloak OAuth2 PKCE helpers", () => {
  afterEach(() => {
    setActiveAccessToken(null);
  });

  it("generates RFC 7636 S256 code verifier and matching SHA-256 challenge", async () => {
    const verifier = generateCodeVerifier();
    expect(verifier.length).toBeGreaterThanOrEqual(43);
    expect(verifier.length).toBeLessThanOrEqual(128);
    expect(verifier).toMatch(/^[A-Za-z0-9_-]+$/);

    const challenge = await generateCodeChallenge(verifier);
    const expected = createHash("sha256")
      .update(verifier, "utf8")
      .digest("base64url");
    expect(challenge).toBe(expected);
  });

  it("builds Keycloak hospitals realm authorize URL with S256 and SMART scopes", async () => {
    const challenge = await generateCodeChallenge("test-verifier-string");
    const url = new URL(
      buildKeycloakAuthorizeUrl({
        redirectUri: "http://localhost:3000/auth/callback",
        state: "state-123",
        codeChallenge: challenge,
      })
    );

    expect(url.pathname).toBe("/realms/hospitals/protocol/openid-connect/auth");
    expect(url.searchParams.get("client_id")).toBe("medilink-dashboard");
    expect(url.searchParams.get("response_type")).toBe("code");
    expect(url.searchParams.get("code_challenge_method")).toBe("S256");
    expect(url.searchParams.get("code_challenge")).toBe(challenge);
    expect(url.searchParams.get("state")).toBe("state-123");
    expect(url.searchParams.get("scope")).toContain("hospital/Request.write");
  });

  it("exchanges authorization code with code_verifier at token endpoint", async () => {
    const mockFetch = vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            access_token: "header.payload.sig",
            token_type: "Bearer",
            expires_in: 900,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
    );

    const result = await exchangeAuthorizationCode({
      code: "auth-code-999",
      codeVerifier: "verifier-abc",
      redirectUri: "http://localhost:3000/auth/callback",
      fetchImpl: mockFetch as unknown as typeof fetch,
    });

    expect(result.access_token).toBe("header.payload.sig");
    expect(mockFetch).toHaveBeenCalledTimes(1);
    const [targetUrl, init] = mockFetch.mock.calls[0] as unknown as [
      string,
      RequestInit,
    ];
    expect(targetUrl).toContain(
      "/realms/hospitals/protocol/openid-connect/token"
    );
    expect(String(init.body)).toContain("grant_type=authorization_code");
    expect(String(init.body)).toContain("code_verifier=verifier-abc");
  });

  it("attaches active Bearer token to openapi-fetch requests", async () => {
    setActiveAccessToken("jwt-token-xyz");
    const capturedHeaders: string[] = [];
    const originalFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(
      async () =>
        new Response(JSON.stringify([]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
    ) as unknown as typeof fetch;

    const client = createMediLinkClient("http://localhost:8000");
    client.use({
      onRequest({ request }) {
        capturedHeaders.push(request.headers.get("Authorization") ?? "");
        return request;
      },
    });

    try {
      await client.GET("/api/v1/hospitals");
    } finally {
      globalThis.fetch = originalFetch;
    }

    expect(capturedHeaders[0]).toBe("Bearer jwt-token-xyz");
  });

  it("decodes hospital_id and roles from JWT payload", () => {
    const claimsPayload = Buffer.from(
      JSON.stringify({
        sub: "user-1",
        hospital_id: "11111111-1111-1111-1111-111111111111",
        email: "admin@aiims.in",
        realm_access: { roles: ["hospital_admin"] },
      }),
      "utf8"
    ).toString("base64url");

    const parsed = parseJwtClaims(`aaa.${claimsPayload}.bbb`);
    expect(parsed?.email).toBe("admin@aiims.in");
    expect(parsed?.hospital_id).toBe("11111111-1111-1111-1111-111111111111");
    expect(parsed?.realm_access?.roles).toEqual(["hospital_admin"]);
  });
});
