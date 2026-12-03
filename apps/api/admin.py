"""Operator provisioning: organizations, users and memberships (M7-04 rehearsal).

Sign-in never creates users: an operator registers each person's identity-provider
subject and grants a role first. This command does that from a JSON file and is
idempotent, so it can be re-run:

    {"organization": "Acme Assessments",
     "members": [{"issuer": "https://id.example/", "subject": "…",
                  "name": "Lena Lead", "role": "lead"}]}

It connects with DATABASE_URL_FILE, which must be the migration or owner login; the
runtime and auth logins cannot write these tables.
"""

import json
import sys
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.dialects.postgresql import insert

from packages.database.connection import database_url
from packages.database.models import Membership, Organization, User
from packages.domain.identity import MembershipRole


def provision(spec: dict[str, object]) -> dict[str, int]:
    name = str(spec["organization"]).strip()
    members = spec.get("members", [])
    if not name or not isinstance(members, list):
        raise ValueError("an organization name and a members list are required")
    engine = create_engine(database_url())
    added = {"organizations": 0, "users": 0, "memberships": 0}
    with engine.begin() as connection:
        org_id = connection.scalar(
            select(Organization.id).where(Organization.name == name)
        )
        if org_id is None:
            org_id = connection.scalar(
                insert(Organization).values(name=name).returning(Organization.id)
            )
            added["organizations"] += 1
        for member in members:
            role = MembershipRole(member["role"])
            identity = (str(member["issuer"]), str(member["subject"]))
            user_id = connection.scalar(
                select(User.id).where(
                    User.oidc_issuer == identity[0], User.oidc_subject == identity[1]
                )
            )
            if user_id is None:
                user_id = connection.scalar(
                    insert(User)
                    .values(
                        oidc_issuer=identity[0],
                        oidc_subject=identity[1],
                        display_name=str(member["name"]),
                    )
                    .returning(User.id)
                )
                added["users"] += 1
            made = connection.execute(
                insert(Membership)
                .values(org_id=org_id, user_id=user_id, role=role)
                .on_conflict_do_nothing()
                .returning(Membership.user_id)
            ).first()
            added["memberships"] += made is not None
    engine.dispose()
    return added


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] != "provision":
        print("usage: python -m apps.api.admin provision SPEC.json", file=sys.stderr)
        return 2
    result = provision(json.loads(Path(argv[1]).read_text("utf-8")))
    print(
        f"provisioned: {result['organizations']} organization(s), "
        f"{result['users']} user(s), {result['memberships']} membership(s)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
