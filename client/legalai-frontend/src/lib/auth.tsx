import { createContext, useContext, useState, useEffect, type ReactNode } from "react";
import type { AuthUser } from "@/lib/api/auth";
import { getMe } from "@/lib/api/auth";
import { ApiError } from "@/lib/api/client";

interface AuthState {
  user: AuthUser | null;
  isAuthenticated: boolean;
  loading: boolean;
  setAuth: (user: AuthUser) => void;
  clearAuth: () => void;
}

const AuthContext = createContext<AuthState>({
  user: null,
  isAuthenticated: false,
  loading: true,
  setAuth: () => {},
  clearAuth: () => {},
});

export function AuthProvider({
  children,
  initialUser,
}: {
  children: ReactNode;
  initialUser: AuthUser | null;
}) {
  // initialUser comes from the root route loader (server-fetched via HTTP-only cookie),
  // so both the server render and the initial client render start with the same value.
  // The effect below re-validates against the live API and keeps localStorage in sync.
  const [user, setUser] = useState<AuthUser | null>(initialUser);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    getMe(controller.signal)
      .then((res) => {
        localStorage.setItem("auth_user", JSON.stringify(res.user));
        setUser(res.user);
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        // Only clear session on explicit auth failure — not on network errors,
        // 404 (backend not deployed), or server errors.
        if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
          localStorage.removeItem("auth_user");
          setUser(null);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, []);

  function setAuth(u: AuthUser) {
    localStorage.setItem("auth_user", JSON.stringify(u));
    setUser(u);
  }

  function clearAuth() {
    localStorage.removeItem("auth_user");
    setUser(null);
  }

  return (
    <AuthContext.Provider value={{ user, isAuthenticated: !!user, loading, setAuth, clearAuth }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}
