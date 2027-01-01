"""Validate the selected build interpreter, never execute paths from an inventory."""

import json
import os
import re
import sys
from importlib import metadata
from pathlib import Path

from runtime314 import require_target


def packages():
    result = {}
    for dist in metadata.distributions():
        name = re.sub(r"[-_.]+", "-", dist.metadata["Name"]).lower()
        if name in result:
            raise ValueError("Duplicate package: " + name)
        result[name] = dist.version
    return result


def check(actual, expected, catalog, executable):
    if actual != expected:
        raise ValueError(
            "Package drift or missing build dependency. Use the verified app build environment."
        )
    if catalog is None:
        return "isolated"
    # This is a candidate record contract, not authorization to run arbitrary paths.
    records = catalog.get("environments") if isinstance(catalog, dict) else None
    if not isinstance(records, list):
        raise ValueError("Invalid shared catalog. Use the verified app build environment.")
    same = [
        r
        for r in records
        if isinstance(r, dict)
        and isinstance(r.get("executable"), str)
        and Path(r["executable"]) == executable
    ]
    if len(same) != 1 or same[0].get("packages") != actual:
        raise ValueError(
            "Missing, ambiguous or incompatible shared environment. Use the verified app build environment."
        )
    return "matched"


def main():
    actual = require_target()
    lock = Path(__file__).with_name("requirements-win314.lock")
    expected = dict(line.split()[0].split("==") for line in lock.read_text().splitlines())
    inventory = Path(os.environ["LOCALAPPDATA"]) / "App-Verbund/SharedSetup/inventory.json"
    shared = sys.argv[1:] == ["--shared"]
    catalog = None
    if shared:
        try:
            if inventory.stat().st_size > 8 * 1024 * 1024:
                raise ValueError("Catalog too large")
            catalog = json.loads(inventory.read_text(encoding="utf-8-sig"))
        except FileNotFoundError as exc:
            raise ValueError(
                "Shared inventory missing. Use the verified app build environment."
            ) from exc
        except (OSError, ValueError) as exc:
            raise ValueError(
                "Shared inventory unavailable or invalid. Use the verified app build environment."
            ) from exc
        if not isinstance(catalog, dict):
            raise ValueError(
                "Shared inventory missing. Use the verified app build environment."
            )
        if sys.prefix == sys.base_prefix or not sys.flags.no_user_site:
            raise ValueError("Expected an isolated build venv with the user site disabled.")
        prefix = Path(sys.prefix).resolve(strict=True)
        for dist in metadata.distributions():
            if not Path(str(dist.locate_file(""))).resolve(strict=True).is_relative_to(prefix):
                raise ValueError(
                    "Foreign package location. Use the verified app build environment."
                )
    current = packages()
    # A private, freshly created build venv can be used even if another consumer
    # is registered. Reuse must be requested explicitly and match the full set.
    match = check(current, expected, catalog if shared else None, Path(sys.executable))
    print(json.dumps(dict(runtime=actual, packages=current, inventory=match), sort_keys=True))


if __name__ == "__main__":
    main()
