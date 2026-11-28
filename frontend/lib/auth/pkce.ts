/**
 * OAuth 2.0 Authorization Code + PKCE (RFC 7636, S256) helpers for the
 * Next.js hospital dashboard authenticating against Keycloak realm "hospitals".
 */

export interface PkceTransaction {
  codeVerifier: string;
  state: string;
  redirectUri: string;
  createdAt: number;
}

export interface TokenResponsePayload {
  access_token: string;
  token_type?: string;
  expires_in?: number;
  refresh_token?: string;
  id_token?: string;
  scope?: string;
}

export interface DecodedTokenClaims {
  sub?: string;
  email?: string;
  preferred_username?: string;
  hospital_id?: string;
  realm_access?: { roles?: string[] };
  scope?: string;
  exp?: number;
}

const PKCE_TX_STORAGE_KEY = "medilink.pkce.tx.v1";
const ACCESS_TOKEN_STORAGE_KEY = "medilink.oauth.access_token.v1";

let inMemoryAccessToken: string | null = null;

export function getKeycloakBaseUrl(): string {
  const configured = (
    process.env.NEXT_PUBLIC_KEYCLOAK_URL ?? "http://localhost:8080"
  ).replace(/\/+$/, "");
  if (typeof window !== "undefined") {
    try {
      const parsed = new URL(configured);
      const currentHost = window.location.hostname;
      if (
        currentHost &&
        (parsed.hostname === "localhost" || parsed.hostname === "127.0.0.1") &&
        parsed.hostname !== currentHost
      ) {
        parsed.hostname = currentHost;
        return parsed.toString().replace(/\/+$/, "");
      }
    } catch {
      // Ignore invalid URL
    }
  }
  return configured;
}

export function getKeycloakHospitalsRealm(): string {
  return process.env.NEXT_PUBLIC_KEYCLOAK_HOSPITALS_REALM ?? "hospitals";
}

export function getDashboardClientId(): string {
  return process.env.NEXT_PUBLIC_KEYCLOAK_CLIENT_ID ?? "medilink-dashboard";
}

export function getDefaultRedirectUri(): string {
  if (typeof window !== "undefined") {
    return `${window.location.origin}/auth/callback`;
  }
  return "http://localhost:3000/auth/callback";
}

function getWebCrypto(): Crypto {
  if (typeof globalThis !== "undefined" && globalThis.crypto) {
    return globalThis.crypto;
  }
  throw new Error("Web Crypto API is required for OAuth2 PKCE S256.");
}

export function base64UrlEncode(bytes: Uint8Array): string {
  let binary = "";
  for (let i = 0; i < bytes.length; i += 1) {
    binary += String.fromCharCode(bytes[i]);
  }
  const b64 =
    typeof btoa === "function"
      ? btoa(binary)
      : Buffer.from(bytes).toString("base64");
  return b64.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function generateCodeVerifier(byteLength = 48): string {
  const bytes = new Uint8Array(byteLength);
  getWebCrypto().getRandomValues(bytes);
  return base64UrlEncode(bytes);
}

export function generateOAuthState(): string {
  const bytes = new Uint8Array(16);
  getWebCrypto().getRandomValues(bytes);
  return base64UrlEncode(bytes);
}

export async function generateCodeChallenge(verifier: string): Promise<string> {
  const cryptoApi = getWebCrypto();
  const data = new TextEncoder().encode(verifier);
  const digest = await cryptoApi.subtle.digest("SHA-256", data);
  return base64UrlEncode(new Uint8Array(digest));
}

export function buildKeycloakAuthorizeUrl(params: {
  redirectUri?: string;
  state: string;
  codeChallenge: string;
  scope?: string;
}): string {
  const kcBase = getKeycloakBaseUrl();
  const realm = getKeycloakHospitalsRealm();
  const clientId = getDashboardClientId();
  const redirectUri = params.redirectUri ?? getDefaultRedirectUri();
  const scope =
    params.scope ??
    "openid profile email hospital/Request.read hospital/Request.write";

  const query = new URLSearchParams({
    client_id: clientId,
    response_type: "code",
    redirect_uri: redirectUri,
    scope,
    state: params.state,
    code_challenge: params.codeChallenge,
    code_challenge_method: "S256",
  });

  return `${kcBase}/realms/${realm}/protocol/openid-connect/auth?${query.toString()}`;
}

export async function startKeycloakPkceLogin(
  redirectUri?: string
): Promise<string> {
  const verifier = generateCodeVerifier();
  const state = generateOAuthState();
  const codeChallenge = await generateCodeChallenge(verifier);
  const resolvedRedirect = redirectUri ?? getDefaultRedirectUri();

  savePkceTransaction({
    codeVerifier: verifier,
    state,
    redirectUri: resolvedRedirect,
    createdAt: Date.now(),
  });

  return buildKeycloakAuthorizeUrl({
    redirectUri: resolvedRedirect,
    state,
    codeChallenge,
  });
}

export async function exchangeAuthorizationCode(params: {
  code: string;
  codeVerifier: string;
  redirectUri?: string;
  fetchImpl?: typeof fetch;
}): Promise<TokenResponsePayload> {
  const kcBase = getKeycloakBaseUrl();
  const realm = getKeycloakHospitalsRealm();
  const clientId = getDashboardClientId();
  const redirectUri = params.redirectUri ?? getDefaultRedirectUri();
  const fetchFn = params.fetchImpl ?? fetch;

  const body = new URLSearchParams({
    grant_type: "authorization_code",
    client_id: clientId,
    code: params.code,
    redirect_uri: redirectUri,
    code_verifier: params.codeVerifier,
  });

  const response = await fetchFn(
    `${kcBase}/realms/${realm}/protocol/openid-connect/token`,
    {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: body.toString(),
    }
  );

  if (!response.ok) {
    const errText = await response.text().catch(() => "");
    throw new Error(
      `Keycloak token exchange failed (${response.status}): ${errText || "Unknown error"}`
    );
  }

  return (await response.json()) as TokenResponsePayload;
}

export function parseJwtClaims(token: string): DecodedTokenClaims | null {
  try {
    const parts = token.split(".");
    if (parts.length < 2) {
      return null;
    }
    const base64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    const padded = base64.padEnd(Math.ceil(base64.length / 4) * 4, "=");
    const json =
      typeof atob === "function"
        ? atob(padded)
        : Buffer.from(padded, "base64").toString("utf8");
    return JSON.parse(json) as DecodedTokenClaims;
  } catch {
    return null;
  }
}

export function savePkceTransaction(tx: PkceTransaction): void {
  if (typeof window !== "undefined") {
    window.sessionStorage.setItem(PKCE_TX_STORAGE_KEY, JSON.stringify(tx));
  }
}

export function loadPkceTransaction(): PkceTransaction | null {
  if (typeof window === "undefined") {
    return null;
  }
  const raw = window.sessionStorage.getItem(PKCE_TX_STORAGE_KEY);
  if (!raw) {
    return null;
  }
  try {
    return JSON.parse(raw) as PkceTransaction;
  } catch {
    return null;
  }
}

export function clearPkceTransaction(): void {
  if (typeof window !== "undefined") {
    window.sessionStorage.removeItem(PKCE_TX_STORAGE_KEY);
  }
}

export function setActiveAccessToken(token: string | null): void {
  inMemoryAccessToken = token;
  if (typeof window !== "undefined") {
    if (token) {
      window.sessionStorage.setItem(ACCESS_TOKEN_STORAGE_KEY, token);
    } else {
      window.sessionStorage.removeItem(ACCESS_TOKEN_STORAGE_KEY);
    }
  }
}

export function getActiveAccessToken(): string | null {
  if (inMemoryAccessToken) {
    return inMemoryAccessToken;
  }
  if (typeof window !== "undefined") {
    const stored = window.sessionStorage.getItem(ACCESS_TOKEN_STORAGE_KEY);
    inMemoryAccessToken = stored;
    return stored;
  }
  return null;
}
