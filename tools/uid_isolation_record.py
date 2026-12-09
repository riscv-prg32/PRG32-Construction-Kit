#!/usr/bin/env python3
"""Record whether the kit's user id is its own on this server (SEC-01, docs/build_sandbox.md).

    docker compose exec kit python tools/uid_isolation_record.py --out /data/uid-isolation.json

Prints and writes what uid_isolation.measure() finds: the user id, how many processes the
kernel charges to it on the whole host, how many belong to the kit, how many do not, and the
verdict (own, shared, unknown). Keep the file with the server's own records: it is the
deployment's evidence that no other workload runs as the kit's user id. Run it again after any
change to the server (new containers, new services, a new image).

``--expect own`` (or ``shared``) makes it fail unless that is the verdict, so CI can prove the
check tells both cases apart.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from prg32_construction_kit import uid_isolation  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, help="also write the record here as JSON")
    parser.add_argument("--expect", choices=("own", "shared", "unknown"), help="fail unless this is the verdict")
    args = parser.parse_args()

    measurement = uid_isolation.measure()
    record = {
        "measured_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "kit_revision": os.environ.get("PRG32_KIT_REVISION", ""),
        "system": platform.system(), "release": platform.release(),
        "policy": os.environ.get("PRG32_BUILD_SHARED_UID", "") or "(default: refuse in production, warn elsewhere)",
        **measurement.as_dict(),
    }
    print(json.dumps(record, indent=2))
    if args.out:
        args.out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    if args.expect and measurement.verdict != args.expect:
        print(f"FAIL: the verdict is {measurement.verdict}, expected {args.expect}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
