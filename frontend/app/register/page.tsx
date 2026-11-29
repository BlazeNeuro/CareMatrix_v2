"use client";

import { HospitalIcon } from "@solar-icons/react/linear/hospital";
import { MapPointIcon } from "@solar-icons/react/linear/map-point";
import { ShieldCheckIcon } from "@solar-icons/react/linear/shield-check";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, useSyncExternalStore, type FormEvent } from "react";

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
import { registerHospital } from "@/lib/api/client";
import { useHospitalSession } from "@/lib/hospital-session";

const emptySubscribe = () => () => {};

export default function RegisterHospitalPage() {
  const router = useRouter();
  const { hospitals, loadingHospitals, signInWithToken } = useHospitalSession();
  const isHydrated = useSyncExternalStore(
    emptySubscribe,
    () => true,
    () => false
  );

  const [selectedDirectoryId, setSelectedDirectoryId] = useState<string | null>(
    null
  );
  const [name, setName] = useState("");
  const [registrationNo, setRegistrationNo] = useState("");
  const [adminEmail, setAdminEmail] = useState("");
  const [contact, setContact] = useState("");
  const [address, setAddress] = useState("");
  const [latitude, setLatitude] = useState("28.6139");
  const [longitude, setLongitude] = useState("77.2090");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function handleDirectorySelect(hospitalId: string | null) {
    if (!hospitalId) {
      return;
    }
    setSelectedDirectoryId(hospitalId);
    const selected = hospitals.find((h) => h.id === hospitalId);
    if (!selected) {
      return;
    }
    setName(selected.name);
    setContact(selected.contact);
    setAddress(selected.address);
    setLatitude(String(selected.latitude));
    setLongitude(String(selected.longitude));
  }

  function handleUseCurrentLocation() {
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      setError("Geolocation is not supported by this browser.");
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLatitude(pos.coords.latitude.toFixed(6));
        setLongitude(pos.coords.longitude.toFixed(6));
        setError(null);
      },
      () => {
        setError("Unable to retrieve your current location.");
      }
    );
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const lat = Number.parseFloat(latitude);
    const lon = Number.parseFloat(longitude);
    if (Number.isNaN(lat) || lat < -90 || lat > 90) {
      setError("Latitude must be between -90 and 90.");
      return;
    }
    if (Number.isNaN(lon) || lon < -180 || lon > 180) {
      setError("Longitude must be between -180 and 180.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      const res = await registerHospital({
        name: name.trim(),
        registration_no: registrationNo.trim(),
        admin_email: adminEmail.trim(),
        contact: contact.trim(),
        address: address.trim(),
        latitude: lat,
        longitude: lon,
      });
      await signInWithToken(res.access_token);
      router.push("/requests/new");
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to register hospital"
      );
      setSubmitting(false);
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-50 px-4 py-10 dark:bg-zinc-950">
      <Card className="w-full max-w-xl">
        <CardHeader className="space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-emerald-600 text-white">
                <HospitalIcon className="h-5 w-5" />
              </span>
              <span className="text-lg font-bold tracking-tight">MediLink</span>
            </div>
            <Badge variant="outline">Step 1: Hospital Onboarding</Badge>
          </div>
          <CardTitle className="text-xl">Register Your Hospital</CardTitle>
          <CardDescription>
            Register your hospital node to join the geospatial emergency network
            and raise resource requests.
          </CardDescription>
        </CardHeader>

        <CardContent className="space-y-4">
          {error && <Alert variant="destructive">{error}</Alert>}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="space-y-1.5">
              <label
                htmlFor="hospital-directory-select"
                className="text-sm font-medium"
              >
                Autofill from Existing Hospital List (Optional)
              </label>
              <Select
                value={selectedDirectoryId}
                onValueChange={handleDirectorySelect}
                disabled={loadingHospitals || hospitals.length === 0}
                items={hospitals.map((hospital) => ({
                  value: hospital.id,
                  label: `${hospital.name} (${hospital.registration_no})`,
                }))}
              >
                <SelectTrigger id="hospital-directory-select" className="w-full">
                  <SelectValue
                    placeholder={
                      loadingHospitals
                        ? "Loading current hospital list..."
                        : hospitals.length > 0
                          ? "Select a hospital to autofill name & details"
                          : "No hospitals in directory yet"
                    }
                  />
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

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <label htmlFor="hospital-name" className="text-sm font-medium">
                  Hospital Name
                </label>
                <Input
                  id="hospital-name"
                  list="hospital-name-options"
                  required
                  placeholder="e.g. City Care Oncology Hospital"
                  value={name}
                  onChange={(e) => {
                    const nextName = e.target.value;
                    setName(nextName);
                    const matched = hospitals.find(
                      (h) => h.name.toLowerCase() === nextName.trim().toLowerCase()
                    );
                    if (matched) {
                      setSelectedDirectoryId(matched.id);
                      setContact(matched.contact);
                      setAddress(matched.address);
                      setLatitude(String(matched.latitude));
                      setLongitude(String(matched.longitude));
                    }
                  }}
                />
                <datalist id="hospital-name-options">
                  {hospitals.map((hospital) => (
                    <option key={hospital.id} value={hospital.name} />
                  ))}
                </datalist>
              </div>

              <div className="space-y-1.5">
                <label htmlFor="registration-no" className="text-sm font-medium">
                  HFR / Registration No.
                </label>
                <Input
                  id="registration-no"
                  required
                  placeholder="e.g. DL-NCR-HFR-101"
                  value={registrationNo}
                  onChange={(e) => setRegistrationNo(e.target.value)}
                />
              </div>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <label htmlFor="admin-email" className="text-sm font-medium">
                  Admin Staff Email
                </label>
                <Input
                  id="admin-email"
                  type="email"
                  required
                  placeholder="admin@hospital.in"
                  value={adminEmail}
                  onChange={(e) => setAdminEmail(e.target.value)}
                />
              </div>

              <div className="space-y-1.5">
                <label htmlFor="contact-phone" className="text-sm font-medium">
                  Emergency Contact
                </label>
                <Input
                  id="contact-phone"
                  required
                  placeholder="+91-11-23456789"
                  value={contact}
                  onChange={(e) => setContact(e.target.value)}
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <label htmlFor="hospital-address" className="text-sm font-medium">
                Hospital Address
              </label>
              <Input
                id="hospital-address"
                required
                placeholder="Street, Locality, City, PIN"
                value={address}
                onChange={(e) => setAddress(e.target.value)}
              />
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-sm font-medium">
                  Coordinates (WGS84 for PostGIS ring radius)
                </span>
                <Button
                  type="button"
                  size="xs"
                  variant="outline"
                  onClick={handleUseCurrentLocation}
                >
                  <MapPointIcon className="h-3.5 w-3.5" />
                  Use Current Location
                </Button>
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-1">
                  <label htmlFor="latitude" className="text-xs text-muted-foreground">
                    Latitude
                  </label>
                  <Input
                    id="latitude"
                    type="number"
                    step="any"
                    required
                    value={latitude}
                    onChange={(e) => setLatitude(e.target.value)}
                  />
                </div>
                <div className="space-y-1">
                  <label htmlFor="longitude" className="text-xs text-muted-foreground">
                    Longitude
                  </label>
                  <Input
                    id="longitude"
                    type="number"
                    step="any"
                    required
                    value={longitude}
                    onChange={(e) => setLongitude(e.target.value)}
                  />
                </div>
              </div>
            </div>

            <Button
              type="submit"
              size="lg"
              className="w-full"
              disabled={!isHydrated || submitting}
            >
              {submitting
                ? "Registering Hospital..."
                : "Register Hospital & Raise Request"}
            </Button>
          </form>

          <div className="flex items-center justify-between text-xs text-muted-foreground pt-1">
            <span>Already registered on MediLink?</span>
            <Link href="/login" className="font-medium text-emerald-700 hover:underline">
              Sign in instead
            </Link>
          </div>

          <div className="flex items-start gap-2 rounded-lg bg-muted/60 p-3 text-xs text-muted-foreground">
            <ShieldCheckIcon className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
            <span>
              Your hospital coordinates power PostGIS ring broadcasting (5 km to
              100 km) without exposing patient PII before consent.
            </span>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
