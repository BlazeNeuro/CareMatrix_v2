"use client";

import { CheckCircleIcon } from "@solar-icons/react/linear/check-circle";
import { ClockCircleIcon } from "@solar-icons/react/linear/clock-circle";
import { CloseIcon } from "@solar-icons/react/linear/close";
import { CloseCircleIcon } from "@solar-icons/react/linear/close-circle";
import { CloudUploadIcon } from "@solar-icons/react/linear/cloud-upload";
import { DownloadIcon } from "@solar-icons/react/linear/download";
import { FileAddIcon } from "@solar-icons/react/linear/file-add";
import { FileTextIcon } from "@solar-icons/react/linear/file-text";
import { LinkMinimalistic2Icon } from "@solar-icons/react/linear/link-minimalistic-2";
import { PaperclipIcon } from "@solar-icons/react/linear/paperclip";
import { RefreshIcon } from "@solar-icons/react/linear/refresh";
import { ShieldCheckIcon } from "@solar-icons/react/linear/shield-check";
import { UserCheckIcon } from "@solar-icons/react/linear/user-check";
import Link from "next/link";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type DragEvent,
  type FormEvent,
} from "react";
import { toast } from "sonner";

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
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  addLinkedPatientReport,
  createPatientLinkRequest,
  fetchLinkedPatientReportFile,
  fetchLinkedPatientReports,
  fetchPatientLinkStatus,
  uploadLinkedPatientReport,
  type PatientLinkRequest,
  type PatientReport,
} from "@/lib/api/client";
import { useHospitalSession } from "@/lib/hospital-session";
import { cn } from "@/lib/utils";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function PatientsPage() {
  const { activeHospital, accessToken } = useHospitalSession();

  const [uidInput, setUidInput] = useState("");
  const [linking, setLinking] = useState(false);
  const [linkError, setLinkError] = useState<string | null>(null);
  const [linkRequest, setLinkRequest] = useState<PatientLinkRequest | null>(null);

  const [reports, setReports] = useState<PatientReport[]>([]);
  const [loadingReports, setLoadingReports] = useState(false);
  const [reportsError, setReportsError] = useState<string | null>(null);

  const [resourceType, setResourceType] = useState("DiagnosticReport");
  const [reportTitle, setReportTitle] = useState("");
  const [reportSummary, setReportSummary] = useState("");
  const [attachedFile, setAttachedFile] = useState<File | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [savingReport, setSavingReport] = useState(false);
  const [downloadingReportId, setDownloadingReportId] = useState<string | null>(
    null
  );
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const loadReports = useCallback(async (patientId: string) => {
    setLoadingReports(true);
    setReportsError(null);
    try {
      const items = await fetchLinkedPatientReports(patientId);
      setReports(items);
    } catch (err) {
      setReportsError(
        err instanceof Error ? err.message : "Unable to load patient reports"
      );
    } finally {
      setLoadingReports(false);
    }
  }, []);

  // Poll link confirmation while waiting for the patient's mobile popup response.
  useEffect(() => {
    if (!linkRequest || linkRequest.status !== "pending") {
      return;
    }

    let cancelled = false;
    const poll = async () => {
      try {
        const updated = await fetchPatientLinkStatus(linkRequest.id);
        if (cancelled) return;
        setLinkRequest(updated);
        if (updated.status === "confirmed" && updated.patient_id) {
          toast.success(
            `Linked with ${updated.patient_name ?? `UID ${updated.patient_uid}`}`
          );
          void loadReports(updated.patient_id);
        } else if (updated.status === "rejected") {
          toast.error("Patient declined the link request on their device.");
        }
      } catch {
        // Ignore transient polling failures and retry on next interval.
      }
    };

    const interval = window.setInterval(() => {
      void poll();
    }, 2500);

    return () => {
      cancelled = true;
      window.clearInterval(interval);
    };
  }, [linkRequest, loadReports]);

  async function handleRequestLink(e: FormEvent) {
    e.preventDefault();
    const cleaned = uidInput.replace(/\D/g, "");
    if (!/^\d{10}$/.test(cleaned)) {
      setLinkError("Enter a valid 10-digit patient UID.");
      return;
    }

    setLinking(true);
    setLinkError(null);
    setReports([]);
    setReportsError(null);
    try {
      const created = await createPatientLinkRequest(cleaned);
      setLinkRequest(created);
      if (created.status === "confirmed" && created.patient_id) {
        toast.success(
          `Already linked with ${created.patient_name ?? `UID ${created.patient_uid}`}`
        );
        await loadReports(created.patient_id);
      } else {
        toast.info("Confirmation popup sent to patient device.");
      }
    } catch (err) {
      setLinkError(
        err instanceof Error ? err.message : "Failed to initiate patient link"
      );
    } finally {
      setLinking(false);
    }
  }

  function handleSelectFile(file: File | null | undefined) {
    if (!file) return;
    if (file.size === 0) {
      toast.error("Selected file is empty.");
      return;
    }
    if (file.size > 20 * 1024 * 1024) {
      toast.error("File exceeds 20 MiB upload limit.");
      return;
    }
    const lowerName = file.name.toLowerCase();
    const allowedExt = /\.(pdf|jpe?g|png|webp|gif)$/.test(lowerName);
    const allowedMime =
      file.type === "application/pdf" ||
      /^image\/(jpeg|jpg|png|webp|gif)$/.test(file.type);
    if (!allowedExt && !allowedMime) {
      toast.error("Only PDF and image files (PDF, JPG, PNG, WEBP, GIF) are allowed.");
      return;
    }
    setAttachedFile(file);
    if (!reportTitle.trim()) {
      const base = file.name.replace(/\.[^/.]+$/, "").replace(/[_-]+/g, " ");
      setReportTitle(base);
    }
    if (!reportSummary.trim()) {
      setReportSummary(`Attached clinical document: ${file.name}`);
    }
    setResourceType("DocumentReference");
  }

  function handleDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
    const droppedFile = e.dataTransfer.files?.[0];
    handleSelectFile(droppedFile);
  }

  function handleDragOver(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    e.stopPropagation();
    if (!isDragging) {
      setIsDragging(true);
    }
  }

  function handleDragLeave(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
  }

  async function handleOpenAttachment(report: PatientReport) {
    if (!linkRequest?.patient_id) return;
    setDownloadingReportId(report.id);
    try {
      const { blob } = await fetchLinkedPatientReportFile(
        linkRequest.patient_id,
        report.id
      );
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.target = "_blank";
      anchor.rel = "noopener";
      anchor.download = report.original_filename ?? "medical-report";
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 10000);
    } catch (err) {
      toast.error(
        err instanceof Error ? err.message : "Unable to download file"
      );
    } finally {
      setDownloadingReportId(null);
    }
  }

  async function handleAddReport(e: FormEvent) {
    e.preventDefault();
    if (!linkRequest?.patient_id) {
      return;
    }
    const cleanTitle = reportTitle.trim();
    const cleanSummary =
      reportSummary.trim() ||
      (attachedFile ? `Attached clinical file: ${attachedFile.name}` : "");
    if (cleanTitle.length < 2 || cleanSummary.length < 2) {
      toast.error("Please enter both report title and clinical summary.");
      return;
    }

    setSavingReport(true);
    try {
      const created = attachedFile
        ? await uploadLinkedPatientReport(linkRequest.patient_id, {
            file: attachedFile,
            fhir_resource_type: resourceType,
            title: cleanTitle,
            summary: cleanSummary,
          })
        : await addLinkedPatientReport(linkRequest.patient_id, {
            fhir_resource_type: resourceType,
            title: cleanTitle,
            summary: cleanSummary,
          });
      setReports((prev) => [created, ...prev]);
      setReportTitle("");
      setReportSummary("");
      setAttachedFile(null);
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
      toast.success(
        attachedFile
          ? "Patient file & clinical report published."
          : "Medical report saved to patient FHIR record."
      );
    } catch (err) {
      toast.error(
        err instanceof Error ? err.message : "Failed to save medical report"
      );
    } finally {
      setSavingReport(false);
    }
  }

  return (
    <AppShell>
      <div className="mx-auto max-w-5xl space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-2xl font-bold tracking-tight">
              Patient Link & Medical Reports
            </h1>
            <p className="text-sm text-muted-foreground">
              Enter a patient&apos;s 10-digit MediLink UID to send a confirmation
              popup to their device and access or add medical reports.
            </p>
          </div>
          {activeHospital && (
            <Badge variant="outline" className="gap-1.5 px-3 py-1">
              <ShieldCheckIcon className="h-3.5 w-3.5 text-emerald-600" />
              {activeHospital.name}
            </Badge>
          )}
        </div>

        {!accessToken || !activeHospital ? (
          <Card>
            <CardHeader>
              <CardTitle>Hospital Sign In Required</CardTitle>
              <CardDescription>
                Sign in or register your hospital before requesting patient
                record links.
              </CardDescription>
            </CardHeader>
            <CardContent className="flex flex-wrap gap-2">
              <Link href="/login">
                <Button>Hospital Sign In</Button>
              </Link>
              <Link href="/register">
                <Button variant="outline">Register Hospital</Button>
              </Link>
            </CardContent>
          </Card>
        ) : (
          <>
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <LinkMinimalistic2Icon className="h-4 w-4 text-primary" />
                  Link Patient by 10-Digit UID
                </CardTitle>
                <CardDescription>
                  Ask the patient for their 10-digit UID shown at the top of
                  their MediLink mobile app.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                <form
                  onSubmit={handleRequestLink}
                  className="flex flex-col gap-3 sm:flex-row sm:items-end"
                >
                  <div className="flex-1 space-y-1.5">
                    <label
                      htmlFor="patient-uid"
                      className="text-xs font-medium text-muted-foreground"
                    >
                      10-Digit Patient UID
                    </label>
                    <Input
                      id="patient-uid"
                      inputMode="numeric"
                      maxLength={10}
                      placeholder="e.g. 4829103847"
                      value={uidInput}
                      onChange={(e) =>
                        setUidInput(e.target.value.replace(/\D/g, "").slice(0, 10))
                      }
                      className="font-mono text-base tracking-widest"
                    />
                  </div>
                  <Button type="submit" disabled={linking || uidInput.length !== 10}>
                    {linking ? "Sending..." : "Send Link Confirmation"}
                  </Button>
                </form>

                {linkError && <Alert variant="destructive">{linkError}</Alert>}

                {linkRequest && (
                  <div className="rounded-lg border bg-muted/40 p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2.5">
                        {linkRequest.status === "pending" && (
                          <ClockCircleIcon className="h-4 w-4 animate-pulse text-amber-600" />
                        )}
                        {linkRequest.status === "confirmed" && (
                          <CheckCircleIcon className="h-4 w-4 text-emerald-600" />
                        )}
                        {(linkRequest.status === "rejected" ||
                          linkRequest.status === "expired") && (
                          <CloseCircleIcon className="h-4 w-4 text-destructive" />
                        )}
                        <div>
                          <p className="text-sm font-semibold">
                            UID:{" "}
                            <span className="font-mono">
                              {linkRequest.patient_uid}
                            </span>
                            {linkRequest.patient_name
                              ? ` — ${linkRequest.patient_name}`
                              : ""}
                          </p>
                          <p className="text-xs text-muted-foreground">
                            {linkRequest.status === "pending" &&
                              "Waiting for the patient to tap Confirm Link on their Android app..."}
                            {linkRequest.status === "confirmed" &&
                              "Patient confirmed link. Active 72-hour DPDP report consent granted."}
                            {linkRequest.status === "rejected" &&
                              "Patient declined the link confirmation request."}
                            {linkRequest.status === "expired" &&
                              "Link confirmation request expired. Submit again to resend."}
                          </p>
                        </div>
                      </div>
                      <Badge
                        variant={
                          linkRequest.status === "confirmed"
                            ? "success"
                            : linkRequest.status === "pending"
                              ? "medium"
                              : "critical"
                        }
                      >
                        {linkRequest.status.toUpperCase()}
                      </Badge>
                    </div>
                  </div>
                )}
              </CardContent>
            </Card>

            {linkRequest?.status === "confirmed" && linkRequest.patient_id && (
              <div className="grid gap-6 lg:grid-cols-5">
                <Card className="lg:col-span-3">
                  <CardHeader className="flex flex-row items-center justify-between gap-2">
                    <div>
                      <CardTitle className="flex items-center gap-2 text-base">
                        <FileTextIcon className="h-4 w-4 text-primary" />
                        Patient Medical Reports
                      </CardTitle>
                      <CardDescription>
                        Existing HL7 FHIR records for{" "}
                        <span className="font-medium text-foreground">
                          {linkRequest.patient_name}
                        </span>
                      </CardDescription>
                    </div>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={loadingReports}
                      onClick={() => void loadReports(linkRequest.patient_id!)}
                    >
                      <RefreshIcon className="mr-1.5 h-3.5 w-3.5" />
                      Refresh
                    </Button>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    {reportsError && (
                      <Alert variant="destructive">{reportsError}</Alert>
                    )}
                    {loadingReports && reports.length === 0 ? (
                      <p className="py-6 text-center text-sm text-muted-foreground">
                        Loading patient medical reports...
                      </p>
                    ) : reports.length === 0 ? (
                      <div className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
                        No medical reports recorded yet for this patient. Use
                        the form to add their first clinical report.
                      </div>
                    ) : (
                      reports.map((report) => (
                        <div
                          key={report.id}
                          className="space-y-2 rounded-lg border p-3.5"
                        >
                          <div className="flex flex-wrap items-start justify-between gap-2">
                            <div>
                              <h3 className="text-sm font-semibold">
                                {report.title}
                              </h3>
                              <p className="text-xs text-muted-foreground">
                                {report.hospital_name} &bull;{" "}
                                {new Date(report.report_date).toLocaleString()}
                              </p>
                            </div>
                            <Badge variant="outline">
                              {report.fhir_resource_type}
                            </Badge>
                          </div>
                          <p className="text-sm text-foreground/90">
                            {report.summary}
                          </p>
                          {report.original_filename &&
                            report.original_filename !==
                              "clinical-note.json" && (
                              <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border bg-muted/40 px-3 py-2">
                                <div className="flex items-center gap-2 text-xs">
                                  <PaperclipIcon className="h-3.5 w-3.5 text-primary" />
                                  <span className="font-medium">
                                    {report.original_filename}
                                  </span>
                                  {report.file_size_bytes != null && (
                                    <span className="text-muted-foreground">
                                      ({formatBytes(report.file_size_bytes)})
                                    </span>
                                  )}
                                </div>
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  disabled={downloadingReportId === report.id}
                                  onClick={() =>
                                    void handleOpenAttachment(report)
                                  }
                                  className="h-7 gap-1.5 text-xs"
                                >
                                  <DownloadIcon className="h-3 w-3" />
                                  {downloadingReportId === report.id
                                    ? "Opening..."
                                    : "Download"}
                                </Button>
                              </div>
                            )}
                          <p className="font-mono text-[11px] text-muted-foreground">
                            SHA-256: {report.sha256_hash.slice(0, 16)}&hellip; (
                            {report.s3_region})
                          </p>
                        </div>
                      ))
                    )}
                  </CardContent>
                </Card>

                <Card className="lg:col-span-2">
                  <CardHeader>
                    <CardTitle className="flex items-center gap-2 text-base">
                      <FileAddIcon className="h-4 w-4 text-primary" />
                      Add Medical Report
                    </CardTitle>
                    <CardDescription>
                      Publish a new clinical note or diagnostic report directly
                      to this patient&apos;s record.
                    </CardDescription>
                  </CardHeader>
                  <CardContent>
                    <form onSubmit={handleAddReport} className="space-y-4">
                      <div className="space-y-1.5">
                        <label
                          htmlFor="report-type"
                          className="text-xs font-medium text-muted-foreground"
                        >
                          FHIR Resource Type
                        </label>
                        <Select
                          value={resourceType}
                          onValueChange={(value) => {
                            if (value) {
                              setResourceType(value);
                            }
                          }}
                          items={[
                            { value: "DiagnosticReport", label: "DiagnosticReport" },
                            { value: "Observation", label: "Observation" },
                            { value: "DocumentReference", label: "DocumentReference" },
                            { value: "MedicationStatement", label: "MedicationStatement" },
                          ]}
                        >
                          <SelectTrigger id="report-type" className="w-full">
                            <SelectValue placeholder="Select FHIR resource type" />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value="DiagnosticReport">
                              DiagnosticReport
                            </SelectItem>
                            <SelectItem value="Observation">Observation</SelectItem>
                            <SelectItem value="DocumentReference">
                              DocumentReference
                            </SelectItem>
                            <SelectItem value="MedicationStatement">
                              MedicationStatement
                            </SelectItem>
                          </SelectContent>
                        </Select>
                      </div>

                      <div className="space-y-1.5">
                        <label
                          htmlFor="report-title"
                          className="text-xs font-medium text-muted-foreground"
                        >
                          Report Title
                        </label>
                        <Input
                          id="report-title"
                          placeholder="e.g. Complete Blood Count & CRP"
                          value={reportTitle}
                          onChange={(e) => setReportTitle(e.target.value)}
                          required
                        />
                      </div>

                      <div className="space-y-1.5">
                        <label
                          htmlFor="report-summary"
                          className="text-xs font-medium text-muted-foreground"
                        >
                          Clinical Findings & Summary
                        </label>
                        <textarea
                          id="report-summary"
                          rows={5}
                          placeholder="Enter clinical findings, vitals, impression, and prescribed follow-up..."
                          value={reportSummary}
                          onChange={(e) => setReportSummary(e.target.value)}
                          required
                          className="flex w-full rounded-md border border-input bg-background px-3 py-2 text-sm shadow-xs placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                        />
                      </div>

                      <div className="space-y-1.5">
                        <label className="text-xs font-medium text-muted-foreground">
                          Attach Record File (Drag &amp; Drop or Browse)
                        </label>
                        <input
                          ref={fileInputRef}
                          type="file"
                          className="hidden"
                          accept=".pdf,.jpg,.jpeg,.png,.webp,.gif,application/pdf,image/jpeg,image/png,image/webp,image/gif"
                          onChange={(e) =>
                            handleSelectFile(e.target.files?.[0])
                          }
                        />
                        <div
                          role="button"
                          tabIndex={0}
                          onDragOver={handleDragOver}
                          onDragLeave={handleDragLeave}
                          onDrop={handleDrop}
                          onClick={() => fileInputRef.current?.click()}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" || e.key === " ") {
                              e.preventDefault();
                              fileInputRef.current?.click();
                            }
                          }}
                          className={cn(
                            "flex cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed px-4 py-5 text-center transition-colors",
                            isDragging
                              ? "border-primary bg-primary/10"
                              : "border-muted-foreground/30 hover:border-primary/60 hover:bg-muted/40"
                          )}
                        >
                          <CloudUploadIcon className="mb-2 h-6 w-6 text-muted-foreground" />
                          <p className="text-xs font-medium">
                            {isDragging
                              ? "Drop PDF or image file here"
                              : "Drag & drop a PDF or image file here"}
                          </p>
                          <p className="mt-0.5 text-[11px] text-muted-foreground">
                            Allowed: PDF, JPG, PNG, WEBP, GIF (max 20 MB)
                          </p>
                        </div>

                        {attachedFile && (
                          <div className="flex items-center justify-between gap-2 rounded-md border bg-muted/50 px-3 py-2 text-xs">
                            <div className="flex min-w-0 items-center gap-2">
                              <PaperclipIcon className="h-3.5 w-3.5 shrink-0 text-primary" />
                              <span className="truncate font-medium">
                                {attachedFile.name}
                              </span>
                              <span className="shrink-0 text-muted-foreground">
                                ({formatBytes(attachedFile.size)})
                              </span>
                            </div>
                            <button
                              type="button"
                              aria-label="Remove attached file"
                              onClick={() => {
                                setAttachedFile(null);
                                if (fileInputRef.current) {
                                  fileInputRef.current.value = "";
                                }
                              }}
                              className="rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
                            >
                              <CloseIcon className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        )}
                      </div>

                      <Button
                        type="submit"
                        className="w-full gap-2"
                        disabled={savingReport}
                      >
                        <UserCheckIcon className="h-4 w-4" />
                        {savingReport
                          ? attachedFile
                            ? "Uploading File & Saving..."
                            : "Publishing Report..."
                          : attachedFile
                            ? "Upload Attachment & Add Report"
                            : "Add Report to Record"}
                      </Button>
                    </form>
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
