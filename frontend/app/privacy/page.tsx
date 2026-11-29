"use client";

import { DownloadIcon } from "@solar-icons/react/linear/download";
import { LinkMinimalistic2Icon } from "@solar-icons/react/linear/link-minimalistic-2";
import { ShieldCheckIcon } from "@solar-icons/react/linear/shield-check";
import { UsersGroupRoundedIcon } from "@solar-icons/react/linear/users-group-rounded";
import Link from "next/link";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { AppShell } from "@/components/app-shell";
import { Alert } from "@/components/ui/alert";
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
  fetchHospitalConsents,
  getApiBaseUrl,
  type HospitalConsent,
} from "@/lib/api/client";
import { useHospitalSession } from "@/lib/hospital-session";

interface ConsentHistoryItem {
  id: string;
  hospital_id: string;
  hospital_name: string;
  purpose: string;
  scope: string;
  status: string;
  granted_at: string;
  expires_at: string;
  revoked_at: string | null;
  chain_tx_hash: string | null;
}

interface AccessAuditItem {
  audit_event_id: string;
  entity_type: string;
  event_type: string;
  actor_sub: string | null;
  hospital_id: string | null;
  purpose: string | null;
  chain_tx_hash: string | null;
  created_at: string;
}

interface ConsentHistoryResponse {
  patient_id: string;
  consents: ConsentHistoryItem[];
  access_logs: AccessAuditItem[];
}

export default function PrivacyConsentHistoryPage() {
  const { activeHospital, accessToken } = useHospitalSession();
  const isHospitalSession = Boolean(activeHospital && accessToken);

  const [hospitalConsents, setHospitalConsents] = useState<HospitalConsent[]>(
    []
  );
  const [uidFilter, setUidFilter] = useState("");

  const [patientId, setPatientId] = useState("");
  const [history, setHistory] = useState<ConsentHistoryResponse | null>(null);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadHospitalConsents = useCallback(async (uid?: string) => {
    setLoading(true);
    setError(null);
    try {
      const items = await fetchHospitalConsents(uid);
      setHospitalConsents(items);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to load hospital DPDP consents."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!isHospitalSession) {
      return;
    }
    let cancelled = false;
    fetchHospitalConsents()
      .then((items) => {
        if (!cancelled) {
          setHospitalConsents(items);
          setError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(
            err instanceof Error
              ? err.message
              : "Unable to load hospital DPDP consents."
          );
        }
      });
    return () => {
      cancelled = true;
    };
  }, [isHospitalSession]);

  async function handleHospitalLookup(e: FormEvent) {
    e.preventDefault();
    const cleaned = uidFilter.replace(/\D/g, "");
    if (cleaned.length > 0 && cleaned.length !== 10) {
      setError("Enter a 10-digit patient UID or leave blank to view all.");
      return;
    }
    await loadHospitalConsents(cleaned || undefined);
  }

  async function handlePatientLookup(e: FormEvent) {
    e.preventDefault();
    if (!patientId.trim()) {
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const headers: HeadersInit = {};
      if (accessToken) {
        headers.Authorization = `Bearer ${accessToken}`;
      }
      const res = await fetch(
        `${getApiBaseUrl()}/api/v1/dpdp/consents/history?patient_id=${encodeURIComponent(
          patientId.trim()
        )}`,
        { headers }
      );
      if (!res.ok) {
        const body = (await res.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail ?? `HTTP ${res.status}`);
      }
      setHistory((await res.json()) as ConsentHistoryResponse);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to load DPDP consent history."
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <AppShell>
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-2xl font-bold tracking-tight">
              DPDP Consent History &amp; Audit Ledger
            </h1>
            <p className="text-sm text-muted-foreground">
              Inspect explicit consent grants, revocations, expirations, and
              off-chain/on-chain access trails under India&apos;s DPDP Act 2023.
            </p>
          </div>
          <Badge variant="outline">India ap-south-1 Residency</Badge>
        </div>

        <Card className="border-primary/20 bg-primary/5">
          <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3">
            <div>
              <CardTitle className="flex items-center gap-2 text-base">
                <LinkMinimalistic2Icon className="h-4 w-4 text-primary" />
                Need to Link a Patient or Add Medical Reports?
              </CardTitle>
              <CardDescription>
                Enter the patient&apos;s 10-digit UID on the Patients page to
                trigger their mobile confirmation popup and unlock medical
                reports.
              </CardDescription>
            </div>
            <Link href="/patients">
              <Button className="gap-2">
                <UsersGroupRoundedIcon className="h-4 w-4" />
                Open Patient Link &amp; Reports
              </Button>
            </Link>
          </CardHeader>
        </Card>

        {isHospitalSession ? (
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <ShieldCheckIcon className="h-4 w-4 text-emerald-600" />
                Consents Granted to {activeHospital?.name}
              </CardTitle>
              <CardDescription>
                Filter by a patient&apos;s 10-digit MediLink UID or leave blank
                to view all consents granted to your hospital.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <form
                onSubmit={handleHospitalLookup}
                className="flex flex-wrap gap-3"
              >
                <Input
                  inputMode="numeric"
                  maxLength={10}
                  placeholder="Optional 10-digit Patient UID"
                  value={uidFilter}
                  onChange={(e) =>
                    setUidFilter(e.target.value.replace(/\D/g, "").slice(0, 10))
                  }
                  className="max-w-md font-mono"
                />
                <Button type="submit" disabled={loading}>
                  <DownloadIcon className="mr-1.5 h-4 w-4" />
                  {loading ? "Loading..." : "Load Hospital Consents"}
                </Button>
              </form>

              {error && (
                <Alert variant="destructive">
                  <span>{error}</span>
                </Alert>
              )}

              {hospitalConsents.length === 0 && !loading ? (
                <p className="text-sm text-muted-foreground">
                  No DPDP consents granted to this hospital yet. Use{" "}
                  <Link href="/patients" className="underline">
                    Patients
                  </Link>{" "}
                  to link a patient via their 10-digit UID.
                </p>
              ) : (
                <div className="grid gap-3 md:grid-cols-2">
                  {hospitalConsents.map((item) => (
                    <div
                      key={item.id}
                      className="rounded-lg border border-border p-3 text-sm space-y-1.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold">
                          {item.patient_name ?? "Patient (Consent Inactive)"}
                        </span>
                        <Badge
                          variant={
                            item.status === "granted" ? "success" : "critical"
                          }
                        >
                          {item.status}
                        </Badge>
                      </div>
                      {item.patient_uid && (
                        <p className="font-mono text-xs text-muted-foreground">
                          UID: {item.patient_uid}
                        </p>
                      )}
                      <p className="text-xs text-muted-foreground">
                        Purpose: {item.purpose} · Scope: {item.scope}
                      </p>
                      <p className="text-xs text-muted-foreground">
                        Granted: {new Date(item.granted_at).toLocaleString()} ·
                        Expires: {new Date(item.expires_at).toLocaleString()}
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        ) : (
          <>
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <ShieldCheckIcon className="h-4 w-4 text-emerald-600" />
                  Patient Consent History Lookup
                </CardTitle>
                <CardDescription>
                  Requires an authenticated patient JWT (`patient/Consent.read`).
                </CardDescription>
              </CardHeader>
              <CardContent>
                <form
                  onSubmit={handlePatientLookup}
                  className="flex flex-wrap gap-3"
                >
                  <Input
                    placeholder="Patient UUID"
                    value={patientId}
                    onChange={(e) => setPatientId(e.target.value)}
                    className="max-w-md"
                    required
                  />
                  <Button type="submit" disabled={loading}>
                    <DownloadIcon className="h-4 w-4" />
                    {loading ? "Loading..." : "Load Consent History"}
                  </Button>
                </form>
              </CardContent>
            </Card>

            {error && (
              <Alert variant="destructive">
                <span>{error}</span>
              </Alert>
            )}

            {history && (
              <div className="grid gap-6 lg:grid-cols-2">
                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">
                      Consent Grants ({history.consents.length})
                    </CardTitle>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    {history.consents.length === 0 ? (
                      <p className="text-sm text-muted-foreground">
                        No consent records found.
                      </p>
                    ) : (
                      history.consents.map((item) => (
                        <div
                          key={item.id}
                          className="rounded-lg border border-border p-3 text-sm space-y-1"
                        >
                          <div className="flex items-center justify-between">
                            <span className="font-semibold">
                              {item.hospital_name}
                            </span>
                            <Badge
                              variant={
                                item.status === "granted"
                                  ? "success"
                                  : "critical"
                              }
                            >
                              {item.status}
                            </Badge>
                          </div>
                          <p className="text-xs text-muted-foreground">
                            Purpose: {item.purpose} · Scope: {item.scope}
                          </p>
                          <p className="text-xs text-muted-foreground">
                            Granted:{" "}
                            {new Date(item.granted_at).toLocaleString()} ·
                            Expires:{" "}
                            {new Date(item.expires_at).toLocaleString()}
                          </p>
                          {item.chain_tx_hash && (
                            <p className="text-[11px] font-mono break-all text-muted-foreground">
                              Besu tx: {item.chain_tx_hash}
                            </p>
                          )}
                        </div>
                      ))
                    )}
                  </CardContent>
                </Card>

                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">
                      Access Audit Logs ({history.access_logs.length})
                    </CardTitle>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    {history.access_logs.length === 0 ? (
                      <p className="text-sm text-muted-foreground">
                        No clinical access events recorded yet.
                      </p>
                    ) : (
                      history.access_logs.map((ev) => (
                        <div
                          key={ev.audit_event_id}
                          className="rounded-lg border border-border p-3 text-xs space-y-1"
                        >
                          <div className="flex items-center justify-between font-medium">
                            <span>
                              {ev.entity_type} · {ev.event_type}
                            </span>
                            <span className="text-muted-foreground">
                              {new Date(ev.created_at).toLocaleString()}
                            </span>
                          </div>
                          {ev.actor_sub && (
                            <p className="text-muted-foreground">
                              Actor: {ev.actor_sub}
                            </p>
                          )}
                          {ev.chain_tx_hash && (
                            <p className="font-mono break-all text-muted-foreground">
                              Besu tx: {ev.chain_tx_hash}
                            </p>
                          )}
                        </div>
                      ))
                    )}
                  </CardContent>
                </Card>
              </div>
            )}
          </>
        )}
      </div>
    </AppShell>
  );
}
