#!/usr/bin/env python3
"""Mint a Bearer token for local testing against legal-ai-platform / retrieval-mcp /
document-mcp now that AUTH_REQUIRED=true everywhere.

These services trust any HS256 token signed with the shared JWT_SECRET (the same
secret Java and legal_ai_platform's own /auth/login use) — this script signs one
directly so e2e_harness scripts, dev_ui_server, or curl/Postman testing can attach
`Authorization: Bearer <token>` without going through the Java backend's login flow.

Usage:
    python infra/scripts/mint_dev_token.py --tenant-id demo-tenant --user-id dev-user
    # then: curl -H "Authorization: Bearer $(python infra/scripts/mint_dev_token.py ...)" ...

Reads JWT_SECRET from the environment (matches infra/.env / docker-compose.yml);
override with --secret only for one-off testing against a different value.
"""

from __future__ import annotations

import argparse
import os
import sys
import time

try:
    import jwt
except ImportError:
    print("Missing dependency: pip install pyjwt", file=sys.stderr)
    sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", default="dev-user", help="sub claim (default: dev-user)")
    parser.add_argument("--tenant-id", default="demo-tenant", help="tenant_id claim (default: demo-tenant)")
    parser.add_argument(
        "--role",
        default="tenant_user",
        choices=["tenant_user", "tenant_admin", "super_admin"],
        help="role claim (default: tenant_user)",
    )
    parser.add_argument("--minutes", type=int, default=60, help="token TTL in minutes (default: 60)")
    parser.add_argument(
        "--secret",
        default=os.environ.get("JWT_SECRET"),
        help="signing secret (default: $JWT_SECRET)",
    )
    args = parser.parse_args()

    if not args.secret:
        print(
            "No secret provided. Set JWT_SECRET in your shell (matching infra/.env) "
            "or pass --secret explicitly.",
            file=sys.stderr,
        )
        sys.exit(1)

    now = int(time.time())
    payload = {
        "sub": args.user_id,
        "email": f"{args.user_id}@dev",
        "role": args.role,
        "tenant_id": args.tenant_id,
        "iat": now,
        "exp": now + args.minutes * 60,
    }
    token = jwt.encode(payload, args.secret, algorithm="HS256")
    print(token)


if __name__ == "__main__":
    main()
