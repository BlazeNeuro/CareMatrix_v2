"use client";

import { AddIcon } from "@solar-icons/react/linear/add";
import { CopyIcon } from "@solar-icons/react/linear/copy";
import { DangerTriangleIcon } from "@solar-icons/react/linear/danger-triangle";
import { KeyIcon } from "@solar-icons/react/linear/key";
import { RefreshIcon } from "@solar-icons/react/linear/refresh";
import { ShieldWarningIcon } from "@solar-icons/react/linear/shield-warning";
import { TrashBinTrashIcon } from "@solar-icons/react/linear/trash-bin-trash";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { AppShell } from "@/components/app-shell";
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
  fetchDeveloperClients,
  registerDeveloperClient,
  revokeDeveloperClient,
  rotateDeveloperClientSecret,
  type ExternalClientSecret,
  type ExternalClientSummary,
} from "@/lib/api/client";
import { useHospitalSession } from "@/lib/hospital-session";

const SMART_SCOPE_OPTIONS = [
  "system/*.read",
  "system/*.write",
  "hospital/Request.read",
  "hospital/Request.write",
  "patient/Observation.read",
  "patient/DiagnosticReport.read",
  "patient/DiagnosticReport.write",
] as const;

export default function DeveloperOnboardingPage() {
  const { activeHospital, accessToken, authRoles } = useHospitalSession();
  const [clients, setClients] = useState<ExternalClientSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [appName, setAppName] = useState("");
  const [selectedScopes, setSelectedScopes] = useState<string[]>([
    "system/*.read",
    "hospital/Request.read",
  ]);
  const [submitting, setSubmitting] = useState(false);
  const [revealedSecret, setRevealedSecret] =
    useState<ExternalClientSecret | null>(null);
  const [copiedSecret, setCopiedSecret] = useState(false);

  const loadClients = useCallback(async () => {
    if (!accessToken) {
      return;
    }
    try {
      const list = await fetchDeveloperClients();
      setClients(list);
      setError(null);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load external clients."
      );
    } finally {
      setLoading(false);
    }
  }, [accessToken]);

  useEffect(() => {
    let active = true;
    async function hydrateClients() {
      await Promise.resolve();
      if (!active) {
        return;
      }
      if (!accessToken) {
        setClients([]);
        setLoading(false);
        return;
      }
      setLoading(true);
      await loadClients();
    }
    void hydrateClients();
    return () => {
      active = false;
    };
  }, [accessToken, loadClients]);

  function toggleScope(scope: string) {
    setSelectedScopes((prev) =>
      prev.includes(scope) ? prev.filter((s) => s !== scope) : [...prev, scope]
    );
  }

  async function handleRegister(e: FormEvent) {
    e.preventDefault();
    if (!appName.trim() || selectedScopes.length === 0) {
      return;
    }
    setSubmitting(true);
    setError(null);
    setCopiedSecret(false);
    try {
      const created = await registerDeveloperClient({
        app_name: appName.trim(),
        allowed_scopes: selectedScopes,
      });
      setRevealedSecret(created);
      setAppName("");
      await loadClients();
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to register external HIS application."
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function handleRotate(clientId: string) {
    setError(null);
    setCopiedSecret(false);
    try {
      const rotated = await rotateDeveloperClientSecret(clientId);
      setRevealedSecret(rotated);
      await loadClients();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to rotate client secret."
      );
    }
  }

  async function handleRevoke(clientId: string) {
    setError(null);
    try {
      await revokeDeveloperClient(clientId);
      await loadClients();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to revoke client."
      );
    }
  }

  async function copySecret() {
    if (!revealedSecret?.client_secret) {
      return;
    }
    await navigator.clipboard.writeText(revealedSecret.client_secret);
    setCopiedSecret(true);
  }

  return (
    <AppShell>
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-zinc-50">
              HIS / EMR Developer Onboarding
            </h1>
            <p className="text-sm text-muted-foreground">
              Register OAuth 2.0 Client Credentials apps for{" "}
              <span className="font-medium text-foreground">
                {activeHospital?.name ?? "your hospital"}
              </span>{" "}
              and manage SMART on FHIR scopes.
            </p>
          </div>
          {authRoles.length > 0 && (
            <Badge variant="outline">
              Roles: {authRoles.join(", ")}
            </Badge>
          )}
        </div>

        {!accessToken && (
          <Alert>
            <ShieldWarningIcon className="h-4 w-4 shrink-0" />
            <span>
              Sign in via Keycloak SSO (<strong>hospital_admin</strong> role) on{" "}
              <strong>/login</strong> to register, rotate, or revoke external
              HIS OAuth2 credentials.
            </span>
          </Alert>
        )}

        {error && (
          <Alert variant="destructive">
            <DangerTriangleIcon className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </Alert>
        )}

        {revealedSecret && (
          <Card className="border-emerald-300 bg-emerald-50/70 dark:border-emerald-900 dark:bg-emerald-950/30">
            <CardHeader>
              <CardTitle className="text-base text-emerald-900 dark:text-emerald-200">
                Save Your Client Credentials Now (Shown Once)
              </CardTitle>
              <CardDescription>
                Client <strong>{revealedSecret.app_name}</strong> (secret v
                {revealedSecret.secret_version})
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-2 text-sm font-mono">
              <div>
                <span className="font-sans text-xs uppercase text-muted-foreground">
                  client_id:{" "}
                </span>
                <span>{revealedSecret.client_id}</span>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-sans text-xs uppercase text-muted-foreground">
                  client_secret:{" "}
                </span>
                <span className="break-all">{revealedSecret.client_secret}</span>
                <Button
                  type="button"
                  size="xs"
                  variant="outline"
                  onClick={() => void copySecret()}
                >
                  <CopyIcon className="h-3.5 w-3.5" />
                  {copiedSecret ? "Copied" : "Copy Secret"}
                </Button>
              </div>
            </CardContent>
          </Card>
        )}

        <div className="grid gap-6 lg:grid-cols-12">
          <Card className="lg:col-span-5">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <KeyIcon className="h-4 w-4 text-emerald-600" />
                Register External HIS App
              </CardTitle>
              <CardDescription>
                Select the minimum SMART on FHIR scopes required by your EMR
                connector.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={handleRegister} className="space-y-4">
                <div className="space-y-1.5">
                  <label htmlFor="his-app-name" className="text-sm font-medium">
                    Application Name
                  </label>
                  <Input
                    id="his-app-name"
                    required
                    minLength={2}
                    placeholder="e.g., Bahmni Pharmacy Bridge"
                    value={appName}
                    onChange={(e) => setAppName(e.target.value)}
                  />
                </div>

                <div className="space-y-2">
                  <span className="text-sm font-medium">
                    Allowed SMART on FHIR Scopes
                  </span>
                  <div className="grid gap-2">
                    {SMART_SCOPE_OPTIONS.map((scope) => (
                      <label
                        key={scope}
                        className="flex items-center gap-2 rounded-md border border-border px-3 py-2 text-xs font-mono cursor-pointer hover:bg-muted/40"
                      >
                        <input
                          type="checkbox"
                          checked={selectedScopes.includes(scope)}
                          onChange={() => toggleScope(scope)}
                        />
                        <span>{scope}</span>
                      </label>
                    ))}
                  </div>
                </div>

                <Button
                  type="submit"
                  className="w-full"
                  disabled={
                    submitting || !accessToken || selectedScopes.length === 0
                  }
                >
                  <AddIcon className="h-4 w-4" />
                  {submitting ? "Generating Credentials..." : "Generate Client ID & Secret"}
                </Button>
              </form>
            </CardContent>
          </Card>

          <Card className="lg:col-span-7">
            <CardHeader>
              <CardTitle className="text-base">
                Registered HIS Clients ({clients.length})
              </CardTitle>
              <CardDescription>
                Rotate secrets periodically or revoke compromised clients
                immediately.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              {loading ? (
                <div className="space-y-2">
                  <Skeleton className="h-16 w-full" />
                  <Skeleton className="h-16 w-full" />
                </div>
              ) : clients.length === 0 ? (
                <p className="text-sm text-muted-foreground">
                  No external HIS clients registered yet for this hospital.
                </p>
              ) : (
                clients.map((item) => (
                  <div
                    key={item.id}
                    className="rounded-lg border border-border p-4 space-y-2"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <p className="font-semibold text-sm">{item.app_name}</p>
                        <p className="text-xs font-mono text-muted-foreground">
                          {item.client_id} · prefix {item.secret_prefix}… · v
                          {item.secret_version}
                        </p>
                      </div>
                      <Badge variant={item.is_active ? "success" : "critical"}>
                        {item.is_active ? "Active" : "Revoked"}
                      </Badge>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {item.allowed_scopes.map((sc) => (
                        <Badge key={sc} variant="outline" className="font-mono text-[11px]">
                          {sc}
                        </Badge>
                      ))}
                    </div>
                    {item.is_active && (
                      <div className="flex flex-wrap gap-2 pt-1">
                        <Button
                          type="button"
                          size="xs"
                          variant="outline"
                          onClick={() => void handleRotate(item.client_id)}
                        >
                          <RefreshIcon className="h-3.5 w-3.5" />
                          Rotate Secret
                        </Button>
                        <Button
                          type="button"
                          size="xs"
                          variant="destructive"
                          onClick={() => void handleRevoke(item.client_id)}
                        >
                          <TrashBinTrashIcon className="h-3.5 w-3.5" />
                          Revoke Client
                        </Button>
                      </div>
                    )}
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </AppShell>
  );
}
