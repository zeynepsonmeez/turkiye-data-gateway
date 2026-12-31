import { createContext, useCallback, useContext, useMemo, useState } from "react";
import type { ReactNode } from "react";

/**
 * The dashboard session token.
 *
 * Kept in sessionStorage: it survives a reload but not closing the tab, and is not shared
 * across tabs. Like any script-readable storage it is exposed to XSS, which is why the
 * site sends a strict Content-Security-Policy and renders no HTML from the API. The token
 * itself expires after 12 hours and is revoked on sign-out.
 */

const KEY = "tdg.session";

interface StoredSession {
  token: string;
  expiresAt: string;
}

interface SessionState {
  token: string | null;
  signIn: (token: string, expiresAt: string) => void;
  signOut: () => void;
}

const SessionContext = createContext<SessionState | null>(null);

function read(): StoredSession | null {
  try {
    const raw = sessionStorage.getItem(KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StoredSession;
    if (new Date(parsed.expiresAt).getTime() <= Date.now()) return null;
    return parsed;
  } catch {
    return null;
  }
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<StoredSession | null>(read);

  const signIn = useCallback((token: string, expiresAt: string) => {
    const next = { token, expiresAt };
    setSession(next);
    try {
      sessionStorage.setItem(KEY, JSON.stringify(next));
    } catch {
      /* kept in memory only */
    }
  }, []);

  const signOut = useCallback(() => {
    setSession(null);
    try {
      sessionStorage.removeItem(KEY);
    } catch {
      /* nothing stored */
    }
  }, []);

  const value = useMemo(
    () => ({ token: session?.token ?? null, signIn, signOut }),
    [session, signIn, signOut],
  );
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionState {
  const value = useContext(SessionContext);
  if (!value) throw new Error("useSession must be used inside SessionProvider");
  return value;
}
