"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { CheckCircleIcon } from "@solar-icons/react/linear/check-circle";
import { DangerCircleIcon } from "@solar-icons/react/linear/danger-circle";
import { LoaderIcon } from "@solar-icons/react/linear/loader";

import {
  clearPkceTransaction,
  exchangeAuthorizationCode,
  loadPkceTransaction,
} from "@/lib/auth/pkce";
import { useHospitalSession } from "@/lib/hospital-session";

function AuthCallbackInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { signInWithToken } = useHospitalSession();
  const [status, setStatus] = useState<"loading" | "success" | "error">(
    "loading"
  );
  const [message, setMessage] = useState(
    "Completing Keycloak OAuth 2.0 PKCE token exchange..."
  );

  useEffect(() => {
    let active = true;

    async function completeExchange() {
      const oauthError = searchParams.get("error");
      const oauthErrorDesc = searchParams.get("error_description");
      if (oauthError) {
        if (active) {
          setStatus("error");
          setMessage(oauthErrorDesc ?? oauthError);
        }
        return;
      }

      const code = searchParams.get("code");
      const returnedState = searchParams.get("state");
      const tx = loadPkceTransaction();

      if (!code || !tx || returnedState !== tx.state) {
        if (active) {
          setStatus("error");
          setMessage(
            "Invalid or expired PKCE state/code. Please start sign-in again."
          );
        }
        return;
      }

      try {
        const tokenPayload = await exchangeAuthorizationCode({
          code,
          codeVerifier: tx.codeVerifier,
          redirectUri: tx.redirectUri,
        });
        clearPkceTransaction();
        await signInWithToken(tokenPayload.access_token);
        if (active) {
          setStatus("success");
          setMessage("Authenticated with Keycloak. Redirecting to dashboard...");
          router.replace("/dashboard");
        }
      } catch (err) {
        clearPkceTransaction();
        if (active) {
          setStatus("error");
          setMessage(
            err instanceof Error
              ? err.message
              : "Failed to exchange authorization code."
          );
        }
      }
    }

    void completeExchange();
    return () => {
      active = false;
    };
  }, [router, searchParams, signInWithToken]);

  return (
    <div className="mx-auto flex min-h-[70vh] max-w-md items-center justify-center px-4">
      <div className="w-full rounded-xl border border-slate-200 bg-white p-6 text-center shadow-sm">
        {status === "loading" && (
          <LoaderIcon className="mx-auto mb-3 h-8 w-8 animate-spin text-teal-600" />
        )}
        {status === "success" && (
          <CheckCircleIcon className="mx-auto mb-3 h-8 w-8 text-emerald-600" />
        )}
        {status === "error" && (
          <DangerCircleIcon className="mx-auto mb-3 h-8 w-8 text-rose-600" />
        )}

        <h1 className="text-lg font-semibold text-slate-900">
          Keycloak SSO Sign-In
        </h1>
        <p className="mt-2 text-sm text-slate-600">{message}</p>

        {status === "error" && (
          <Link
            href="/login"
            className="mt-5 inline-flex items-center justify-center rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white hover:bg-teal-700"
          >
            Back to Login
          </Link>
        )}
      </div>
    </div>
  );
}

export default function AuthCallbackPage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto flex min-h-[70vh] max-w-md items-center justify-center px-4">
          <div className="w-full rounded-xl border border-slate-200 bg-white p-6 text-center shadow-sm">
            <LoaderIcon className="mx-auto mb-3 h-8 w-8 animate-spin text-teal-600" />
            <p className="text-sm text-slate-600">Loading callback...</p>
          </div>
        </div>
      }
    >
      <AuthCallbackInner />
    </Suspense>
  );
}
