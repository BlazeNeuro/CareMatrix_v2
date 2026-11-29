"use client";

import { PlaneIcon } from "@solar-icons/react/linear/plane";
import { ShieldWarningIcon } from "@solar-icons/react/linear/shield-warning";
import { UserPlusIcon } from "@solar-icons/react/linear/user-plus";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { AppShell } from "@/components/app-shell";
import { Alert } from "@/components/ui/alert";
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
  createRequest,
  type RequestUrgency,
  type ResourceType,
} from "@/lib/api/client";
import { useHospitalSession } from "@/lib/hospital-session";

const RESOURCE_TYPE_OPTIONS: { value: ResourceType; label: string }[] = [
  { value: "medicine", label: "Medicine / Oncology Drug" },
  { value: "blood", label: "Blood Product" },
  { value: "bed", label: "ICU / Specialist Bed" },
  { value: "equipment", label: "Medical Equipment" },
];

const URGENCY_OPTIONS: { value: RequestUrgency; label: string }[] = [
  { value: "critical", label: "Critical (10 km start, expands every 2 min)" },
  { value: "medium", label: "Medium (5 km start, expands every 10 min)" },
  { value: "low", label: "Low (5 km start, expands every 30 min)" },
];

export default function NewRequestPage() {
  const router = useRouter();
  const { activeHospital, accessToken, loadingHospitals } = useHospitalSession();

  const [resourceType, setResourceType] = useState<ResourceType>("medicine");
  const [resourceName, setResourceName] = useState("");
  const [quantity, setQuantity] = useState("1");
  const [urgency, setUrgency] = useState<RequestUrgency>("critical");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const startingRadiusKm = urgency === "critical" ? 10 : 5;
  const timeoutMinutes =
    urgency === "critical" ? 2 : urgency === "medium" ? 10 : 30;

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!activeHospital) {
      setError("Please select an active hospital first.");
      return;
    }

    const parsedQty = Number.parseInt(quantity, 10);
    if (Number.isNaN(parsedQty) || parsedQty <= 0) {
      setError("Quantity must be a positive whole number.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      const created = await createRequest({
        hospital_id: activeHospital.id,
        resource_type: resourceType,
        resource_name: resourceName.trim(),
        quantity: parsedQty,
        urgency,
      });
      router.push(`/requests/${created.id}`);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to broadcast request"
      );
      setSubmitting(false);
    }
  }

  return (
    <AppShell>
      <div className="mx-auto max-w-2xl space-y-6">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">
            Raise Emergency Request
          </h1>
          <p className="text-sm text-muted-foreground">
            Broadcast an anonymized resource need to verified hospitals nearby.
          </p>
        </div>

        {!accessToken ? (
          <Card>
            <CardHeader>
              <CardTitle>Hospital Registration Required</CardTitle>
              <CardDescription>
                Step 1: Register your hospital (or sign in as an already
                registered hospital) before raising an emergency request.
              </CardDescription>
            </CardHeader>
            <CardContent className="flex flex-wrap gap-3">
              <Link href="/register">
                <Button type="button">
                  <UserPlusIcon className="h-4 w-4" />
                  Register New Hospital
                </Button>
              </Link>
              <Link href="/login">
                <Button type="button" variant="outline">
                  Sign In to Registered Hospital
                </Button>
              </Link>
            </CardContent>
          </Card>
        ) : (
        <Card>
          <CardHeader>
            <CardTitle>Request Details</CardTitle>
            <CardDescription>
              Originating hospital:{" "}
              <strong>{activeHospital?.name ?? "Loading..."}</strong>
            </CardDescription>
          </CardHeader>

          <CardContent>
            <form onSubmit={handleSubmit} className="space-y-5">
              {error && <Alert variant="destructive">{error}</Alert>}

              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <label htmlFor="resource-type" className="text-sm font-medium">
                    Resource Type
                  </label>
                  <Select
                    value={resourceType}
                    onValueChange={(value) => {
                      if (value) {
                        setResourceType(value as ResourceType);
                      }
                    }}
                    items={RESOURCE_TYPE_OPTIONS}
                  >
                    <SelectTrigger id="resource-type" className="w-full">
                      <SelectValue placeholder="Select resource type" />
                    </SelectTrigger>
                    <SelectContent>
                      {RESOURCE_TYPE_OPTIONS.map((opt) => (
                        <SelectItem key={opt.value} value={opt.value}>
                          {opt.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>

                <div className="space-y-1.5">
                  <label htmlFor="urgency" className="text-sm font-medium">
                    Urgency
                  </label>
                  <Select
                    value={urgency}
                    onValueChange={(value) => {
                      if (value) {
                        setUrgency(value as RequestUrgency);
                      }
                    }}
                    items={URGENCY_OPTIONS}
                  >
                    <SelectTrigger id="urgency" className="w-full">
                      <SelectValue placeholder="Select urgency" />
                    </SelectTrigger>
                    <SelectContent>
                      {URGENCY_OPTIONS.map((opt) => (
                        <SelectItem key={opt.value} value={opt.value}>
                          {opt.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              </div>

              <div className="grid gap-4 sm:grid-cols-[1fr_140px]">
                <div className="space-y-1.5">
                  <label htmlFor="resource-name" className="text-sm font-medium">
                    Resource Name
                  </label>
                  <Input
                    id="resource-name"
                    required
                    placeholder="e.g. Docetaxel 80mg IV Vial"
                    value={resourceName}
                    onChange={(e) => setResourceName(e.target.value)}
                  />
                </div>

                <div className="space-y-1.5">
                  <label htmlFor="quantity" className="text-sm font-medium">
                    Quantity
                  </label>
                  <Input
                    id="quantity"
                    type="number"
                    min={1}
                    max={100000}
                    required
                    value={quantity}
                    onChange={(e) => setQuantity(e.target.value)}
                  />
                </div>
              </div>

              <Alert variant="warning" className="text-xs">
                <ShieldWarningIcon className="h-4 w-4 shrink-0" />
                <div>
                  <p className="font-semibold">
                    DPDP Act 2023 Privacy Safeguard
                  </p>
                  <p>
                    Do not include patient names, phone numbers, or ABHA IDs.
                    Initial broadcast covers{" "}
                    <strong>{startingRadiusKm} km</strong> and expands
                    automatically every <strong>{timeoutMinutes} min</strong>{" "}
                    (up to 100 km) if unanswered.
                  </p>
                </div>
              </Alert>

              <div className="flex items-center justify-end gap-3">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => router.push("/dashboard")}
                >
                  Cancel
                </Button>
                <Button
                  type="submit"
                  disabled={submitting || loadingHospitals || !activeHospital}
                >
                  <PlaneIcon className="h-4 w-4" />
                  {submitting ? "Broadcasting..." : "Broadcast Request"}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
        )}
      </div>
    </AppShell>
  );
}
