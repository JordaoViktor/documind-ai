#!/usr/bin/env python3
"""Generate local .env from .env.example and `supabase status -o env` (CI/local helper)."""

import os
import subprocess
import sys
from pathlib import Path


def main() -> None:
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".env")
    template = Path(".env.example")
    out = subprocess.check_output(["supabase", "status", "-o", "env"], text=True)
    vals: dict[str, str] = {}
    for line in out.splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        vals[key.strip()] = value
    api = vals.get("API_URL", "http://127.0.0.1:54321")
    anon = vals.get("ANON_KEY", "")
    db = vals.get("DB_URL", "")
    redis_port = os.environ.get("REDIS_PORT", "6379")
    redis_url = os.environ.get("REDIS_URL", f"redis://127.0.0.1:{redis_port}/0")
    local = {
        "SUPABASE_URL": api,
        "SUPABASE_PUBLISHABLE_KEY": anon,
        "SUPABASE_SERVICE_ROLE_KEY": vals.get("SERVICE_ROLE_KEY", ""),
        "SUPABASE_JWT_ISSUER": api + "/auth/v1",
        "SUPABASE_JWKS_URL": api + "/auth/v1/.well-known/jwks.json",
        "SUPABASE_JWT_SECRET": vals.get("JWT_SECRET", ""),
        "WORKER_DATABASE_URL": db,
        "DISPATCHER_DATABASE_URL": db,
        "REDIS_URL": redis_url,
        "REDIS_PORT": redis_port,
        "NEXT_PUBLIC_SUPABASE_URL": api,
        "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY": anon,
        "NEXT_PUBLIC_API_URL": "http://127.0.0.1:8000",
    }
    lines: list[str] = []
    seen: set[str] = set()
    for line in template.read_text().splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key = line.split("=", 1)[0].strip()
            if key in local:
                lines.append(f"{key}={local[key]}")
                seen.add(key)
                continue
        lines.append(line)
    for key, value in local.items():
        if key not in seen:
            lines.append(f"{key}={value}")
    output.write_text("\n".join(lines) + "\n")
    print(f"wrote {output}")


if __name__ == "__main__":
    main()
