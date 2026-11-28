"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import {
  fetchHospitalDirectory,
  fetchHospitals,
  type Hospital,
} from "@/lib/api/client";
import {
  getActiveAccessToken,
  parseJwtClaims,
  setActiveAccessToken,
} from "@/lib/auth/pkce";

const STORAGE_HOSPITAL_KEY = "medilink.active_hospital_id";
const STORAGE_EMAIL_KEY = "medilink.staff_email";
const STORAGE_SOUND_KEY = "medilink.critical_sound_enabled";

interface HospitalSessionContextValue {
  hospitals: Hospital[];
  activeHospital: Hospital | null;
  loadingHospitals: boolean;
  hospitalsError: string | null;
  staffEmail: string | null;
  accessToken: string | null;
  authRoles: string[];
  soundEnabled: boolean;
  setActiveHospitalId: (id: string) => void;
  setSoundEnabled: (enabled: boolean) => void;
  signInPlaceholder: (email: string, hospitalId: string) => void;
  signInWithToken: (token: string) => Promise<void>;
  signOut: () => void;
  reloadHospitals: () => Promise<void>;
}

const HospitalSessionContext = createContext<HospitalSessionContextValue | null>(
  null
);

export function HospitalSessionProvider({ children }: { children: ReactNode }) {
  const [hospitals, setHospitals] = useState<Hospital[]>([]);
  const [activeHospitalId, setActiveHospitalIdState] = useState<string | null>(
    null
  );
  const [staffEmail, setStaffEmail] = useState<string | null>(null);
  const [accessToken, setAccessTokenState] = useState<string | null>(null);
  const [authRoles, setAuthRoles] = useState<string[]>([]);
  const [soundEnabled, setSoundEnabledState] = useState<boolean>(true);
  const [loadingHospitals, setLoadingHospitals] = useState<boolean>(true);
  const [hospitalsError, setHospitalsError] = useState<string | null>(null);

  const fetchAndApplyHospitals = useCallback(async () => {
    try {
      const list = getActiveAccessToken()
        ? await fetchHospitals(true)
        : await fetchHospitalDirectory();
      setHospitals(list);
      setHospitalsError(null);

      const savedId =
        typeof window !== "undefined"
          ? window.localStorage.getItem(STORAGE_HOSPITAL_KEY)
          : null;

      if (savedId && list.some((h) => h.id === savedId)) {
        setActiveHospitalIdState(savedId);
      } else if (list.length > 0) {
        setActiveHospitalIdState(list[0].id);
      }
    } catch (err) {
      setHospitalsError(
        err instanceof Error ? err.message : "Failed to load hospitals"
      );
    } finally {
      setLoadingHospitals(false);
    }
  }, []);

  const reloadHospitals = useCallback(async () => {
    setLoadingHospitals(true);
    await fetchAndApplyHospitals();
  }, [fetchAndApplyHospitals]);

  const setActiveHospitalId = useCallback((id: string) => {
    setActiveHospitalIdState(id);
    if (typeof window !== "undefined") {
      window.localStorage.setItem(STORAGE_HOSPITAL_KEY, id);
    }
  }, []);

  useEffect(() => {
    let active = true;
    async function hydrateSession() {
      await Promise.resolve();
      if (!active) {
        return;
      }
      if (typeof window !== "undefined") {
        const savedToken = getActiveAccessToken();
        if (savedToken) {
          const claims = parseJwtClaims(savedToken);
          const isExpired =
            typeof claims?.exp === "number" && claims.exp * 1000 <= Date.now();
          if (isExpired) {
            setActiveAccessToken(null);
            window.localStorage.removeItem(STORAGE_EMAIL_KEY);
          } else {
            setAccessTokenState(savedToken);
            if (claims?.realm_access?.roles) {
              setAuthRoles(claims.realm_access.roles);
            }
            const claimEmail =
              claims?.email ?? claims?.preferred_username ?? claims?.sub;
            if (claimEmail) {
              setStaffEmail(claimEmail);
            }
          }
        }
        const savedEmail = window.localStorage.getItem(STORAGE_EMAIL_KEY);
        if (savedEmail && !getActiveAccessToken()) {
          setStaffEmail(savedEmail);
        }
        const savedSound = window.localStorage.getItem(STORAGE_SOUND_KEY);
        if (savedSound !== null) {
          setSoundEnabledState(savedSound === "true");
        }
      }
      await fetchAndApplyHospitals();
    }
    void hydrateSession();
    return () => {
      active = false;
    };
  }, [fetchAndApplyHospitals]);

  const setSoundEnabled = useCallback((enabled: boolean) => {
    setSoundEnabledState(enabled);
    if (typeof window !== "undefined") {
      window.localStorage.setItem(STORAGE_SOUND_KEY, String(enabled));
    }
  }, []);

  const signInPlaceholder = useCallback(
    (email: string, hospitalId: string) => {
      setStaffEmail(email);
      setActiveHospitalId(hospitalId);
      if (typeof window !== "undefined") {
        window.localStorage.setItem(STORAGE_EMAIL_KEY, email);
      }
    },
    [setActiveHospitalId]
  );

  const signInWithToken = useCallback(
    async (token: string) => {
      setActiveAccessToken(token);
      setAccessTokenState(token);

      const claims = parseJwtClaims(token);
      const email =
        claims?.email ?? claims?.preferred_username ?? claims?.sub ?? "clinician";
      setStaffEmail(email);
      setAuthRoles(claims?.realm_access?.roles ?? []);
      if (typeof window !== "undefined") {
        window.localStorage.setItem(STORAGE_EMAIL_KEY, email);
      }
      if (claims?.hospital_id) {
        setActiveHospitalId(claims.hospital_id);
      }
      await fetchAndApplyHospitals();
    },
    [fetchAndApplyHospitals, setActiveHospitalId]
  );

  const signOut = useCallback(() => {
    setStaffEmail(null);
    setAccessTokenState(null);
    setAuthRoles([]);
    setActiveAccessToken(null);
    if (typeof window !== "undefined") {
      window.localStorage.removeItem(STORAGE_EMAIL_KEY);
    }
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") {
      return;
    }
    const handleUnauthorized = () => {
      signOut();
    };
    window.addEventListener("medilink:unauthorized", handleUnauthorized);
    return () => {
      window.removeEventListener("medilink:unauthorized", handleUnauthorized);
    };
  }, [signOut]);

  const activeHospital = useMemo(
    () => hospitals.find((h) => h.id === activeHospitalId) ?? hospitals[0] ?? null,
    [hospitals, activeHospitalId]
  );

  const value: HospitalSessionContextValue = useMemo(
    () => ({
      hospitals,
      activeHospital,
      loadingHospitals,
      hospitalsError,
      staffEmail,
      accessToken,
      authRoles,
      soundEnabled,
      setActiveHospitalId,
      setSoundEnabled,
      signInPlaceholder,
      signInWithToken,
      signOut,
      reloadHospitals,
    }),
    [
      hospitals,
      activeHospital,
      loadingHospitals,
      hospitalsError,
      staffEmail,
      accessToken,
      authRoles,
      soundEnabled,
      setActiveHospitalId,
      setSoundEnabled,
      signInPlaceholder,
      signInWithToken,
      signOut,
      reloadHospitals,
    ]
  );

  return (
    <HospitalSessionContext.Provider value={value}>
      {children}
    </HospitalSessionContext.Provider>
  );
}

export function useHospitalSession(): HospitalSessionContextValue {
  const ctx = useContext(HospitalSessionContext);
  if (!ctx) {
    throw new Error(
      "useHospitalSession must be used within HospitalSessionProvider"
    );
  }
  return ctx;
}
