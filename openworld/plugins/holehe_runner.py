"""JSON bridge executed only by Holehe's isolated virtual environment."""

from __future__ import annotations

import json
import re
import sys
from types import SimpleNamespace

import httpx
import trio


def valid_email(value: str) -> bool:
    if not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+", value):
        return False
    local, _ = value.rsplit("@", 1)
    return len(local) <= 64 and ".." not in value and not local.startswith(".") and not local.endswith(".")


async def collect(email: str) -> dict:
    # Use Holehe's Python API rather than its CLI. This intentionally bypasses
    # the CLI's automatic self-update routine and keeps updates under OpenWorld.
    from holehe import core

    modules = core.import_submodules("holehe.modules")
    options = SimpleNamespace(nopasswordrecovery=True)
    websites = core.get_functions(modules, options)
    output = []
    semaphore = trio.Semaphore(6)
    client = httpx.AsyncClient(timeout=httpx.Timeout(8.0), follow_redirects=True)

    async def run_one(module):
        async with semaphore:
            await core.launch_module(module, email, client, output)

    try:
        async with trio.open_nursery() as nursery:
            for module in websites:
                nursery.start_soon(run_one, module)
    finally:
        await client.aclose()

    rows = []
    for item in sorted(output, key=lambda entry: str(entry.get("name", ""))):
        rows.append({
            "name": str(item.get("name") or "unknown"),
            "domain": str(item.get("domain") or ""),
            "exists": item.get("exists") is True,
            "rate_limit": bool(item.get("rateLimit")),
            "error": bool(item.get("error")),
        })

    return {
        "tool": "Holehe",
        "version": core.__version__,
        "email": email,
        "checked": len(websites),
        "results": rows,
        "mode": "password-recovery modules excluded where supported by Holehe",
        "limitations": (
            "A positive result is only an account-presence signal, not proof of identity or ownership. "
            "A negative result does not prove that an account does not exist. Service behavior changes "
            "and rate limits can affect results."
        ),
    }


def main() -> int:
    if len(sys.argv) != 2 or not valid_email(sys.argv[1]):
        print("Expected exactly one valid email address.", file=sys.stderr)
        return 2
    try:
        result = trio.run(collect, sys.argv[1])
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        return 0
    except Exception as exc:
        print(f"Holehe adapter failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
