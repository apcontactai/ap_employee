import type {
  SelfContext,
  SelfOrganizationMembership,
} from "./api";

export type OrganizationContext =
  | {
      kind: "selected";
      membership: SelfOrganizationMembership;
    }
  | { kind: "none" }
  | {
      kind: "selection_required";
      memberships: SelfOrganizationMembership[];
    };

export function deriveOrganizationContext(
  self: SelfContext,
): OrganizationContext {
  const activeMemberships = self.memberships.filter(
    (membership) => membership.status === "ACTIVE",
  );

  if (activeMemberships.length === 1) {
    return { kind: "selected", membership: activeMemberships[0] };
  }

  if (activeMemberships.length === 0) {
    return { kind: "none" };
  }

  return { kind: "selection_required", memberships: activeMemberships };
}

export function userInitials(displayName: string | null): string {
  const parts = (displayName ?? "")
    .trim()
    .split(/\s+/)
    .filter(Boolean);

  if (parts.length === 0) {
    return "U";
  }

  return parts
    .slice(0, 2)
    .map((part) => part[0])
    .join("")
    .toUpperCase();
}
