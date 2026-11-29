"use client";

import { HospitalIcon } from "@solar-icons/react/linear/hospital";
import { KeyIcon } from "@solar-icons/react/linear/key";
import { LockIcon } from "@solar-icons/react/linear/lock";
import { ShieldCheckIcon } from "@solar-icons/react/linear/shield-check";
import { UserPlusIcon } from "@solar-icons/react/linear/user-plus";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, useSyncExternalStore, type FormEvent } from "react";

import { Alert, Skeleton } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { devHospitalLogin } from "@/lib/api/client";
import { startKeycloakPkceLogin } from "@/lib/auth/pkce";
import { useHospitalSession } from "@/lib/hospital-session";

const emptySubscribe = () => () => {};

export default function LoginPage() {
  const router = useRouter();
  const isHydrated = useSyncExternalStore(
    emptySubscribe,
    () => true,
    () => false
  );
  const {
    hospitals,
    activeHospital,
    loadingHospitals,
    hospitalsError,
    staffEmail,
    signInWithToken,
    reloadHospitals,
  } = useHospitalSession();

  const [email, setEmail] = useState(staffEmail ?? "duty.officer@medilink.in");
  const [selectedHospitalId, setSelectedHospitalId] = useState("");
  const [ssoError, setSsoError] = useState<string | null>(null);
  const [startingSso, setStartingSso] = useState(false);
  const [submittingLocal, setSubmittingLocal] = useState(false);
  const resolvedHospitalId = selectedHospitalId || activeHospital?.id || "";

  async function handleKeycloakSso() {
    setSsoError(null);
    setStartingSso(true);
    try {
      const authUrl = await startKeycloakPkceLogin();
      window.location.assign(authUrl);
    } catch (err) {
      setSsoError(
        err instanceof Error
          ? err.message
          : "Unable to initiate Keycloak PKCE sign-in."
      );
      setStartingSso(false);
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!resolvedHospitalId) {
      return;
    }
    setSsoError(null);
    setSubmittingLocal(true);
    try {
      const auth = await devHospitalLogin({
        hospital_id: resolvedHospitalId,
        email: email.trim() || "duty.officer@medilink.in",
      });
      await signInWithToken(auth.access_token);
      router.push("/dashboard");
    } catch (err) {
      setSsoError(
        err instanceof Error ? err.message : "Unable to sign in locally."
      );
      setSubmittingLocal(false);
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-50 px-4 py-12 dark:bg-zinc-950">
      <Card className="w-full max-w-md">
        <CardHeader className="space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-emerald-600 text-white">
                <HospitalIcon className="h-5 w-5" />
              </span>
              <span className="text-lg font-bold tracking-tight">MediLink</span>
            </div>
            <Badge variant="outline">Keycloak OAuth2 + PKCE</Badge>
          </div>
          <CardTitle className="text-xl">Hospital Staff Sign In</CardTitle>
          <CardDescription>
            Authenticate with Keycloak (&quot;hospitals&quot; realm) using
            OAuth 2.0 Authorization Code + PKCE, or select a verified node for
            local testing.
          </CardDescription>
        </CardHeader>

        <CardContent className="space-y-4">
          {ssoError && (
            <Alert variant="destructive">
              <span>{ssoError}</span>
            </Alert>
          )}

          <Button
            type="button"
            size="lg"
            className="w-full"
            onClick={() => void handleKeycloakSso()}
            disabled={startingSso}
          >
            <LockIcon className="h-4 w-4" />
            {startingSso
              ? "Redirecting to Keycloak..."
              : "Sign in with Keycloak SSO (PKCE)"}
          </Button>

          <div className="relative flex items-center py-1">
            <div className="flex-grow border-t border-border" />
            <span className="mx-3 shrink-0 text-xs uppercase text-muted-foreground">
              or local dev session
            </span>
            <div className="flex-grow border-t border-border" />
          </div>

          {hospitalsError && (
            <Alert variant="destructive" className="justify-between">
              <span>{hospitalsError}</span>
              <Button
                type="button"
                size="xs"
                variant="outline"
                onClick={() => void reloadHospitals()}
              >
                Retry
              </Button>
            </Alert>
          )}

          {loadingHospitals ? (
            <div className="space-y-3">
              <Skeleton className="h-9 w-full" />
              <Skeleton className="h-9 w-full" />
              <Skeleton className="h-9 w-full" />
            </div>
          ) : (
            <form onSubmit={handleSubmit} className="space-y-4">
              <div className="space-y-1.5">
                <label htmlFor="staff-email" className="text-sm font-medium">
                  Staff Email
                </label>
                <Input
                  id="staff-email"
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="clinician@hospital.in"
                />
              </div>

              <div className="space-y-1.5">
                <label htmlFor="hospital-select" className="text-sm font-medium">
                  Hospital Node
                </label>
                <Select
                  value={resolvedHospitalId || null}
                  onValueChange={(value) => {
                    if (value) {
                      setSelectedHospitalId(value);
                    }
                  }}
                  items={hospitals.map((hospital) => ({
                    value: hospital.id,
                    label: `${hospital.name} (${hospital.registration_no})`,
                  }))}
                >
                  <SelectTrigger id="hospital-select" className="w-full">
                    <SelectValue placeholder="Select a hospital" />
                  </SelectTrigger>
                  <SelectContent>
                    {hospitals.map((hospital) => (
                      <SelectItem key={hospital.id} value={hospital.id}>
                        {hospital.name} ({hospital.registration_no})
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

              <Button
                type="submit"
                size="lg"
                variant="outline"
                className="w-full"
                disabled={!isHydrated || hospitals.length === 0 || submittingLocal}
              >
                <KeyIcon className="h-4 w-4" />
                {submittingLocal ? "Signing In..." : "Continue Local Session"}
              </Button>
            </form>
          )}

          <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 p-3 dark:border-emerald-900 dark:bg-emerald-950/30">
            <div className="flex items-center justify-between gap-3">
              <div className="text-xs">
                <p className="font-semibold text-emerald-900 dark:text-emerald-200">
                  New hospital?
                </p>
                <p className="text-emerald-800/80 dark:text-emerald-300/80">
                  Register your hospital node first to raise emergency requests.
                </p>
              </div>
              <Link href="/register">
                <Button type="button" size="sm" variant="default">
                  <UserPlusIcon className="h-3.5 w-3.5" />
                  Register
                </Button>
              </Link>
            </div>
          </div>

          <div className="flex items-start gap-2 rounded-lg bg-muted/60 p-3 text-xs text-muted-foreground">
            <ShieldCheckIcon className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
            <span>
              Protected by multi-realm JWKS validation, SMART on FHIR scopes,
              and DPDP Act 2023 India residency rules (ap-south-1).
            </span>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
