import assert from "node:assert/strict";
import { afterEach, test } from "node:test";

import {
  ApiError,
  apiFetch,
  browserLoginUrl,
  clearInMemoryCsrfToken,
  createOrganizationApi,
  developmentBrowserLogin,
  getSelfContext,
  logoutBrowserSession,
  safeLocalReturnPath,
  subscribeToAuthenticationFailure,
} from "./api.ts";
import {
  deriveLegalEntityContext,
  deriveOrganizationContext,
  userInitials,
} from "./auth-state.ts";

const originalFetch = globalThis.fetch;

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function mockFetch(...responses) {
  const calls = [];
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options });
    const response = responses.shift();
    assert.ok(response, "received an unexpected fetch call");
    return response;
  };
  return calls;
}

afterEach(() => {
  globalThis.fetch = originalFetch;
  clearInMemoryCsrfToken();
});

test("authenticated startup uses /me with the browser cookie boundary", async () => {
  const self = {
    user_id: "user-1",
    display_name: "Asha Desai",
    memberships: [],
  };
  const calls = mockFetch(jsonResponse(self));

  assert.deepEqual(await getSelfContext(), self);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "http://localhost:8000/api/v1/me");
  assert.equal(calls[0].options.credentials, "include");
  assert.equal(new Headers(calls[0].options.headers).has("X-User-ID"), false);
  assert.equal(
    new Headers(calls[0].options.headers).has("X-Organization-ID"),
    false,
  );
});

test("unauthenticated startup and later session expiry notify the auth shell", async () => {
  const calls = mockFetch(jsonResponse({ detail: "Authentication is required." }, 401));
  let failures = 0;
  const unsubscribe = subscribeToAuthenticationFailure(() => {
    failures += 1;
  });

  await assert.rejects(getSelfContext(), (error) => {
    assert.ok(error instanceof ApiError);
    assert.equal(error.status, 401);
    return true;
  });

  unsubscribe();
  assert.equal(failures, 1);
  assert.equal(calls.length, 1);
});

test("403 remains an authorization denial and does not become a login transition", async () => {
  mockFetch(jsonResponse({ detail: "Permission denied." }, 403));
  let failures = 0;
  const unsubscribe = subscribeToAuthenticationFailure(() => {
    failures += 1;
  });

  await assert.rejects(apiFetch("/api/v1/protected"), (error) => {
    assert.ok(error instanceof ApiError);
    assert.equal(error.status, 403);
    return true;
  });

  unsubscribe();
  assert.equal(failures, 0);
});

test("backend unavailability is distinct from an unauthenticated session", async () => {
  let failures = 0;
  const unsubscribe = subscribeToAuthenticationFailure(() => {
    failures += 1;
  });
  globalThis.fetch = async () => {
    throw new TypeError("network unavailable");
  };

  await assert.rejects(getSelfContext(), (error) => {
    assert.ok(error instanceof ApiError);
    assert.equal(error.status, 0);
    return true;
  });

  unsubscribe();
  assert.equal(failures, 0);
});

test("browser callers cannot inject authority headers", async () => {
  let calls = 0;
  globalThis.fetch = async () => {
    calls += 1;
    return jsonResponse({ ok: true });
  };

  await assert.rejects(
    apiFetch("/api/v1/me", { headers: { "X-User-ID": "spoofed" } }),
    ApiError,
  );
  await assert.rejects(
    apiFetch("/api/v1/me", { headers: { Authorization: "Bearer spoofed" } }),
    ApiError,
  );
  await assert.rejects(
    apiFetch("/api/v1/protected", {
      headers: { "X-Organization-ID": "spoofed" },
    }),
    ApiError,
  );
  assert.equal(calls, 0);
});

test("unsafe cookie request obtains CSRF once and sends it only as a header", async () => {
  const calls = mockFetch(
    jsonResponse({ csrf_token: "csrf-secret" }),
    jsonResponse({ ok: true }),
  );

  await apiFetch("/api/v1/mutation", {
    method: "POST",
    body: JSON.stringify({ value: 1 }),
  });

  assert.equal(calls.length, 2);
  assert.equal(calls[0].url, "http://localhost:8000/api/v1/auth/csrf");
  assert.equal(calls[0].options.method, "GET");
  assert.equal(calls[1].options.credentials, "include");
  assert.equal(
    new Headers(calls[1].options.headers).get("X-CSRF-Token"),
    "csrf-secret",
  );
  assert.equal(calls[1].options.body, JSON.stringify({ value: 1 }));
  assert.equal(new Headers(calls[1].options.headers).has("X-User-ID"), false);
});

test("safe authenticated reads do not acquire or send CSRF", async () => {
  const calls = mockFetch(jsonResponse({ ok: true }));
  await apiFetch("/api/v1/read");

  assert.equal(calls.length, 1);
  assert.equal(new Headers(calls[0].options.headers).has("X-CSRF-Token"), false);
});

test("a denied mutation is not automatically retried", async () => {
  const calls = mockFetch(
    jsonResponse({ csrf_token: "csrf-secret" }),
    jsonResponse({ detail: "CSRF validation failed." }, 403),
  );

  await assert.rejects(
    apiFetch("/api/v1/mutation", { method: "DELETE" }),
    (error) => error instanceof ApiError && error.status === 403,
  );
  assert.equal(calls.length, 2);
});

test("logout follows the CSRF contract and clears the in-memory token", async () => {
  const calls = mockFetch(
    jsonResponse({ csrf_token: "logout-csrf" }),
    new Response(null, { status: 204 }),
    jsonResponse({ csrf_token: "next-csrf" }),
    jsonResponse({ ok: true }),
  );

  await logoutBrowserSession();
  assert.equal(calls[1].url, "http://localhost:8000/api/v1/auth/logout");
  assert.equal(calls[1].options.method, "POST");
  assert.equal(
    new Headers(calls[0].options.headers).has("X-Organization-ID"),
    false,
  );
  assert.equal(
    new Headers(calls[1].options.headers).has("X-Organization-ID"),
    false,
  );
  assert.equal(
    new Headers(calls[1].options.headers).get("X-CSRF-Token"),
    "logout-csrf",
  );

  await apiFetch("/api/v1/mutation", { method: "POST" });
  assert.equal(calls[2].url, "http://localhost:8000/api/v1/auth/csrf");
});

test("login entry preserves only a safe local return path", () => {
  assert.equal(safeLocalReturnPath("/invoices?view=open"), "/invoices?view=open");
  assert.equal(safeLocalReturnPath("https://evil.example/path"), "/");
  assert.equal(safeLocalReturnPath("//evil.example/path"), "/");
  assert.equal(safeLocalReturnPath("/safe#fragment"), "/");

  const login = new URL(browserLoginUrl("/invoices?view=open"));
  assert.equal(login.pathname, "/api/v1/auth/login");
  assert.equal(login.searchParams.get("return_to"), "/invoices?view=open");
  assert.equal(login.searchParams.has("code"), false);
  assert.equal(login.searchParams.has("token"), false);
});

test("organization context selects exactly one active local membership", () => {
  const membership = {
    membership_id: "membership-1",
    organization_id: "organization-1",
    organization_name: "Acme India",
    status: "ACTIVE",
    permissions: ["invoice.read"],
  };
  const context = deriveOrganizationContext({
    user_id: "user-1",
    display_name: "Asha Desai",
    memberships: [membership],
  });

  assert.equal(context.kind, "selected");
  assert.equal(context.membership.organization_id, "organization-1");
  assert.equal(userInitials("Asha Desai"), "AD");
});

test("organization API binds one trusted header and route to the selected membership", async () => {
  const organization = deriveOrganizationContext({
    user_id: "user-1",
    display_name: "Asha Desai",
    memberships: [
      {
        membership_id: "membership-1",
        organization_id: "organization-from-me",
        organization_name: "Acme India",
        status: "ACTIVE",
        permissions: ["invoice.read"],
        legal_entities: [],
      },
    ],
  });
  const organizationApi = createOrganizationApi(organization);
  const calls = mockFetch(jsonResponse([]));

  assert.ok(organizationApi);
  await organizationApi.fetch("/invoices?limit=100");

  assert.equal(
    calls[0].url,
    "http://localhost:8000/api/v1/organizations/organization-from-me/invoices?limit=100",
  );
  const headers = new Headers(calls[0].options.headers);
  assert.equal(headers.get("X-Organization-ID"), "organization-from-me");
  assert.equal(
    [...headers.keys()].filter(
      (name) => name.toLowerCase() === "x-organization-id",
    ).length,
    1,
  );
});

test("organization API preserves CSRF while keeping CSRF acquisition unscoped", async () => {
  const organization = deriveOrganizationContext({
    user_id: "user-1",
    display_name: null,
    memberships: [
      {
        membership_id: "membership-1",
        organization_id: "organization-from-me",
        organization_name: "Acme India",
        status: "ACTIVE",
        permissions: ["invoice.process"],
        legal_entities: [],
      },
    ],
  });
  const organizationApi = createOrganizationApi(organization);
  const calls = mockFetch(
    jsonResponse({ csrf_token: "csrf-secret" }),
    jsonResponse({ ok: true }),
  );

  assert.ok(organizationApi);
  await organizationApi.fetch("/invoices/invoice-1/workflow/process", {
    method: "POST",
  });

  const csrfHeaders = new Headers(calls[0].options.headers);
  const businessHeaders = new Headers(calls[1].options.headers);
  assert.equal(calls[0].url, "http://localhost:8000/api/v1/auth/csrf");
  assert.equal(csrfHeaders.has("X-Organization-ID"), false);
  assert.equal(businessHeaders.get("X-CSRF-Token"), "csrf-secret");
  assert.equal(
    businessHeaders.get("X-Organization-ID"),
    "organization-from-me",
  );
});

test("organization API rejects caller authority headers and public routes", async () => {
  const organization = deriveOrganizationContext({
    user_id: "user-1",
    display_name: null,
    memberships: [
      {
        membership_id: "membership-1",
        organization_id: "organization-from-me",
        organization_name: "Acme India",
        status: "ACTIVE",
        permissions: [],
        legal_entities: [],
      },
    ],
  });
  const organizationApi = createOrganizationApi(organization);
  let calls = 0;
  globalThis.fetch = async () => {
    calls += 1;
    return jsonResponse({ ok: true });
  };

  assert.ok(organizationApi);
  await assert.rejects(
    organizationApi.fetch("/vendors", {
      headers: [
        ["X-Organization-ID", "attacker-one"],
        ["x-organization-id", "attacker-two"],
      ],
    }),
    ApiError,
  );
  await assert.rejects(
    organizationApi.fetch("/auth/logout", { method: "POST" }),
    ApiError,
  );
  assert.equal(calls, 0);
});

test("organization context refuses to select zero or multiple memberships", () => {
  const base = {
    membership_id: "membership-1",
    organization_id: "organization-1",
    organization_name: "Acme India",
    status: "ACTIVE",
    permissions: [],
  };
  const noMembership = deriveOrganizationContext({
    user_id: "user-1",
    display_name: null,
    memberships: [],
  });
  const multiple = deriveOrganizationContext({
    user_id: "user-1",
    display_name: null,
    memberships: [
      base,
      { ...base, membership_id: "membership-2", organization_id: "organization-2" },
    ],
  });

  assert.equal(noMembership.kind, "none");
  assert.equal(multiple.kind, "selection_required");
  assert.equal(multiple.memberships.length, 2);
  assert.equal(createOrganizationApi(noMembership), null);
  assert.equal(createOrganizationApi(multiple), null);
});
test("legal entity context selects exactly one active legal entity", () => {
  const context = deriveLegalEntityContext({
    membership_id: "membership-1",
    organization_id: "organization-1",
    organization_name: "Acme India",
    status: "ACTIVE",
    permissions: [],
    legal_entities: [
      {
        legal_entity_id: "legal-entity-1",
        name: "Acme India Pvt Ltd",
        status: "ACTIVE",
      },
      {
        legal_entity_id: "legal-entity-inactive",
        name: "Acme India Legacy",
        status: "INACTIVE",
      },
    ],
  });

  assert.equal(context.kind, "selected");
  assert.equal(context.legalEntity.legal_entity_id, "legal-entity-1");
});

test("legal entity context refuses to select zero or multiple active legal entities", () => {
  const baseMembership = {
    membership_id: "membership-1",
    organization_id: "organization-1",
    organization_name: "Acme India",
    status: "ACTIVE",
    permissions: [],
  };

  const none = deriveLegalEntityContext({
    ...baseMembership,
    legal_entities: [],
  });

  const multiple = deriveLegalEntityContext({
    ...baseMembership,
    legal_entities: [
      {
        legal_entity_id: "legal-entity-1",
        name: "Acme India Pvt Ltd",
        status: "ACTIVE",
      },
      {
        legal_entity_id: "legal-entity-2",
        name: "Acme Services Pvt Ltd",
        status: "ACTIVE",
      },
    ],
  });

  assert.equal(none.kind, "none");
  assert.equal(multiple.kind, "selection_required");
  assert.equal(multiple.legalEntities.length, 2);
});

test("development browser login creates a session without authority headers or CSRF", async () => {
  let capturedUrl;
  let capturedOptions;

  globalThis.fetch = async (url, options) => {
    capturedUrl = url;
    capturedOptions = options;
    return new Response(null, { status: 204 });
  };

  await developmentBrowserLogin();

  const requestUrl = new URL(capturedUrl);
  const headers = new Headers(capturedOptions.headers);

  assert.equal(requestUrl.pathname, "/api/v1/auth/development-login");
  assert.equal(capturedOptions.method, "POST");
  assert.equal(capturedOptions.credentials, "include");
  assert.equal(headers.has("X-CSRF-Token"), false);
  assert.equal(headers.has("X-User-ID"), false);
  assert.equal(headers.has("Authorization"), false);
  assert.equal(headers.has("X-Organization-ID"), false);
});


for (const resource of ["/email-intake-route", "/inbound-messages?limit=25", "/inbound-messages/synthetic-receipt",
  "/intake-workflow?limit=20&attention_only=true", "/intake-workflow/synthetic-receipt"]) {
  test(`intake receipt API remains bound to selected organization: ${resource}`, async () => {
    const context = deriveOrganizationContext({user_id:"synthetic-reader",display_name:null,memberships:[{membership_id:"synthetic-membership",organization_id:"organization-from-me",organization_name:"Synthetic",status:"ACTIVE",permissions:["document.read"],legal_entities:[]}]});
    const api = createOrganizationApi(context);const calls=mockFetch(jsonResponse({}));
    await api.fetch(resource,{cache:"no-store"});
    assert.equal(calls[0].url,"http://localhost:8000/api/v1/organizations/organization-from-me"+resource);
    assert.equal(new Headers(calls[0].options.headers).get("X-Organization-ID"),"organization-from-me");
  });
}
