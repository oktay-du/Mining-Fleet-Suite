"""Local console for headless Linux clients. No network listener."""

import json
import subprocess

import fleet

COMMANDS = {
    "1": "sync",
    "2": "takeover",
    "3": "edit",
    "4": "node-status",
    "5": "node-install",
    "6": "node-start",
    "7": "node-stop",
    "8": "opca-pool",
    "9": "opca-solo",
    "s": "disable",
    "u": "update",
    "x": "normal",
}


def edit():
    state = fleet.synchronize()
    if state["role"] != "Master":
        raise ValueError("Changes require the current controller")
    c = fleet.config()
    for field in fleet.syncmesh.FIELDS:
        c[field] = input(f"{field} [{c[field]}] > ").strip() or c[field]
    fleet.validate(c)
    if input("Send to all clients? YES > ") == "YES":
        if state != fleet.group_status():
            raise RuntimeError("State changed. Reload.")
        return fleet.synchronize("publish", c)


def execute(cmd):
    if cmd == "edit":
        return edit()
    if cmd in ("opca-solo", "opca-pool"):
        fleet.synchronize()
        print(fleet.cpu_target(fleet.selected(fleet.config(), cmd)))
        print("Switching pauses current CPU mining.")
    if cmd not in ("sync", "node-status") and input(f"Type YES to confirm {cmd} > ") != "YES":
        return
    if cmd == "normal":
        if not fleet.read("legacy.json", {}).get("managed"):
            return fleet.action("start")
        helper = fleet.Path("/usr/local/sbin/mining-profile")
        fleet.releases.reject_links(helper)
        fleet.releases.trusted_root(helper)
        sudo = fleet.releases.system_tool("sudo")
        fleet.action("disable")
        subprocess.run(
            [
                sudo,
                "-n",
                "/usr/local/sbin/mining-profile",
                "start",
                "normal",
            ],
            check=True,
            timeout=60,
            env=fleet.releases.clean_environment(),
            stdin=subprocess.DEVNULL,
        )
        return "Normal profile requested"
    return fleet.action(cmd)


def main():
    while True:
        g = fleet.group_status()
        print(
            "\nMining Fleet ·",
            g.get("member"),
            "·",
            g.get("role"),
            "· Master",
            g.get("master"),
            "· last known state",
            g.get("revision"),
        )
        print("1 Sync   2 Take control   3 Edit profile")
        print("4 Node status  5 Install node   6 Start node   7 Stop node")
        print("8 OPCA pool    9 OPCA solo   s Stop suite   x Normal profile")
        print("u Update miners   q Close menu")
        choice = input("> ").strip().lower()
        if choice == "q":
            break
        if choice not in COMMANDS:
            continue
        try:
            result = execute(COMMANDS[choice])
            if result is not None:
                print(json.dumps(result, ensure_ascii=False, indent=2))
        except (
            ValueError,
            OSError,
            KeyError,
            RuntimeError,
            subprocess.SubprocessError,
        ) as error:
            print("Error", error)


if __name__ == "__main__":
    main()
