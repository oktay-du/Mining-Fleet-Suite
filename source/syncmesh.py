"""Opt-in, authenticated etcd v3 configuration. No election by the client."""

import base64
import http.client
import ipaddress
import json
import re
import ssl
import time
import uuid
from pathlib import Path

# Hardware limits, logins, local paths, miner activation, and secrets stay local.
FIELDS = ("cpu_mode", "opca_address", "opca_pool", "cpu_pool", "algorithm", "gpu_pool")


class Unavailable(RuntimeError):
    pass


def b64(s):
    return base64.b64encode(s.encode()).decode()


class Group:
    def __init__(self, home, config):
        self.member = config["member"]
        if not re.fullmatch("[A-Za-z0-9_-]{1,48}", self.member):
            raise ValueError("Invalid member")
        self.key = b64("/mining-suite/" + config["group"] + "/profile")
        self.endpoints = [str(ipaddress.IPv4Address(ip)) for ip in config["endpoints"]]
        self.tls = ssl.create_default_context(cafile=str(Path(home) / "server-ca.pem"))
        self.tls.load_cert_chain(Path(home) / "control.pem", Path(home) / "control.key")

    def call(self, path, payload):
        deadline = time.monotonic() + 5
        for ip in self.endpoints:
            if time.monotonic() > deadline:
                break
            conn = http.client.HTTPSConnection(ip, 12379, context=self.tls, timeout=1.4)
            try:
                conn.request(
                    "POST",
                    "/v3/kv/" + path,
                    json.dumps(payload),
                    {"Content-Type": "application/json"},
                )
                response = conn.getresponse()
                if response.status == 200:
                    data = json.loads(response.read(64000))
                    if data.get("header") and not data.get("error"):
                        return data
            except (OSError, http.client.HTTPException, ValueError):
                pass
            finally:
                conn.close()
        raise Unavailable("No quorum or TLS connection failed. Refresh status.")

    def latest(self):
        rows = self.call("range", {"key": self.key, "serializable": False}).get("kvs", [])
        if not rows:
            return None
        value = json.loads(base64.b64decode(rows[0]["value"], validate=True))
        if set(value["settings"]) != set(FIELDS) or not re.fullmatch(
            "[A-Za-z0-9_-]{1,48}", value["master"]
        ):
            raise ValueError("Invalid group configuration")
        return {
            "master": value["master"],
            "settings": value["settings"],
            "revision": int(rows[0]["mod_revision"]),
        }

    def write(self, old, settings):
        new = {"master": self.member, "settings": settings}
        # A retry after a lost ACK can hit the already-committed revision.
        # Accept the retry only when it sees this exact transaction identifier.
        wire = b64(json.dumps(dict(new, write_id=uuid.uuid4().hex)))
        condition = (
            {"target": "MOD", "mod_revision": str(old["revision"])}
            if old
            else {"target": "VERSION", "version": "0"}
        )
        condition.update(key=self.key, result="EQUAL")
        result = self.call(
            "txn",
            {
                "compare": [condition],
                "failure": [{"request_range": {"key": self.key}}],
                "success": [{"request_put": {"key": self.key, "value": wire}}],
            },
        )
        if not result.get("succeeded"):
            for response in result.get("responses", []):
                for item in response.get("response_range", {}).get("kvs", []):
                    if item["value"] == wire:
                        return dict(new, revision=int(item["mod_revision"]))
            raise RuntimeError("State changed. Refresh and confirm again.")
        return dict(new, revision=int(result["header"]["revision"]))

    def change(self, cmd, cached, local):
        old = self.latest()
        if cmd == "sync":
            if old is None:
                raise RuntimeError("Group not initialized")
            return old
        if cmd == "initialize":
            if old or cached:
                raise RuntimeError("Group already configured")
            return self.write(None, {k: local[k] for k in FIELDS})
        if not old:
            raise RuntimeError("Group missing. No automatic controller switch.")
        if cmd == "takeover":
            # CAS the exact current value, never upload a stale local profile.
            if old["master"] == self.member:
                return old
            return self.write(old, old["settings"])
        if cmd != "publish" or old["master"] != self.member:
            raise RuntimeError("Only the controller can edit synchronized settings.")
        if not cached or old["revision"] != cached["revision"]:
            raise RuntimeError("Outdated configuration. Sync first.")
        fields = {k: local[k] for k in FIELDS}
        return old if fields == old["settings"] else self.write(old, fields)
