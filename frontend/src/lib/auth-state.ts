import type {
  SelfContext,
  SelfLegalEntity,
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

export type LegalEntityContext =
  | {
      kind: "selected";
      legalEntity: SelfLegalEntity;
    }
  | { kind: "none" }
  | {
      kind: "selection_required";
      legalEntities: SelfLegalEntity[];
    };

export function deriveLegalEntityContext(
  membership: SelfOrganizationMembership,
): LegalEntityContext {
  const activeLegalEntities = membership.legal_entities.filter(
    (legalEntity) => legalEntity.status === "ACTIVE",
  );

  if (activeLegalEntities.length === 1) {
    return {
      kind: "selected",
      legalEntity: activeLegalEntities[0],
    };
  }

  if (activeLegalEntities.length === 0) {
    return { kind: "none" };
  }

  return {
    kind: "selection_required",
    legalEntities: activeLegalEntities,
  };
}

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
