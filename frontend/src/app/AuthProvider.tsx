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
  ApiError,
  browserLoginUrl,
  clearInMemoryCsrfToken,
  createOrganizationApi,
  developmentBrowserLogin,
  getSelfContext,
  logoutBrowserSession,
  subscribeToAuthenticationFailure,
  type OrganizationApi,
  type SelfContext,
} from "../lib/api";
import {
  deriveLegalEntityContext,
  deriveOrganizationContext,
  type LegalEntityContext,
  type OrganizationContext,
} from "../lib/auth-state";

type AuthenticationStatus =
  | "loading"
  | "authenticated"
  | "unauthenticated"
  | "unavailable";

type AuthContextValue = {
  status: AuthenticationStatus;
  self: SelfContext | null;
  organization: OrganizationContext | null;
  organizationApi: OrganizationApi | null;
  legalEntity: LegalEntityContext | null;
  message: string | null;
  retry: () => Promise<void>;
  login: () => void;
  logout: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

function currentReturnPath() {
  return `${window.location.pathname}${window.location.search}`;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthenticationStatus>("loading");
  const [self, setSelf] = useState<SelfContext | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const becomeUnauthenticated = useCallback(() => {
    clearInMemoryCsrfToken();
    setSelf(null);
    setStatus("unauthenticated");
    setMessage("Your session has expired. Sign in to continue.");
  }, []);

  const loadSession = useCallback(async () => {
    try {
      const currentSelf = await getSelfContext();
      setSelf(currentSelf);
      setStatus("authenticated");
    } catch (error) {
      setSelf(null);

      if (error instanceof ApiError && error.status === 401) {
        setStatus("unauthenticated");
        setMessage(null);
        return;
      }

      setStatus("unavailable");
      setMessage(
        error instanceof ApiError && error.status === 403
          ? "Your identity is authenticated but is not authorized for this application."
          : "Authentication status could not be verified. The backend may be unavailable.",
      );
    }
  }, []);

  const retry = useCallback(async () => {
    setStatus("loading");
    setMessage(null);
    await loadSession();
  }, [loadSession]);

  useEffect(() => {
    const unsubscribe = subscribeToAuthenticationFailure(
      becomeUnauthenticated,
    );
    const startup = window.setTimeout(() => {
      void loadSession();
    }, 0);

    return () => {
      window.clearTimeout(startup);
      unsubscribe();
    };
  }, [becomeUnauthenticated, loadSession]);

  const login = useCallback(async () => {
    if (process.env.NODE_ENV === "development") {
      try {
        await developmentBrowserLogin();
        await loadSession();
        return;
      } catch (error) {
        if (!(error instanceof ApiError) || error.status !== 404) {
          setMessage(
            error instanceof Error
              ? error.message
              : "Development authentication failed.",
          );
          setStatus("unavailable");
          return;
        }
      }
    }

    window.location.assign(browserLoginUrl(currentReturnPath()));
  }, [loadSession]);

  const logout = useCallback(async () => {
    setMessage(null);

    try {
      await logoutBrowserSession();
      setSelf(null);
      setStatus("unauthenticated");
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        setSelf(null);
        setStatus("unauthenticated");
        setMessage("Your session has already expired.");
        return;
      }

      setMessage(
        error instanceof ApiError && error.status === 403
          ? "Logout was denied. Refresh the page and try again."
          : "Logout could not be completed. Your session may still be active.",
      );
    }
  }, []);

  const organization = useMemo(
    () => (self ? deriveOrganizationContext(self) : null),
    [self],
  );
  const organizationApi = useMemo(
    () => createOrganizationApi(organization),
    [organization],
  );
  const legalEntity = useMemo(
    () =>
      organization?.kind === "selected"
        ? deriveLegalEntityContext(organization.membership)
        : null,
    [organization],
  );
  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      self,
      organization,
      organizationApi,
      legalEntity,
      message,
      retry,
      login,
      logout,
    }),
    [
      status,
      self,
      organization,
      organizationApi,
      legalEntity,
      message,
      retry,
      login,
      logout,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);

  if (!context) {
    throw new Error("useAuth must be used within AuthProvider.");
  }

  return context;
}

export function useOrganizationApi(): OrganizationApi {
  const { organizationApi } = useAuth();

  if (!organizationApi) {
    throw new Error("An active organization has not been selected.");
  }

  return organizationApi;
}

function AccessScreen({ children }: { children: ReactNode }) {
  return (
    <main className="auth-boundary">
      <section className="auth-card">{children}</section>
    </main>
  );
}

export function AuthenticatedBoundary({ children }: { children: ReactNode }) {
  const { status, organization, message, login, logout, retry } = useAuth();

  if (status === "loading") {
    return (
      <AccessScreen>
        <div className="brand-mark">AI</div>
        <h1>Checking your session</h1>
        <p>Connecting securely to the AP Employee backend.</p>
      </AccessScreen>
    );
  }

  if (status === "unauthenticated") {
    return (
      <AccessScreen>
        <div className="brand-mark">AI</div>
        <h1>Sign in to AI Employee</h1>
        <p>{message ?? "Use your organization identity to continue."}</p>
        <button className="primary-button" type="button" onClick={login}>
          Sign in
        </button>
      </AccessScreen>
    );
  }

  if (status === "unavailable") {
    return (
      <AccessScreen>
        <div className="brand-mark">AI</div>
        <h1>Authentication unavailable</h1>
        <p>{message}</p>
        <button className="primary-button" type="button" onClick={() => void retry()}>
          Try again
        </button>
      </AccessScreen>
    );
  }

  if (!organization || organization.kind === "none") {
    return (
      <AccessScreen>
        <div className="brand-mark">AI</div>
        <h1>No active organization</h1>
        <p>Your local user does not have an active organization membership.</p>
        {message && <p className="auth-error">{message}</p>}
        <button className="secondary-button" type="button" onClick={() => void logout()}>
          Sign out
        </button>
      </AccessScreen>
    );
  }

  if (organization.kind === "selection_required") {
    return (
      <AccessScreen>
        <div className="brand-mark">AI</div>
        <h1>Organization selection required</h1>
        <p>
          Your account has multiple active memberships. Choosing one is deferred
          to the organization-selection milestone; none was selected automatically.
        </p>
        {message && <p className="auth-error">{message}</p>}
        <button className="secondary-button" type="button" onClick={() => void logout()}>
          Sign out
        </button>
      </AccessScreen>
    );
  }

  return children;
}
