const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ??
  "http://127.0.0.1:8000";

const ORGANIZATION_ID =
  process.env.NEXT_PUBLIC_ORGANIZATION_ID ??
  "1cad8116-ed16-4993-8e77-79b03bd7fccd";

const USER_ID =
  process.env.NEXT_PUBLIC_USER_ID ??
  "0a77e48f-b622-4e21-8e83-c11c9b25dd36";

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await fetch(
    `${API_BASE_URL}${path}`,
    {
      ...options,
      headers: {
        "Content-Type": "application/json",
        "X-Organization-ID": ORGANIZATION_ID,
        "X-User-ID": USER_ID,
        ...options.headers,
      },
    },
  );

  if (!response.ok) {
    const message =
      await response.text();

    throw new Error(
      message ||
        `API request failed with status ${response.status}`,
    );
  }

  return response.json() as Promise<T>;
}

export function getOrganizationId() {
  return ORGANIZATION_ID;
}