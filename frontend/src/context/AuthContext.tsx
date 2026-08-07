import React, { createContext, useContext, useEffect, useState, useCallback } from "react";
import { router } from "expo-router";
import { api, setToken, clearToken, getToken, setUnauthorizedHandler } from "@/src/api/client";

type User = {
  id: string;
  phone: string;
  shop_name: string;
  owner_name: string;
  shop_type: string;
  address?: string;
  license_number?: string;
} | null;

type AuthState = {
  user: User;
  authed: boolean;
  loading: boolean;
  sendOtp: (phone: string) => Promise<{ dev_mode: boolean; dev_otp?: string; phone: string }>;
  verifyOtp: (phone: string, code: string) => Promise<{ is_new_user: boolean }>;
  setupShop: (data: any) => Promise<void>;
  refreshUser: () => Promise<void>;
  logout: () => Promise<void>;
};

const AuthContext = createContext<AuthState>({} as AuthState);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User>(null);
  const [authed, setAuthed] = useState(false);
  const [loading, setLoading] = useState(true);

  const refreshUser = useCallback(async () => {
    try {
      const me = await api("/auth/me");
      setUser(me);
    } catch {
      // A 401 here is handled by the unauthorized handler below (which
      // resets `authed` too). Any other failure (network blip, 404 for a
      // genuinely new user with no shop yet) just means "no profile yet" —
      // `authed` should stay as-is.
      setUser(null);
    }
  }, []);

  // Wired once so a 401 from *any* screen — not just this mount check —
  // clears the session and bounces to Login. Without this, a token that
  // goes invalid mid-session (expired, revoked) leaves the user stuck on
  // whatever screen they were on, still showing as logged in.
  useEffect(() => {
    setUnauthorizedHandler(() => {
      clearToken();
      setUser(null);
      setAuthed(false);
      router.replace("/login");
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    (async () => {
      const token = await getToken();
      if (token) {
        setAuthed(true);
        await refreshUser();
      }
      setLoading(false);
    })();
  }, [refreshUser]);

  const sendOtp = async (phone: string) => {
    return api("/auth/send-otp", { method: "POST", body: { phone }, auth: false });
  };

  const verifyOtp = async (phone: string, code: string) => {
    const res = await api<{ token: string; is_new_user: boolean; user: User }>("/auth/verify-otp", {
      method: "POST",
      body: { phone, code },
      auth: false,
    });
    await setToken(res.token);
    setAuthed(true);
    setUser(res.user);
    return { is_new_user: res.is_new_user };
  };

  const setupShop = async (data: any) => {
    const u = await api("/auth/setup-shop", { method: "POST", body: data });
    setUser(u);
  };

  const logout = async () => {
    try {
      await api("/auth/logout", { method: "POST" });
    } catch {
      // best-effort — still clear local session even if the server call fails
    }
    await clearToken();
    setUser(null);
    setAuthed(false);
  };

  return (
    <AuthContext.Provider
      value={{ user, authed, loading, sendOtp, verifyOtp, setupShop, refreshUser, logout }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export const useAuth = () => useContext(AuthContext);
