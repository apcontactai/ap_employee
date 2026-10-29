import type { OrganizationContext } from "./auth-state";

const API_BASE_URL = (
  process.env.NEXT_PUBLIC_API_BASE_URL ??
  "http://localhost:8000"
).replace(/\/$/, "");

const UNSAFE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

export type SelfOrganizationMembership = {
  membership_id: string;
  organization_id: string;
  organization_name: string;
  status: "ACTIVE" | "INACTIVE";
  permissions: string[];
  legal_entities: SelfLegalEntity[];
};

export type SelfLegalEntity = {
  legal_entity_id: string;
  name: string;
  status: "ACTIVE" | "INACTIVE";
};

export type SelfContext = {
  user_id: string;
  display_name: string | null;
  memberships: SelfOrganizationMembership[];
};

export type OrganizationResourcePath = `/${string}`;

export type OrganizationApi = Readonly<{
  fetch: <T>(
    resourcePath: OrganizationResourcePath,
    options?: RequestInit,
  ) => Promise<T>;
  download: (resourcePath: OrganizationResourcePath) => Promise<Blob>;
}>;

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

let csrfToken: string | null = null;
let csrfRequest: Promise<string> | null = null;
const authenticationFailureHandlers = new Set<() => void>();

function notifyAuthenticationFailure() {
  csrfToken = null;

  for (const handler of authenticationFailureHandlers) {
    handler();
  }
}

async function responseMessage(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };

    if (typeof body.detail === "string" && body.detail.trim()) {
      return body.detail;
    }
  } catch {
    // A non-JSON error body is intentionally reduced to a status message.
  }

  return `API request failed with status ${response.status}`;
}

async function request<T>(
  path: string,
  options: RequestInit,
  includeCsrf: boolean,
  organizationId: string | null = null,
  responseKind: "json" | "blob" = "json",
): Promise<T> {
  const method = (options.method ?? "GET").toUpperCase();
  const headers = new Headers(options.headers);

  if (
    headers.has("X-User-ID") ||
    headers.has("Authorization") ||
    headers.has("X-Organization-ID")
  ) {
    throw new ApiError(
      0,
      "Authority headers are managed by the authenticated browser client.",
    );
  }

  if (organizationId !== null) {
    headers.set("X-Organization-ID", organizationId);
  }

  if (
    options.body !== undefined &&
    !(options.body instanceof FormData) &&
    !headers.has("Content-Type")
  ) {
    headers.set("Content-Type", "application/json");
  }

  if (includeCsrf && UNSAFE_METHODS.has(method)) {
    headers.set("X-CSRF-Token", await getCsrfToken());
  }

  let response: Response;

  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      method,
      headers,
      credentials: "include",
    });
  } catch {
    throw new ApiError(0, "The backend is unavailable. Please try again.");
  }

  if (response.status === 401) {
    notifyAuthenticationFailure();
  }

  if (!response.ok) {
    if (includeCsrf && UNSAFE_METHODS.has(method) && response.status === 403) {
      // Never retry a denied mutation. A later user action must obtain a new token.
      csrfToken = null;
    }

    throw new ApiError(response.status, await responseMessage(response));
  }

  if (response.status === 204) {
    return undefined as T;
  }

  if (responseKind === "blob") {
    const limit = 20 * 1024 * 1024;
    const length = Number(response.headers.get("Content-Length"));
    if (!Number.isSafeInteger(length) || length < 1 || length > limit) {
      throw new ApiError(502, "Document response is unavailable.");
    }
    const blob = await response.blob();
    if (blob.size !== length || !["application/pdf", "image/png", "image/jpeg"].includes(blob.type)) {
      throw new ApiError(502, "Document response is unavailable.");
    }
    return blob as T;
  }
  return response.json() as Promise<T>;
}

async function getCsrfToken(): Promise<string> {
  if (csrfToken) {
    return csrfToken;
  }

  if (!csrfRequest) {
    csrfRequest = request<{ csrf_token: string }>(
      "/api/v1/auth/csrf",
      { method: "GET", cache: "no-store" },
      false,
    )
      .then((result) => {
        if (!result.csrf_token) {
          throw new ApiError(502, "The CSRF response was invalid.");
        }

        csrfToken = result.csrf_token;
        return result.csrf_token;
      })
      .finally(() => {
        csrfRequest = null;
      });
  }

  return csrfRequest;
}

export function subscribeToAuthenticationFailure(handler: () => void) {
  authenticationFailureHandlers.add(handler);
  return () => {
    authenticationFailureHandlers.delete(handler);
  };
}

export function clearInMemoryCsrfToken() {
  csrfToken = null;
  csrfRequest = null;
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  return request<T>(path, options, true);
}

function organizationRequestPath(
  organizationId: string,
  resourcePath: OrganizationResourcePath,
): string {
  if (
    !resourcePath.startsWith("/") ||
    resourcePath.startsWith("//") ||
    resourcePath.includes("\\") ||
    resourcePath.includes("#")
  ) {
    throw new ApiError(0, "Organization API path is invalid.");
  }

  const encodedPathname = resourcePath.split("?", 1)[0];
  let pathname: string;

  try {
    pathname = decodeURIComponent(encodedPathname);
  } catch {
    throw new ApiError(0, "Organization API path is invalid.");
  }

  const hasTraversal = pathname
    .split("/")
    .some((segment) => segment === "." || segment === "..");
  const isSupportedResource = ["/invoices", "/vendors", "/intake-submissions", "/intake-workflow", "/documents", "/document-reviews", "/email-intake-route", "/inbound-messages"].some(
    (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`),
  );

  if (hasTraversal || !isSupportedResource) {
    throw new ApiError(0, "Organization API path is invalid.");
  }

  return `/api/v1/organizations/${encodeURIComponent(organizationId)}${resourcePath}`;
}

export function createOrganizationApi(
  organization: OrganizationContext | null,
): OrganizationApi | null {
  if (!organization || organization.kind !== "selected") {
    return null;
  }

  const { membership } = organization;
  const organizationId = membership.organization_id.trim();

  if (membership.status !== "ACTIVE" || !organizationId) {
    throw new ApiError(0, "Authenticated organization context is invalid.");
  }

  const organizationFetch = async <T>(
    resourcePath: OrganizationResourcePath,
    options: RequestInit = {},
  ): Promise<T> => {
    const path = organizationRequestPath(organizationId, resourcePath);
    return request<T>(
      path,
      options,
      true,
      organizationId,
    );
  };

  return Object.freeze({
    fetch: organizationFetch,
    download: (resourcePath: OrganizationResourcePath) => request<Blob>(
      organizationRequestPath(organizationId, resourcePath),
      { method: "GET", cache: "no-store" }, true, organizationId, "blob",
    ),
  });
}

export function getSelfContext(): Promise<SelfContext> {
  return apiFetch<SelfContext>("/api/v1/me", {
    method: "GET",
    cache: "no-store",
  });
}

export async function logoutBrowserSession(): Promise<void> {
  try {
    await apiFetch<void>("/api/v1/auth/logout", { method: "POST" });
  } finally {
    clearInMemoryCsrfToken();
  }
}

export function safeLocalReturnPath(value: string): string {
  if (
    !value ||
    value.length > 2048 ||
    !value.startsWith("/") ||
    value.startsWith("//") ||
    value.includes("\\") ||
    value.includes("#") ||
    [...value].some((character) => character.charCodeAt(0) < 32)
  ) {
    return "/";
  }

  return value;
}

export async function developmentBrowserLogin(): Promise<void> {
  return request<void>(
    "/api/v1/auth/development-login",
    { method: "POST" },
    false,
  );
}

export function browserLoginUrl(returnPath: string): string {
  const query = new URLSearchParams({
    return_to: safeLocalReturnPath(returnPath),
  });
  return `${API_BASE_URL}/api/v1/auth/login?${query.toString()}`;
}
