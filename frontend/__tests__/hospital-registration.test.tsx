import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import RegisterHospitalPage from "@/app/register/page";
import NewRequestPage from "@/app/requests/new/page";
import * as apiClient from "@/lib/api/client";

const mockPush = vi.fn();
const mockSignInWithToken = vi.fn();
let mockAccessToken: string | null = null;
let mockHospitals: apiClient.Hospital[] = [];

vi.mock("next/navigation", () => ({
  usePathname: () => "/requests/new",
  useRouter: () => ({ push: mockPush }),
}));

vi.mock("@/lib/hospital-session", () => ({
  useHospitalSession: () => ({
    hospitals: mockHospitals,
    activeHospital: mockAccessToken
      ? {
          id: "hosp-reg-1",
          name: "MetroCare Oncology",
          registration_no: "DL-REG-101",
          address: "Gurugram",
          verified: true,
          contact: "+91-124-4567890",
          latitude: 28.495,
          longitude: 77.0895,
          created_at: "2026-11-28T00:00:00Z",
        }
      : null,
    loadingHospitals: false,
    hospitalsError: null,
    staffEmail: mockAccessToken ? "admin@metrocare.in" : null,
    accessToken: mockAccessToken,
    authRoles: [],
    soundEnabled: true,
    setActiveHospitalId: vi.fn(),
    setSoundEnabled: vi.fn(),
    signInPlaceholder: vi.fn(),
    signInWithToken: mockSignInWithToken,
    signOut: vi.fn(),
    reloadHospitals: vi.fn(),
  }),
}));

describe("Hospital registration-first request flow", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    mockPush.mockReset();
    mockSignInWithToken.mockReset();
    mockAccessToken = null;
    mockHospitals = [];
  });

  it("requires hospital registration or sign-in before raising a request", () => {
    render(<NewRequestPage />);
    expect(
      screen.getByText(/Hospital Registration Required/i)
    ).toBeInTheDocument();
    expect(screen.getByText(/Register New Hospital/i)).toBeInTheDocument();
  });

  it("registers a new hospital, stores JWT session, and redirects to raise request", async () => {
    const regSpy = vi.spyOn(apiClient, "registerHospital").mockResolvedValue({
      hospital: {
        id: "hosp-reg-1",
        name: "MetroCare Oncology",
        registration_no: "DL-REG-101",
        address: "Sector 18, Gurugram",
        verified: true,
        contact: "+91-124-4567890",
        latitude: 28.495,
        longitude: 77.0895,
        created_at: "2026-11-28T00:00:00Z",
      },
      access_token: "header.payload.sig",
      token_type: "Bearer",
      expires_in: 900,
      email: "admin@metrocare.in",
    });
    mockSignInWithToken.mockResolvedValue(undefined);

    render(<RegisterHospitalPage />);
    fireEvent.change(screen.getByLabelText(/Hospital Name/i), {
      target: { value: "MetroCare Oncology" },
    });
    fireEvent.change(screen.getByLabelText(/HFR \/ Registration No\./i), {
      target: { value: "DL-REG-101" },
    });
    fireEvent.change(screen.getByLabelText(/Admin Staff Email/i), {
      target: { value: "admin@metrocare.in" },
    });
    fireEvent.change(screen.getByLabelText(/Emergency Contact/i), {
      target: { value: "+91-124-4567890" },
    });
    fireEvent.change(screen.getByLabelText(/Hospital Address/i), {
      target: { value: "Sector 18, Gurugram" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: /Register Hospital & Raise Request/i })
    );

    await waitFor(() => {
      expect(regSpy).toHaveBeenCalledTimes(1);
      expect(mockSignInWithToken).toHaveBeenCalledWith("header.payload.sig");
      expect(mockPush).toHaveBeenCalledWith("/requests/new");
    });
  });

  it("autofills hospital name and details from the current hospital list dropdown", async () => {
    mockHospitals = [
      {
        id: "hosp-dir-1",
        name: "AIIMS Delhi Trauma & Oncology Wing (Demo)",
        registration_no: "DL-AIIMS-001",
        address: "Ansari Nagar East, New Delhi",
        verified: true,
        contact: "+91-11-26588500",
        latitude: 28.5672,
        longitude: 77.21,
        created_at: "2026-11-28T00:00:00Z",
      },
    ];

    render(<RegisterHospitalPage />);

    const trigger = screen.getByLabelText(/Autofill from Existing Hospital List/i);
    fireEvent.click(trigger);

    const option = await screen.findByText(
      /AIIMS Delhi Trauma & Oncology Wing \(Demo\) \(DL-AIIMS-001\)/i
    );
    fireEvent.click(option);

    expect(screen.getByLabelText(/Hospital Name/i)).toHaveValue(
      "AIIMS Delhi Trauma & Oncology Wing (Demo)"
    );
    expect(screen.getByLabelText(/Emergency Contact/i)).toHaveValue(
      "+91-11-26588500"
    );
    expect(screen.getByLabelText(/Hospital Address/i)).toHaveValue(
      "Ansari Nagar East, New Delhi"
    );
  });
});
