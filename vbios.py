"""Local VBIOS identification. No network access, no flash operations."""

import hashlib
import re
import struct
from pathlib import Path
from typing import TypedDict
from urllib.parse import urlencode

MS = "https://minerstat.com/"
TPU = "https://www.techpowerup.com/vgabios/"
TOOLS = {
    "Mining calculator": MS + "mining-calculator",
    "ROI calculator": MS + "mining-roi-calculator",
    "Convert hashrate": MS + "hashrate-converter",
    "Check pool": MS + "pool-status-checker",
    "DAG size": MS + "dag-size-calculator",
    "Minerstat BIOS": MS + "bios",
}
# Exact board references, never recommendations for flashing.
BOARDS = {
    "1002:67df:1462:341b": (
        "MSI RX 570 8 GB",
        "113-MSITV341MH.5W2",
        "MT51J256M32HFB",
        "Minerstat · Micron",
        MS + "bios/msi-rx-570-8gb",
    ),
    "1002:6fdf:1002:0b31": (
        "RX 580 2048SP 8 GB",
        "015.050.002.001.000000",
        "H5GC8H24MJR",
        "MODBIOS · Hynix, unverified",
        "https://modbios.io/v2/vgabios/ati-rx-580-8192-1737787570",
    ),
    "10de:1b06:1043:85e4": (
        "ASUS GTX 1080 Ti",
        "86.02.39.00.23",
        "",
        "MODBIOS · unverified",
        "https://modbios.io/v2/vgabios/asus-gtx-1080-ti-11264-1737789342",
    ),
}
# Public reference hashes, not a flash allowlist.
ZOTAC_1438 = {
    "ad6e5a6d7208d7539244993fa042bc6c03c2a2d504bb24d45a981160263b514c": (
        "AMP! Edition",
        "86.06.45.00.3C",
        "0610",
    ),
    "c349ce144643af3aa3e867fd5bc42c35d79bcc5cc5811e345477562ea0a7ab7b": (
        "Mini",
        "86.06.45.00.C3",
        "0607",
    ),
    "f3effa542ae32720a7e9a57a36e47aab00c16dc478267513c07ee1250f08cd8c": (
        "AMP! Edition",
        "86.06.45.00.3C",
        "0660",
    ),
    "1fcd2143f95e71279cdfbee6788014a11a1ea22abd2eb0f37bc7e8614bd5a6d3": (
        "Mini",
        "86.06.39.00.1C",
        "0908",
    ),
    "9aac7164425c9ddb3a8a7000cfba0a9cd4baaf87ddfd82640370957666bba78e": (
        "AMP! Edition",
        "86.06.27.00.88",
        "0888",
    ),
    "6f555bcf4005697c83013227c66863fe1ff8c11bb7110693ce7c1ffaf029e6b0": (
        "Mini",
        "86.06.0E.00.CD",
        "0907",
    ),
    "92b6adb925c5b5dcc7bfcd563a1c63dbcb29de4e50e2c753be90755be1c27fc9": (
        "Mini",
        "86.06.0E.00.0E",
        "1017",
    ),
    "b5abb0a901b8cbbbe7edfba98ae82bdca9d420339b703dc7f29ca1fd6464b037": (
        "AMP! Edition",
        "86.06.0E.00.20",
        "0984",
    ),
}
MODELS = {
    "1c03": "GTX 1060 6 GB",
    "2182": "GTX 1660 Ti",
    "1b06": "GTX 1080 Ti",
    "6fdf": "RX 580 2048SP",
}


def identity(card):
    return ":".join(card.get(k, "") for k in ("vendor", "code", "sub")).lower()


class RomInfo(TypedDict):
    boards: list[str]
    size: int
    sha256: str
    ids: list[str]
    sub: str
    labels: list[str]
    memory: list[str]


def inspect_rom(path) -> RomInfo:
    with Path(path).open("rb") as f:
        data = f.read(4194305)
    if len(data) > 4194304 or len(data) < 512 or not data.startswith((b"NVGI", b"\x55\xaa")):
        raise ValueError("Unknown ROM format or size outside 512 B to 4 MiB.")
    ids = set()
    for found in re.finditer(b"PCIR", data):
        pos = found.start()
        if pos + 24 > len(data):
            continue
        v, d = struct.unpack_from("<HH", data, pos + 4)
        if v in (0x1002, 0x10DE):
            ids.add(f"{v:04x}:{d:04x}")
    if not ids:
        raise ValueError("No supported PCI ID found.")
    # Limit subsystem hints to observed NVIDIA IFR and Polaris ATOM v1.1 layouts.
    sub = ""
    atom = int.from_bytes(data[72:74], "little")
    off = None
    if data.startswith(b"NVGI") and ids <= {"10de:2182", "10de:1b06", "10de:1c03"}:
        off = 12
    elif (
        ids <= {"1002:67df", "1002:6fdf"}
        and atom + 36 <= len(data)
        and data[atom + 2 : atom + 8] == b"\x01\x01ATOM"
    ):
        off = atom + 24
    if off is not None:
        a, b = struct.unpack_from("<HH", data, off)
        sub = f"{a:04x}:{b:04x}"
    labels = sorted(
        {
            s.decode()
            for s in re.findall(
                rb"113-[A-Z0-9.]{5,26}|113V[0-9A-Z-]{4,20}|[0-9A-F]{2}(?:\.[0-9A-F]{2}){4}|\d{3}\.\d{3}\.\d{3}\.\d{3}\.\d{6}",
                data,
            )
        }
    )
    chips = sorted(
        {c.decode() for c in re.findall(rb"(?:MT51|K4G|H5G|EDW)[A-Z0-9-]{5,20}", data)}
    )
    return RomInfo(
        boards=sorted({b.decode() for b in re.findall(rb"PG\d{3} SKU \d{1,5}\b", data)}),
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        ids=sorted(ids),
        sub=sub,
        labels=labels,
        memory=chips,
    )


def compare(card, rom):
    target = identity(card)
    if rom["ids"] != [target[:9]]:
        return "Mismatched or ambiguous PCI ID."
    if card.get("sub") and rom.get("sub") and card["sub"].lower() != rom["sub"]:
        return "Wrong board. File subsystem ID differs."
    if target == "10de:1c03:19da:1438":
        if not rom.get("sub") or rom.get("boards") != ["PG410 SKU 30"]:
            return "ZOTAC · Subsystem or PG410 SKU 30 unconfirmed."
        match = ZOTAC_1438.get(rom.get("sha256"))
        if match:
            return f"SHA-256 matches ZOTAC {match[0]} {match[1]} (catalog …{match[2]}). Flash compatibility unverified."
        if "86.06.0E.00.0E" not in rom["labels"]:
            return "Different version for PG410 SKU 30. Memory, revision and compatibility unverified."
        return "ZOTAC · PG410 SKU 30 and reference version detected. This does not prove backup completeness."
    if (
        card.get("vbios")
        and card["vbios"] not in ("N/A", "xxx-xxx-xxx")
        and card["vbios"] not in rom["labels"]
    ):
        return "Installed BIOS ID missing from this file."
    ref = BOARDS.get(target)
    if ref:
        if ref[1] not in rom["labels"]:
            return "Reference version missing."
        if ref[2] and ref[2] not in rom["memory"]:
            return "Reference memory chip missing."
        if not rom.get("sub"):
            return "Unknown file subsystem ID. Board unconfirmed."
        return "IDs match the reference. Board and signature unverified."
    return "PCI ID matches. No verified comparison for this board."


def links(c):
    items = {}
    variant = identity(c)
    ref = BOARDS.get(variant)
    if ref:
        items[ref[3]] = ref[4]
    if variant == "10de:1c03:19da:1438":
        for family, version, number in ZOTAC_1438.values():
            if family == "Mini":
                items["Mini · " + version[6:]] = (
                    "https://modbios.io/v2/vgabios/zotac-gtx-1060-6144-173777" + number
                )
    name = MODELS.get(c["code"])
    if ref and c["code"] == "67df":
        name = "RX 570"
    if name and not c.get("mobile"):
        items["TechPowerUp · Model"] = (
            TPU
            + "?"
            + urlencode(
                {
                    "architecture": "NVIDIA" if c["vendor"] == "10de" else "AMD",
                    "model": name,
                }
            )
        )
    else:
        items["TechPowerUp · Catalog"] = TPU
    if c["vendor"] == "1002" and c["code"] in ("67df", "6fdf"):
        items["SRBPolaris · Project"] = "https://github.com/srbpolarisbios/SRBPolaris"
    if c["vendor"] == "10de" and c["code"] == "2182":
        items["Vix · Documentation"] = "https://github.com/Panchovix/nvidia-vbios-vix-editor"
    return items
