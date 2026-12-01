"""Permissions for currently exposed organization endpoints."""

from enum import StrEnum

from packages.domain.identity import MembershipRole


class Permission(StrEnum):
    READ_ORGANIZATION = "read_organization"
    LIST_MEMBERS = "list_members"


ROLE_PERMISSIONS = {
    MembershipRole.OWNER: frozenset(
        {Permission.READ_ORGANIZATION, Permission.LIST_MEMBERS}
    ),
    MembershipRole.LEAD: frozenset({Permission.READ_ORGANIZATION}),
    MembershipRole.ANALYST: frozenset({Permission.READ_ORGANIZATION}),
    MembershipRole.REVIEWER: frozenset({Permission.READ_ORGANIZATION}),
    MembershipRole.CLIENT: frozenset(),
}


def permits(role: MembershipRole, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]
