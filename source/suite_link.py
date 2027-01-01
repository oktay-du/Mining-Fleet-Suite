"""Mining Fleet public, read-only suite integration adapter. No miner control via MCP."""

import hashlib
import http.client
import json
import re
import sys
import urllib.error
from io import TextIOWrapper
from typing import Literal, overload

import fleet
import releases
from i18n import tr

VERSION = "0.1.5"
PREFS = "desktop-ui.json"
REPO = "oktay-du/Mining-Fleet-Suite"
COMMON_SETTINGS = dict(
    general=tr("General"),
    presentation=tr("Appearance"),
    accessibility=tr("Accessibility"),
    ai=tr("AI & models"),
    interfaces=tr("Interfaces"),
    privacy=tr("Privacy"),
    update=tr("Update"),
    about=tr("About"),
)
APP_SETTINGS = dict(
    mining=tr("Mining profiles"),
    devices=tr("Devices & startup"),
    ssh=tr("Register PC"),
)
SETTINGS = {**COMMON_SETTINGS, **APP_SETTINGS}
ROUTES = {
    "overview": tr("Overview"),
    "jobs": tr("Tasks"),
    "history": tr("History"),
    "diagnostics": tr("Diagnostics"),
    "help": tr("Help"),
    **{"settings." + k: v for k, v in SETTINGS.items()},
}
COMMANDS = {
    "capabilities": tr("Capabilities"),
    "ui-routes": tr("Destinations"),
    "ui-current": tr("Current view"),
    "ui-navigate": tr("Open"),
    "ui-back": tr("Back"),
    "fleet-status": tr("Local miner status"),
    "suite-status": tr("Check AI Suite"),
    "model-list": tr("Models"),
    "model-answer": tr("Answer"),
    "model-summary": tr("Summarize"),
    "app.update.status": tr("Installed version"),
    "app.update.check": tr("Check for updates"),
}


def prefs():
    saved = fleet.read(PREFS, {})
    values = {
        "start_view": "overview",
        "language": "en",
        "matrix": True,
        "reduce": False,
        "high": False,
        "large": False,
        "ai": False,
        "mcp_ai": False,
        "release": False,
        **(saved if isinstance(saved, dict) else {}),
    }
    for k in ("ai", "mcp_ai", "release"):
        values[k] = values.get(k) is True
    return values


def save_pref(key, value):
    if key == "language":
        if value not in ("en", "de", "tr", "ar"):
            raise ValueError("Unknown language.")
    elif key == "start_view":
        if value not in ROUTES:
            raise ValueError("Unknown view.")
    elif (
        key not in {"matrix", "reduce", "high", "large", "ai", "mcp_ai", "release"}
        or type(value) is not bool
    ):
        raise ValueError("Unknown interface setting.")
    # Preserve existing and future extension keys. Never write a miner profile here.
    with fleet.lock("desktop-ui"):
        saved = {**fleet.read(PREFS, {}), key: value}
        fleet.save(PREFS, saved)
    return prefs()


def local(port, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=90 if body else 3)
    try:
        c.request(
            "POST" if body else "GET",
            path,
            body=json.dumps(body).encode() if body else None,
            headers={"Content-Type": "application/json"},
        )
        r = c.getresponse()
        if r.status != 200:
            raise ValueError("Local service returned HTTP " + str(r.status))
        raw = r.read(1048577)
        if len(raw) > 1048576:
            raise ValueError("Response too long.")
        return json.loads(raw)
    except (
        OSError,
        http.client.HTTPException,
        UnicodeError,
        json.JSONDecodeError,
    ) as exc:
        raise ValueError(
            f"Local service on port {port} unreachable or invalid response."
        ) from exc
    finally:
        c.close()


def health():
    r = local(7861, "/health")
    if (
        not isinstance(r, dict)
        or r.get("ok") is not True
        or not isinstance(r.get("data"), dict)
    ):
        raise ValueError("Could not verify AI Suite.")
    lock = r["data"].get("gpu_lock")
    if not isinstance(lock, dict) or type(lock.get("active")) is not bool:
        raise ValueError("Unknown GPU status.")
    return {"online": True, "gpu_lock": lock["active"]}


def model(command, text=None):
    if not prefs()["ai"]:
        raise ValueError("Local AI is disabled.")
    if command == "model-list":
        r = local(18092, "/v1/models")
        if not isinstance(r, dict) or not isinstance(r.get("data"), list):
            raise ValueError("No model list available.")
        return [
            i["id"] for i in r["data"] if isinstance(i, dict) and isinstance(i.get("id"), str)
        ]
    if not isinstance(text, str) or not text.strip() or len(text) > 32000:
        raise ValueError("Enter between 1 and 32,000 characters.")
    with fleet.lock("runner"):
        return _answer(command, text)


def _answer(command, text):
    if health()["gpu_lock"]:
        raise ValueError("GPU reserved. Request not sent.")
    if command == "model-summary":
        text = "Summarize briefly.\n" + text
    r = local(
        18092,
        "/v1/chat/completions",
        {"model": "auto", "messages": [{"role": "user", "content": text}]},
    )
    try:
        result = r["choices"][0]["message"]["content"]
        if isinstance(result, str):
            return result
    except (KeyError, IndexError, TypeError):
        pass
    raise ValueError("No text response received.")


def update_info():
    return {
        "app": "mining-fleet",
        "version": VERSION,
        "source": REPO,
        "install": False,
        "reason": "No approved publisher key for online installation.",
    }


def windows_release_name(version):
    """One installer for each application version, independent of the updater version."""
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Invalid application version.")
    return f"MiningFleet-{version}-x64"


def offer(data):
    tag = data.get("tag_name", "")
    if (
        not isinstance(tag, str)
        or not re.fullmatch(r"v\d+\.\d+\.\d+", tag)
        or data.get("draft")
        or data.get("prerelease")
    ):
        raise ValueError("Invalid stable version.")

    def ver(s):
        return tuple(map(int, s.split(".")))

    if ver(tag[1:]) <= ver(VERSION):
        return {"status": "Up to date or newer locally", "target": tag}
    expected = windows_release_name(tag[1:]) + ".exe"
    files = [
        a
        for a in data.get("assets", [])
        if a.get("name") == expected
        or re.fullmatch(
            r"mining-fleet-"
            + re.escape(tag[1:])
            + r"-Matrix-Updater-\d+\.\d+\.\d+-win-x64\.exe",
            a.get("name", ""),
        )
    ]
    if len(files) != 1:
        return {"status": "No unique Windows x64 package", "target": tag}
    f = files[0]
    if (
        not re.fullmatch("sha256:[a-f0-9]{64}", str(f.get("digest")))
        or type(f.get("size")) is not int
        or f["size"] <= 0
    ):
        raise ValueError("Missing package size or SHA-256.")
    return {
        "status": "Newer version · installation blocked",
        "target": tag,
        "bytes": f["size"],
        "digest": f["digest"],
    }


def check_release():
    url = "https://api.github.com/repos/" + REPO + "/releases/latest"
    try:
        with releases.fetch(url, timeout=10) as r:
            if r.url != url:
                raise ValueError("Release source redirected.")
            data = json.loads(r.read(2097152))
            return offer(data)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {"status": "No public release or repository yet."}
        raise ValueError("GitHub returned HTTP " + str(e.code)) from e
    except (OSError, AttributeError, TypeError, json.JSONDecodeError) as e:
        raise ValueError("Release source unreachable or invalid.") from e


def schema(name):
    if name not in COMMANDS:
        raise ValueError("Unknown command.")
    fields = {}
    if name == "ui-navigate":
        fields["route"] = {"type": "string", "enum": list(ROUTES)}
    if name in ("model-answer", "model-summary"):
        fields["text"] = {"type": "string", "minLength": 1, "maxLength": 32000}
    return {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }


def tool(k):
    return k.replace(".", "__").replace("-", "_")


class Session:
    def __init__(self):
        self.stack = ["overview"]
        self.actions = {}

    @overload
    def run(
        self,
        k: Literal["capabilities", "fleet-status", "ui-current", "ui-back", "ui-navigate"],
        a: dict,
        via_mcp: bool = False,
    ) -> dict[str, object]: ...
    @overload
    def run(self, k: str, a: dict, via_mcp: bool = False) -> dict | str | list: ...
    def run(self, k, a, via_mcp=False):
        if not isinstance(a, dict) or set(a) != set(schema(k)["required"]):
            raise ValueError("Parameters do not match the schema.")
        if k == "capabilities":
            import runtime314

            runtime = runtime314.state()
            settings = prefs()
            return {
                "app": "mining-fleet",
                "scope": "session",
                "version": VERSION,
                "commands": list(COMMANDS),
                "writes": False,
                "shared_gpu_reservation": False,
                "ai": settings["ai"],
                "sharedSetupV3": runtime314.shared_setup(),
                "systemCapabilities": {
                    "schemaVersion": 1,
                    "scope": "current-process",
                    "python": {
                        key: runtime[key]
                        for key in (
                            "version",
                            "implementation",
                            "bits",
                            "gil",
                            "jitAvailable",
                            "jitEnabled",
                        )
                    },
                    "status": {"asyncPolling": True, "readOnlyCommand": "fleet-status"},
                    "localAI": {
                        "enabledByPreference": settings["ai"],
                        "mcpModelAllowed": settings["ai"] and settings["mcp_ai"],
                        "availability": "not-probed",
                    },
                    "onlineUpdateViaMcpAllowed": settings["release"],
                    "optional": dict.fromkeys(
                        (
                            "cuda",
                            "torch",
                            "torchvision",
                            "torchaudio",
                            "triton",
                            "unsloth",
                            "unslothZoo",
                            "miners",
                        ),
                        "not-probed",
                    ),
                },
            }
        if k == "ui-routes":
            return ROUTES
        if k.startswith("ui-"):
            if k == "ui-navigate":
                if a["route"] not in ROUTES:
                    raise ValueError("Unknown view.")
                self.stack.append(a["route"])
            if k == "ui-back" and len(self.stack) > 1:
                self.stack.pop()
            return {"route": self.stack[-1], "scope": "session"}
        if k == "app.update.status":
            return update_info()
        if k == "app.update.check":
            if via_mcp and not prefs()["release"]:
                raise ValueError("Online checks via MCP are disabled.")
            return check_release()
        if k == "fleet-status":
            live = fleet.read("live.json", {})
            state = fleet.read("control.json", {})
            fresh = fleet.is_fresh(state, live)
            return {
                "fresh": fresh,
                "processes": len(live.get("active", [])) if fresh else None,
            }
        if via_mcp:
            allowed = prefs()
            if not (allowed["ai"] and allowed["mcp_ai"]):
                raise ValueError("AI access via MCP is disabled.")
        if k == "suite-status":
            return health()
        return model(k, a.get("text"))

    def rpc(self, x):
        if (
            not isinstance(x, dict)
            or x.get("jsonrpc") != "2.0"
            or not isinstance(x.get("method"), str)
        ):
            return {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "Invalid Request"},
            }
        if "id" not in x:
            return None
        r = {"jsonrpc": "2.0", "id": x["id"]}
        method = x["method"]
        p = x.get("params", {})
        if not isinstance(p, dict):
            return dict(r, error={"code": -32602, "message": "Invalid params"})
        if method == "initialize":
            result = {
                "protocolVersion": "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "mining-fleet", "version": VERSION},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {
                "tools": [
                    {"name": tool(k), "description": v, "inputSchema": schema(k)}
                    for k, v in COMMANDS.items()
                ]
            }
        elif method == "tools/call":
            try:
                key = next(k for k in COMMANDS if tool(k) == p.get("name"))
                rid = x["id"]
                signature = None
                # Never retry a side effect in the same session, even after a timeout.
                if key in (
                    "ui-navigate",
                    "ui-back",
                    "model-answer",
                    "model-summary",
                    "app.update.check",
                ):
                    if type(rid) not in (str, int) or len(str(rid)) > 160:
                        raise ValueError("Invalid request identifier.")
                    signature = hashlib.sha256(json.dumps(p, sort_keys=True).encode()).digest()
                    previous = self.actions.get(rid)
                    if previous is not None:
                        if previous[0] != signature or previous[1] is None:
                            raise ValueError("Request identifier already used.")
                        return dict(r, result=previous[1])
                    if len(self.actions) >= 4096:
                        raise ValueError("Open a new session.")
                    self.actions[rid] = (signature, None)
                value = self.run(key, p.get("arguments", {}), True)
                result = {
                    "content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}]
                }
                if signature is not None and key in ("ui-navigate", "ui-back"):
                    self.actions[rid] = (signature, result)
            except (ValueError, KeyError, TypeError, OSError, StopIteration, RuntimeError) as e:
                result = {
                    "isError": True,
                    "content": [
                        {"type": "text", "text": fleet.diagnostic(e) or "Unknown tool"}
                    ],
                }
        else:
            return dict(r, error={"code": -32601, "message": "Method not found"})
        return dict(r, result=result)


def main(argv):
    s = Session()
    for f in (sys.stdin, sys.stdout):
        if isinstance(f, TextIOWrapper):
            f.reconfigure(encoding="utf-8")
    if argv == ["mcp"]:
        limit = 1024 * 1024
        while line := sys.stdin.readline(limit + 1):
            try:
                if len(line) > limit:
                    while line and not line.endswith("\n"):
                        line = sys.stdin.readline(limit + 1)
                    raise ValueError("Request too large")
                r = s.rpc(json.loads(line))
            except (ValueError, RecursionError):
                r = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": "Parse error"},
                }
            if r is not None:
                print(json.dumps(r, ensure_ascii=False), flush=True)
        return
    try:
        if argv == ["commands"]:
            v = COMMANDS
        elif len(argv) == 2 and argv[0] == "schema":
            v = schema(argv[1])
        elif len(argv) in (2, 3) and argv[0] == "call":
            v = s.run(argv[1], json.loads(argv[2]) if len(argv) > 2 else {})
        elif len(argv) == 2 and argv[0] == "ui-navigate":
            v = s.run(argv[0], {"route": argv[1]})
        elif len(argv) == 2 and argv[0] in ("model-answer", "model-summary") and argv[1] == "-":
            v = s.run(argv[0], {"text": sys.stdin.read(32001)})
        elif len(argv) == 1:
            v = s.run(argv[0], {})
        else:
            raise ValueError("Use commands to list available commands.")
        print(json.dumps({"ok": True, "data": v}, ensure_ascii=False))
    except (ValueError, OSError, TypeError, KeyError, RuntimeError) as e:
        print(json.dumps({"ok": False, "error": fleet.diagnostic(e)}))
        raise SystemExit(2) from e
