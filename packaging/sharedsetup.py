"""Package Mining Fleet using the exact reviewed upstream SharedSetup release."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEGACY_PROFILE = ROOT / "packaging/mining-fleet.json"
V3_PROFILE = ROOT / "packaging/mining-fleet-v3.json"
PIN = json.loads((ROOT / "packaging/sharedsetup-pin.json").read_text(encoding="utf-8"))
PROFILE = V3_PROFILE if PIN["setupVersion"] == "v3" else LEGACY_PROFILE
BASELINE = ROOT / "packaging/mining-fleet-inventory.json"
ASSET = "SharedSetup-win-x64.zip"
PAYLOAD = ROOT / "dist/MiningFleet"
sys.path.insert(0, str(ROOT))

import matrix_updater as legacy  # noqa: E402
import suite_link  # noqa: E402


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_latest():
    url = f"https://api.github.com/repos/{PIN['repository']}/releases/latest"
    with urllib.request.urlopen(url, timeout=30) as response:
        release = json.load(response)
    assets = [item for item in release["assets"] if item["name"] == ASSET]
    require(
        len(assets) == 1 and not release["prerelease"] and not release["draft"],
        "Expected exactly one asset on the stable release",
    )
    latest = release["tag_name"]
    require(re.fullmatch(r"v[1-9][0-9]*", latest), "Unexpected stable tag")
    require(int(latest[1:]) >= int(PIN["setupVersion"][1:]), "Stable release regressed")
    require(
        re.fullmatch(r"sha256:[a-f0-9]{64}", assets[0]["digest"] or ""),
        "Invalid stable asset digest",
    )
    require(digest(BASELINE) == PIN["baselineDigest"], "Baseline SHA-256 mismatch")
    require(
        latest != PIN["setupVersion"]
        or assets[0]["digest"] == f"sha256:{PIN['releaseDigest']}",
        "Asset digest changed under the pinned tag",
    )
    print(
        json.dumps(
            {
                "pinned": PIN["setupVersion"],
                "latest": latest,
                "pinReviewAndRebuild": latest != PIN["setupVersion"],
                "latestAssetDigest": assets[0]["digest"],
            }
        )
    )


def engine_path(cache, archive):
    cache.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=cache) as scratch:
        scratch = Path(scratch)
        if archive is None:
            archive = cache / ASSET
            if not archive.exists():
                url = f"https://github.com/{PIN['repository']}/releases/download/{PIN['setupVersion']}/{ASSET}"
                download = scratch / ASSET
                with urllib.request.urlopen(url, timeout=60) as src, download.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
                require(digest(download) == PIN["releaseDigest"], "Release SHA-256 mismatch")
                os.replace(download, archive)
        require(digest(archive) == PIN["releaseDigest"], "Release SHA-256 mismatch")
        engine = scratch / "SharedSetup.exe"
        with zipfile.ZipFile(archive) as bundle:
            require(bundle.namelist().count(engine.name) == 1, "Ambiguous engine")
            with bundle.open(engine.name) as src, engine.open("xb") as dst:
                shutil.copyfileobj(src, dst)
        require(digest(engine) == PIN["setupDigest"], "Engine SHA-256 mismatch")
        result = cache / engine.name
        os.replace(engine, result)
        return result


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def validate_revision(app, prior=None, payload_digest=None):
    revision = app["BuildRevision"]
    require(type(revision) is int and revision > 0, "Invalid BuildRevision")
    if prior is None or prior["appVersion"] != app["Version"]:
        return
    require(prior["appId"] == app["Id"], "Previous lock belongs to another app")
    old = prior.get("buildRevision", 0)
    require(type(old) is int and old >= 0 and revision >= old, "BuildRevision regression")
    if payload_digest is not None and prior["payloadDigest"].lower() != payload_digest.lower():
        require(revision > old, "Increase BuildRevision for changed payload")


def verified_inputs():
    app = json.loads(PROFILE.read_text(encoding="utf-8"))
    require(
        app["Id"] == legacy.PRODUCT and app["Version"] == legacy.VERSION == suite_link.VERSION,
        "Profile and application version mismatch",
    )
    if PROFILE == V3_PROFILE:
        validate_revision(app)
        expected = json.loads(LEGACY_PROFILE.read_text(encoding="utf-8"))
        require(app == dict(expected, BuildRevision=app["BuildRevision"]), "v3 profile drift")
    files = legacy.inventory(PAYLOAD)
    require(not (PAYLOAD / legacy.MARK).exists(), "Legacy ownership marker in payload")
    legacy.check_layout(files)
    legacy.check_executable((PAYLOAD / app["Entry"]).read_bytes())
    require(all(path in files for path in app["Licenses"]), "Missing offline notice")
    require(
        not git("status", "--porcelain", "--untracked-files=all"),
        "Commit reviewed source before build",
    )
    return app, files


def pack(args):
    app, files = verified_inputs()
    require(digest(BASELINE) == PIN["baselineDigest"], "Baseline SHA-256 mismatch")
    destination = args.output or (
        ROOT / "dist" / suite_link.windows_release_name(app["Version"])
    )
    if destination.suffix.lower() != ".exe":
        destination = destination.with_suffix(".exe")
    destination = destination.resolve()
    require(not destination.is_relative_to(PAYLOAD), "Installer must be outside payload")
    destination.parent.mkdir(exist_ok=True, parents=True)
    lock = destination.with_suffix(".exe.lock.json")
    prior = None
    if lock.exists():
        prior = json.loads(lock.read_text(encoding="utf-8"))
        old_tag = prior["setupVersion"]
        require(
            old_tag.startswith("v") and int(old_tag[1:]) <= int(PIN["setupVersion"][1:]),
            "Setup version regression",
        )
        if old_tag == PIN["setupVersion"]:
            require(
                all(prior[key].lower() == PIN[key] for key in ("releaseDigest", "setupDigest")),
                "Digest drift under unchanged tag",
            )
    cache = ROOT / "build/sharedsetup" / PIN["releaseDigest"]
    engine = engine_path(cache, args.archive)
    revision = git("rev-parse", "HEAD").decode().strip()
    source_digest = hashlib.sha256(git("archive", "--format=zip", revision)).hexdigest()
    with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
        candidate = Path(folder) / destination.name
        if args.wine:
            command = [args.wine, str(engine), "--pack"]
            paths = [
                r"Z:" + str(p).replace("/", "\\")
                for p in (PROFILE, PAYLOAD, candidate, BASELINE)
            ]
        else:
            command = [str(engine), "--pack"]
            paths = [str(p) for p in (PROFILE, PAYLOAD, candidate, BASELINE)]
        subprocess.run(command + paths + [PIN["baselineDigest"]], check=True, timeout=120)
        generated = candidate.with_suffix(".exe.lock.json")
        info = json.loads(generated.read_text(encoding="utf-8"))
        require(
            info["setupVersion"] == PIN["setupVersion"]
            and info["setupDigest"].lower() == PIN["setupDigest"]
            and info["baselineDigest"].lower() == PIN["baselineDigest"]
            and info["profileDigest"].lower() == digest(PROFILE)
            and info["installerDigest"].lower() == digest(candidate),
            "SharedSetup build lock mismatch",
        )
        require(legacy.inventory(PAYLOAD) == files, "Payload changed during packaging")
        if PROFILE == V3_PROFILE:
            validate_revision(app, prior, info["payloadDigest"])
            require(
                info.get("buildRevision", app["BuildRevision"]) == app["BuildRevision"],
                "Engine BuildRevision mismatch",
            )
            info["buildRevision"] = app["BuildRevision"]
        info.update(
            repository=PIN["repository"],
            releaseDigest=PIN["releaseDigest"],
            appId=app["Id"],
            appVersion=app["Version"],
            appSourceDigest=source_digest,
            sourceRevision=revision,
        )
        generated.write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
        os.replace(candidate, destination)
        os.replace(generated, lock)
    print(
        json.dumps(
            {
                key: info[key]
                for key in (
                    "appId",
                    "appVersion",
                    "setupVersion",
                    "sourceRevision",
                    "installerDigest",
                )
            }
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--wine", help="Wine launcher for offline Cloud build")
    args = parser.parse_args()
    if args.check:
        check_latest()
    else:
        pack(args)


if __name__ == "__main__":
    main()
