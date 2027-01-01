import os
"""Desktop interface for the exact same actions as the CLI."""

import json
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk
from typing import Literal

import devices
import fleet
import status_board as board
from i18n import tr

BG, PANEL, TEXT, MUTED, ACCENT = "#070e0c", "#091310", "#f0f5fc", "#b0c9c0", "#69e6c5"
LOCAL = tr("This PC")


def summary(info):
    if info.get("error") and not info.get("host"):
        return ("—", tr("Check SSH or setup"), "—", "—", "—", "—")
    stats = info.get("stats", {})

    def rate(key):
        data = stats.get(key, {})
        v = data.get("hs")
        if v is None or fleet.time.time() - data.get("measured", 0) > 90:
            return "—"
        return f"{v / 1e6:.2f} MH/s" if v >= 1e6 else f"{v:,.0f} H/s"

    active = info.get("active", [])
    label = (
        " + ".join(
            {
                "mining-gpu": "GPU",
                "mining-gpu-tu116": "GPU2",
                "xmrig": "XMR",
                "opca": "OPCA Solo" if info.get("cpu_mode") == "opca-solo" else "OPCA Pool",
            }.get(n, str(n))
            for n in active
        )
        or {"manual": tr("Stopped · manual"), "boot": tr("Paused"), "off": tr("Inactive")}[
            info["pause"]
        ]
    )
    if info.get("error"):
        label += " !"
    shares = " / ".join(
        str(sum(stats[n].get(k, 0) for n in active if n in stats))
        for k in ("accepted", "rejected")
    )
    gpu = [k for k in active if k not in ("xmrig", "opca")]
    gpu_rate = "—"
    if gpu and all(rate(k) != "—" for k in gpu):
        gpu_rate = f"{sum(stats[k]['hs'] for k in gpu) / 1e6:.2f} MH/s"
    return (
        info.get("worker") or tr("Setup required"),
        label,
        rate("opca" if "opca" in active else "xmrig"),
        gpu_rate,
        shares if any("accepted" in s for s in stats.values()) else "—",
        tr("On") if info["autostart"] else tr("Off"),
    )


class App:
    def __init__(self, root):
        from suite_ui import InlineDialog

        self.dialog = InlineDialog(root)
        self.root, self.q = root, queue.Queue(64)
        self.admission = threading.BoundedSemaphore(64)
        self.polls = board.Poller(LOCAL)
        self.journal = board.History()
        self.closed = False
        self.stamp = None
        self.page = 0
        self.hosts = [LOCAL]
        self.rendered = {}
        self.received = {}
        self.next_age = 0
        self.status_jobs = None
        self.next_tick = None
        self.busy, self.info = set(), {LOCAL: {}}
        root.title(tr("Mining Fleet Suite    /    Overview"))
        root.geometry("1310x800")
        root.minsize(920, 600)
        root.configure(bg=BG)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", background=BG, foreground=TEXT, font=("Segoe UI", 10))
        style.configure(
            "Treeview",
            background=PANEL,
            fieldbackground=PANEL,
            rowheight=34,
            borderwidth=0,
            foreground=TEXT,
        )
        style.configure(
            "Treeview.Heading",
            background=BG,
            foreground=MUTED,
            padding=7,
            borderwidth=0,
        )
        style.map(
            "Treeview",
            background=[("selected", "#163b3c")],
            foreground=[("selected", "white")],
        )
        style.configure("TButton", padding=(10, 8), background=PANEL, borderwidth=0)
        style.map("TButton", background=[("active", "#183b2a")])
        style.configure("Go.TButton", background=ACCENT, foreground=BG)
        style.map("Go.TButton", background=[("active", "#a8f7df")])
        style.configure("TEntry", fieldbackground=PANEL, foreground=TEXT, insertcolor=TEXT)
        style.configure("TCombobox", fieldbackground=PANEL, foreground=TEXT, arrowcolor=ACCENT)
        style.configure("TSpinbox", fieldbackground=PANEL, foreground=TEXT, arrowcolor=ACCENT)
        style.configure("TCheckbutton", indicatorbackground=PANEL, indicatorforeground=ACCENT)
        style.map("TCheckbutton", indicatorbackground=[("selected", ACCENT)])
        header = ttk.Frame(root)
        header.pack(fill="x", padx=24, pady=(21, 14))
        ttk.Label(header, text="Mining Fleet", font=("Segoe UI", 21, "bold")).pack(side="left")
        self.trail = ttk.Label(header, foreground=ACCENT, font=("Segoe UI", 12))
        self.trail.pack(side="left")
        self.button(header, tr("+  Register PC"), self.register, True, "right")
        self.button(header, tr("Refresh"), self.refresh, False, "right")
        # Open the per-user console without importing any remote settings or keys.
        if os.name == "nt":
            from pathlib import Path
            import subprocess

            hub = Path(os.environ["LOCALAPPDATA"]) / "SharedSetup" / "Network" / "SharedSetup.exe"
            if hub.is_file() and (hub.parent / "pair.json").is_file():
                def open_network():
                    subprocess.Popen([str(hub), "--network"], cwd=hub.parent)

                self.button(header, "PCs · SSH", open_network, side="right")
        self.group_text = ttk.Label(header, foreground=MUTED)
        self.group_text.pack(side="left", padx=10)
        if fleet.read("cluster.json"):
            self.button(header, tr("Take control"), self.takeover, side="right")
        from gpu_panel import Settings

        style.configure("TNotebook", borderwidth=0)
        style.configure("TNotebook.Tab", padding=(18, 9), background=PANEL, foreground=MUTED)
        style.map(
            "TNotebook.Tab",
            background=[("selected", "#163b3c")],
            foreground=[("selected", ACCENT)],
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", PANEL)],
            foreground=[("readonly", TEXT)],
        )
        style.map("TCheckbutton", background=[("active", PANEL)])
        self.shell = ttk.Frame(root)
        self.shell.pack(fill="both", expand=True)
        style.layout("Shell.TNotebook.Tab", [])
        self.tabs = ttk.Notebook(self.shell, style="Shell.TNotebook")
        self.tabs.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        self.settings = Settings(self.tabs, self)
        self.tabs.add(self.settings, text=tr("Devices & startup"))
        self.profiles = Settings(self.tabs, self, profile=True)
        self.tabs.add(self.profiles, text=tr("Mining profiles"))
        from suite_ui import viewport

        overview = ttk.Frame(self.tabs)
        self.tabs.add(overview, text=tr("Fleet & miners"))
        root = viewport(overview)
        controls = ttk.Frame(root)
        controls.pack(fill="x", padx=24)
        self.button(controls, tr("Cancel queries"), self.cancel_queries, side="right")
        self.button(controls, "◀", lambda: self.turn(-1))
        self.page_number = ttk.Label(controls)
        self.page_number.pack(side="left", padx=6)
        self.button(controls, "▶", lambda: self.turn(1))
        self.table = ttk.Treeview(
            root, columns=("worker", "state", "cpu", "gpu", "shares", "auto"), height=4
        )
        for key, title, size in zip(
            ("#0", *self.table["columns"]),
            (
                tr("Computer / SSH"),
                tr("Worker"),
                tr("Activity"),
                tr("CPU"),
                "GPU",
                tr("Shares A / R"),
                tr("Autostart"),
            ),
            (188, 151, 150, 108, 114, 106, 86),
            strict=True,
        ):
            self.table.heading(key, text=title, anchor="w")
            self.table.column(key, width=size, minwidth=70)
        scroll = ttk.Scrollbar(root, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True, padx=(24, 6))
        self.table.insert("", "end", iid=LOCAL, text=LOCAL)
        self.table.tag_configure("old", foreground="#ffc26b")
        self.table.selection_set(LOCAL)
        self.table.bind("<<TreeviewSelect>>", self.detail)
        self.desc = ttk.Label(root, foreground=MUTED, wraplength=875)
        self.desc.pack(fill="x", padx=24, pady=10)
        nodes = ttk.Frame(root)
        nodes.pack(fill="x", padx=24, pady=(0, 5))
        ttk.Label(nodes, text=tr("NODES    /    OPCA"), foreground=ACCENT).pack(
            side="left", padx=(0, 16)
        )
        self.node_info = ttk.Label(nodes, text=tr("Loading status …"), foreground=TEXT)
        self.node_info.pack(side="left")
        for title, action in [
            (tr("Stop node"), "node-stop"),
            (tr("Start node"), "node-start"),
            (tr("Status"), "node-status"),
            (tr("Register"), "node-add"),
            (tr("Install"), "node-install"),
        ]:
            self.button(nodes, title, lambda a=action: self.command(a), side="right")
        for group in [
            [
                (tr("Start"), "start"),
                (tr("Light"), "light"),
                (tr("Pause until reboot"), "stop"),
                (tr("Stop until resumed"), "disable"),
                (tr("Configuration"), "config"),
                ("OPCA Pool", "opca-pool"),
                ("OPCA Solo", "opca-solo"),
            ],
            [
                (tr("Check updates"), "check"),
                (tr("Install / update miners"), "update"),
                (tr("Install suite"), "install"),
                (tr("Enable autostart"), "auto-on"),
                (tr("Disable autostart"), "auto-off"),
                (tr("Restart PC"), "reboot"),
            ],
            [
                (tr("CPU test"), "bench"),
                (tr("GPU test"), "gpu-bench"),
                (tr("GPU drivers"), "drivers"),
                (tr("Apply"), "apply"),
                (tr("Remove"), "remove"),
            ],
        ]:
            row = ttk.Frame(root)
            row.pack(fill="x", padx=24, pady=3)
            for text, action in group:
                self.button(row, text, lambda a=action: self.command(a), action == "start")
        self.log = tk.Text(
            root,
            height=6,
            bg=PANEL,
            fg=TEXT,
            font=("Consolas", 10),
            padx=12,
            pady=8,
            relief="flat",
            wrap="word",
            state="disabled",
        )
        self.log.pack(fill="x", padx=24, pady=(12, 8))
        ttk.Label(
            root,
            text=tr(
                "Updates every 8 s   ·   Closing this window keeps miners running   ·   A / R = accepted / rejected shares in the log"
            ),
            foreground=MUTED,
        ).pack(anchor="w", padx=24, pady=(0, 15))
        from suite_ui import Navigation

        self.navigation = Navigation(self, overview)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.write(
            tr(
                "Select a computer, then configure its profile and install the miners. Installation does not start mining."
            )
        )
        self.status_jobs = self.root.after(40, self.events)
        self.next_tick = self.root.after_idle(self.tick)

    def close(self):
        if self.dialog.cancel():
            return
        if (
            not self.busy
            and (self.settings.dirty() or self.profiles.dirty())
            and not self.dialog.askyesno(
                tr("Unsaved changes"),
                tr("Discard changes and close Mining Fleet?"),
            )
        ):
            return
        if self.busy:
            return self.write(tr("Wait for the task to finish or stop the benchmark."))
        self.closed = True
        self.polls.close()
        for job in (self.status_jobs, self.next_tick):
            if job is not None:
                self.root.after_cancel(job)
        self.info.clear()
        self.rendered.clear()
        self.received.clear()
        self.journal = board.History()
        self.root.destroy()

    def button(
        self,
        row,
        text,
        fn,
        accent=False,
        side: Literal["left", "right", "top", "bottom"] = "left",
    ):
        ttk.Button(
            row, text=text, command=fn, style="Go.TButton" if accent else "TButton"
        ).pack(side=side, padx=(0, 5))

    def write(self, msg, host=None):
        self.record([(host or LOCAL, msg)])

    def record(self, rows):
        rows = [(host, fleet.diagnostic(msg)) for host, msg in rows]
        self.journal.commit(rows)
        self.log.configure(state="normal")
        self.log.insert("end", "".join(str(msg)[:2048] + "\n" for _, msg in rows))
        self.log.delete("1.0", "end-301lines linestart")
        self.log.see("end")
        self.log.configure(state="disabled")

    def selected(self):
        sel = self.table.selection()
        return sel[0] if sel else None

    def detail(self, *_):
        h = self.selected()
        s = self.info.get(h, {})
        n = s.get("node", {})
        details = tr(n["state"]) if n.get("state") else tr("No node configured")
        if n.get("online"):
            height, t = n["height"], n["target"]
            details += (
                f"   {height:,} / {t:,}   {height / max(1, t):.1%}   ·   {n['peers']} Peers   ·   "
                + ("Suite" if n["managed"] else "external")
            )
        self.node_info.configure(text=details, foreground=ACCENT if n.get("ready") else MUTED)
        cards = [
            label
            for stat in s.get("stats", {}).values()
            for label in stat.get("cards", {}).values()
        ]
        self.desc.configure(
            text=(
                f"{h}   /   "
                + (
                    s.get("error")
                    or s.get("host", "")
                    + "   ·   "
                    + ("   ·   ".join(cards) or s.get("profile", ""))
                )
            )[:130]
        )

    def async_call(self, label, fn):
        if not self.admission.acquire(blocking=False):
            if callable(label):
                label(None, tr("Task still running"))
            else:
                self.busy.discard(label)
                self.write(tr("Task still running"))
            return

        def call():
            try:
                self.q.put((label, fn(), None))
            except board.ERRORS as e:
                self.q.put((label, None, str(e)))

        threading.Thread(target=call, daemon=True).start()

    def turn(self, delta):
        self.page = max(0, min(self.page + delta, (len(self.hosts) - 1) // board.PAGE))
        self.render()

    def render(self):
        start = self.page * board.PAGE
        visible = self.hosts[start : start + board.PAGE]
        if self.page_number.cget("text") != (
            label := f"{self.page + 1} / {1 + (len(self.hosts) - 1) // board.PAGE}"
        ):
            self.page_number.configure(text=label)
        for host in self.table.get_children():
            if host not in visible:
                self.table.delete(host)
                self.rendered.pop(host, None)
        now = time.monotonic()
        for index, host in enumerate(visible):
            data = self.info.get(host, {})
            stale = bool(
                data.get("error")
                or data.get("sync_error")
                or (host in self.received and now - self.received[host] >= board.STALE)
            )
            values = (
                summary(data) if data else ("—", tr("Waiting for status"), "—", "—", "—", "—")
            )
            if stale:
                values = (*values[:1], tr("Stale") + " · " + values[1], *values[2:])
            if self.rendered.get(host) == (values, stale, index):
                continue
            tags = ("old",) if stale else ()
            if not self.table.exists(host):
                self.table.insert("", index, iid=host, text=host, values=values, tags=tags)
            else:
                self.table.item(host, values=values, tags=tags)
                if self.table.index(host) != index:
                    self.table.move(host, "", index)
            self.rendered[host] = (values, stale, index)

    def accept(self, batch):
        records = []
        for host, data in batch.items():
            previous = self.info[host]
            try:
                values = summary(data)
                node = data.get("node", {})
                if "state" in node and not isinstance(node["state"], str):
                    raise ValueError
                if node.get("online") and (
                    not all(
                        type(node.get(key)) is int and 0 <= node[key] < 2**63
                        for key in ("height", "target", "peers")
                    )
                    or type(node.get("managed")) is not bool
                ):
                    raise ValueError
                if any(
                    not isinstance(data.get(k, ""), str)
                    for k in ("host", "error", "profile", "sync_error")
                ):
                    raise ValueError
                for stats in data.get("stats", {}).values():
                    if not all(isinstance(x, str) for x in stats.get("cards", {}).values()):
                        raise ValueError
            except board.ERRORS:
                data = {"error": tr("Invalid response")}
                values = summary(data)
            message = data.get("error") or data.get("sync_error")
            if message:
                if not data.get("host") and previous.get("host"):
                    data = {**previous, "error": str(message)}
                records.append((host, f"{host}   ⚠ {str(message)[:600]}"))
            else:
                self.received[host] = time.monotonic()
                if (
                    not previous
                    or previous.get("error")
                    or previous.get("sync_error")
                    or summary(previous)[1] != values[1]
                ):
                    records.append((host, f"{host}   {values[1]}"))
            self.info[host] = data
            if host == LOCAL and data != previous:
                g = data.get("group")
                text = ""
                if g:
                    text = f"{g['role']}   ·   {g['master']}   ·   v{g['revision']}"
                    if data.get("sync_error"):
                        text += tr(" · last known state")
                self.group_text.configure(text=text)
        if records:
            self.record(records)
        if self.selected() in batch:
            self.detail()

    def events(self):
        if self.closed:
            return
        self.status_jobs = None
        try:
            for _ in range(32):
                try:
                    name, result, error = self.q.get_nowait()
                except queue.Empty:
                    break
                self.admission.release()
                if callable(name):
                    name(result, error)
                else:
                    self.busy.discard(name)
                    if error:
                        self.write(tr("{v0}   Error · {v2}").format(v0=name, v2=error), name)
                    else:
                        self.write(f"{name}   {json.dumps(result, ensure_ascii=False)}", name)
                    self.refresh(reset=True)
            if (
                not self.polls.answers.empty()
                or (self.stamp and time.monotonic() >= self.next_age)
            ) and self.changed():
                self.refresh(reset=True)
            batch, callbacks = self.polls.drain()
            if batch:
                self.accept(batch)
            if batch or time.monotonic() >= self.next_age:
                self.render()
                self.next_age = time.monotonic() + 1
            for token, done, value, error in callbacks:
                if not token.is_set():
                    done(value, error)
        finally:
            if not self.closed:
                self.status_jobs = self.root.after(40, self.events)

    def changed(self):
        try:
            return self.stamp != board.signature()
        except OSError:
            return True

    def cancel_queries(self):
        for done in self.polls.cancel():
            done(None, tr("Queries cancelled"))
        self.received = dict.fromkeys(self.received, float("-inf"))
        self.render()
        self.write(tr("Queries cancelled"))

    def takeover(self):
        g = fleet.group_status()
        if self.dialog.askyesno(
            tr("Change controller"),
            tr(
                "Load the latest state and transfer control from {v1} to {v3}? Miners will keep running."
            ).format(v1=g.get("master"), v3=g["member"]),
        ):
            self.dispatch(LOCAL, "takeover")

    def request_settings(self, slot, host, done, fn):
        if self.changed():
            self.refresh()
        if self.stamp is None:
            done(None, tr("Invalid response"))
            return
        self.polls.read(slot, host, fn, done)

    def refresh(self, reset=False):
        if self.closed:
            return
        try:
            try:
                stamp = board.signature()
            except OSError:
                self.stamp = None
                self.cancel_queries()
                raise
            if reset or stamp != self.stamp:
                for done in self.polls.cancel():
                    done(None, tr("Queries cancelled"))
                self.stamp = None
                self.info = {LOCAL: {}}
                self.received.clear()
                self.hosts = [LOCAL]
                self.group_text.configure(text="")
                self.detail()
                registrations = fleet.read("devices.json", {})
                if not isinstance(registrations, dict) or LOCAL in registrations:
                    raise ValueError("Invalid device registry")
                for host, device in registrations.items():
                    if host != devices.target(**device)["host"]:
                        raise ValueError("Device registration mismatch")
                self.registrations = registrations
                self.hosts.extend(registrations)
                self.info.update({h: {} for h in registrations})
                self.settings.targets(self.info)
                self.profiles.targets(self.info)
                self.stamp = stamp
                self.turn(0)
            self.polls.refresh(self.registrations)
        except board.ERRORS as exc:
            self.turn(0)
            self.write(exc)

    def tick(self):
        if not self.closed:
            self.refresh()
            self.next_tick = self.root.after(8000, self.tick)

    def register(self):
        self.navigation.open("settings.ssh")

    def registration_form(self, w):
        ttk.Label(
            w, text=tr("Nearby device or SSH alias · Verify the SSH host key first")
        ).pack(padx=20, pady=12)
        try:
            hosts = devices.nearby()
        except (OSError, ValueError, fleet.sp.SubprocessError):
            hosts = []
        host = ttk.Combobox(w, values=hosts, width=40)
        host.pack(pady=5)
        user = ttk.Entry(w, width=42)
        ttk.Label(w, text=tr("SSH user (optional for aliases)")).pack()
        user.pack(pady=5)
        kind = ttk.Combobox(w, values=["Linux", "Windows", "Legacy Linux"], state="readonly")
        kind.current(0)
        kind.pack(pady=8)

        def connect():
            address = (user.get() + "@" if user.get() else "") + host.get().strip()
            try:
                dev = devices.target(address, kind.get())
            except ValueError as e:
                return self.dialog.showerror("SSH", str(e), parent=w)
            self.async_call(address, lambda: devices.register(dev))
            self.navigation.open("overview")

        ttk.Button(w, text=tr("Verify identity and register"), command=connect).pack(pady=12)

    def edit(self, host, snapshot, w):
        c = snapshot["config"]
        ttk.Label(
            w,
            text=tr("Edit locally")
            if host == LOCAL
            else tr(
                "Configuration on the selected computer · Edit shared settings on the controller"
            ),
            foreground=ACCENT,
        ).grid(row=0, columnspan=2, padx=16, pady=12)
        c = {**fleet.EXAMPLE, **c}
        group = fleet.group_status()
        fields = {}
        sections = {
            tr("Worker & account"): {"worker": tr("Worker"), "account": tr("Payout account")},
            tr("CPU & XMR"): {
                "cpu": tr("Enable CPU mining"),
                "threads": tr("Threads"),
                "huge_pages": tr("Huge pages"),
                "cpu_mode": tr("CPU mode for Start / Light"),
                "cpu_pool": tr("XMR pool"),
                "cpu_login": tr("XMR login"),
            },
            tr("GPU & Quantus"): {
                "gpu": tr("GPU miner"),
                "algorithm": tr("GPU algorithm"),
                "gpu_pool": tr("GPU pool"),
                "gpu_login": tr("GPU login"),
                "max_temp": tr("Temperature limit °C (SRB)"),
                "quantus_kernel": tr("Quantus kernel (0 = Auto)"),
            },
            "OPCA": {
                "opca_address": tr("Public OPCA address"),
                "opca_pool": tr("OPCA pool"),
            },
        }
        groups = ttk.Notebook(w, style="TNotebook")
        groups.grid(row=1, column=0, columnspan=2, sticky="nsew", padx=6)
        w.columnconfigure(0, weight=1)
        w.rowconfigure(1, weight=1)
        for title, options_map in sections.items():
            tab = ttk.Frame(groups, padding=(14, 12))
            tab.columnconfigure(1, weight=1)
            groups.add(tab, text=title)
            for i, (k, label) in enumerate(options_map.items()):
                ttk.Label(tab, text=label).grid(row=i, column=0, sticky="w", padx=12, pady=4)
                v = tk.StringVar(value=str(c.get(k, fleet.EXAMPLE[k])))
                fields[k] = v
                options = (
                    ["True", "False"]
                    if type(c[k]) is bool
                    else ["srb", "onezero", "lol", "off"]
                    if k == "gpu"
                    else ["xmr", "opca-pool", "opca-solo"]
                    if k == "cpu_mode"
                    else ["0", "1", "2"]
                    if k == "quantus_kernel"
                    else []
                )
                widget = (
                    ttk.Combobox(
                        tab, textvariable=v, values=options, width=44, state="readonly"
                    )
                    if options
                    else ttk.Entry(tab, textvariable=v, width=46)
                )
                if (
                    group
                    and k in fleet.syncmesh.FIELDS
                    and (group["role"] != "Master" or host != LOCAL)
                ):
                    widget.configure(state="disabled")
                widget.grid(row=i, column=1, padx=16, sticky="ew")

        if set(fields) != set(c):
            raise ValueError(tr("This profile has unknown fields. Saving is disabled."))
        self.profiles.fields = fields
        self.profiles.original = {k: v.get() for k, v in fields.items()}

        def submit():
            if group and group != fleet.group_status():
                return self.dialog.showerror(
                    tr("State changed"), tr("Reopen settings."), parent=w
                )
            try:
                data = fleet.validate(
                    {
                        k: (v.get() == "True" if type(c[k]) is bool else type(c[k])(v.get()))
                        for k, v in fields.items()
                    }
                )
                if host != LOCAL and fields["worker"].get() == "auto":
                    data["worker"] = "auto"
            except ValueError as exc:
                return self.dialog.showerror(tr("Configuration"), str(exc), parent=w)
            msg = fleet.cpu_target(data)
            if data["gpu"] != "off":
                msg += "\nGPU " + data["gpu_pool"] + " · " + fleet.login(data, "gpu")
            if data["opca_address"] and data["cpu_mode"] == "xmr":
                msg += "\nOPCA optional · " + data["opca_address"]
            if data["account"] == fleet.EXAMPLE["account"]:
                msg += "\n\n" + tr(
                    "Enter your own unMineable account before mining. The example is a placeholder."
                )
            if group and group["role"] == "Master":
                msg += tr(
                    "\n\nCPU mode, OPCA address, pools and GPU algorithm apply to the entire group on the next start."
                )
            if self.dialog.askyesno(
                tr("Verify payout"),
                tr("{v0}\n{v2}\n\nSave these payout settings?").format(v0=host, v2=msg),
                parent=w,
            ):
                self.profiles.save_config(host, snapshot, data)

        ttk.Label(
            w, text=tr("Pool format: host:port · Login supports {account} and {worker}")
        ).grid(row=2, columnspan=2, pady=8)
        ttk.Button(w, text=tr("Verify payout and save"), command=submit).grid(
            row=3, columnspan=2, pady=14
        )

    def dispatch(self, host, cmd, data=None):
        if (
            cmd
            in (
                "auto-on",
                "auto-off",
                "configure",
                "driver-stock",
                "driver-install",
                "driver-quantus",
            )
            and fleet.group_status().get("role", "Master") != "Master"
        ):
            return self.dialog.showerror(
                "Master", tr("Take control before making this change.")
            )
        if host in self.busy and cmd not in ("stop", "disable"):
            return self.write(tr("Task still running"))
        self.write(f"{host}   ›   {cmd}")
        self.busy.add(host)

        def work():
            if (
                cmd
                in (
                    "auto-on",
                    "auto-off",
                    "driver-stock",
                    "driver-install",
                    "driver-quantus",
                )
                and fleet.read("cluster.json")
                and fleet.synchronize()["role"] != "Master"
            ):
                raise ValueError(tr("Controller changed"))
            if cmd == "bench":
                return fleet.benchmark(data)
            if cmd == "gpu-bench":
                return fleet.gpu_benchmark()
            if host == LOCAL:
                return fleet.action(cmd, data)
            return devices.remote(host, cmd, data)

        self.async_call(host, work)

    def drivers(self, host):
        import webbrowser

        import drivers

        win = (
            fleet.WIN
            if host == LOCAL
            else fleet.read("devices.json", {}).get(host, {}).get("kind") == "Windows"
        )
        w = self.navigation.detail("drivers", tr("GPU drivers"), scroll=True)
        ttk.Label(
            w,
            text=host + tr("   /   GPU drivers"),
            foreground=ACCENT,
            font=("Segoe UI", 14, "bold"),
        ).pack(anchor="w", padx=20, pady=16)

        def item(label, callback):
            ttk.Button(w, text=label, command=callback).pack(fill="x", padx=20, pady=4)

        def execute(cmd):
            if cmd == "driver-install" and not self.dialog.askyesno(
                host,
                tr(
                    "Prepare nvdriver with fix #3827? GTX 1080 Ti and GTX 1060 6GB use PR #2180 with locally extracted firmware. Other cards use 0.4.0. Requires sudo. On recognized Ubuntu RAM log volumes up to 128 MiB, rsyslog rotation is checked every five minutes. Active drivers stay unchanged."
                ),
                parent=w,
            ):
                return
            if cmd == "driver-quantus" and not self.dialog.askyesno(
                host,
                tr(
                    "Start an experimental GPU session with your Quantus profile? Use only an idle Linux computer without a desktop. Video output may fail. Pascal has no power limit. The session stops at 75 °C. Stop restores the NVIDIA driver. A freeze may require a cold boot."
                ),
                parent=w,
            ):
                return
            if cmd == "driver-stock" and not self.dialog.askyesno(
                host,
                tr("Use the standard NVIDIA driver after the next restart?"),
                parent=w,
            ):
                return
            self.navigation.prev()
            self.dispatch(host, cmd)

        item(
            tr("Show drivers by PCI slot in the log"),
            lambda: execute("driver-status"),
        )
        if win:
            for text, url in drivers.PROJECTS.items():
                item(text, lambda u=url: webbrowser.open(u))
            note = tr(
                "External projects. The suite does not install USB patches or change firmware."
            )
        else:
            item(
                tr("Install nvdriver · PR #2180 for the 1080 Ti"),
                lambda: execute("driver-install"),
            )
            if (
                host == LOCAL
                or fleet.read("devices.json", {}).get(host, {}).get("kind") == "Linux"
            ):
                item(
                    tr("Pascal · Start Quantus with nvdriver"),
                    lambda: execute("driver-quantus"),
                )
            item(
                tr("NVIDIA on next boot · managed devices"),
                lambda: execute("driver-stock"),
            )
            note = tr(
                "PR #2180 requires a verified local firmware source. GP106 runs experimentally with 6016 MiB. No automatic activation at boot."
            )
        ttk.Label(w, text=note, wraplength=420, foreground=MUTED).pack(
            anchor="w", padx=20, pady=16
        )
        return w

    def command(self, cmd):
        host = self.selected()
        if not host:
            return
        if cmd == "drivers":
            return self.settings.select(host)
        legacy = fleet.read("devices.json", {}).get(host, {}).get("kind") == "Legacy Linux"
        if (
            legacy
            and cmd == "disable"
            and not self.dialog.askyesno(
                host,
                tr(
                    "Stop the legacy device and disable autostart? It stays disabled even after a manual start until you re-enable it."
                ),
            )
        ):
            return
        if (
            legacy
            and cmd.startswith(("opca-", "node-"))
            and not self.info.get(host, {}).get("group")
        ):
            return self.write(
                tr(
                    "This computer uses legacy Linux services. The new suite is not installed yet."
                )
            )
        if cmd == "node-add":
            if host != LOCAL:
                return self.write(
                    tr("Select opacrad locally in the app on the target computer.")
                )
            path = filedialog.askopenfilename(
                title=tr("Select a verified opacrad executable"),
                filetypes=[("Opacra", fleet.nodes.EXE)],
            )
            if path and self.dialog.askyesno(
                tr("Register node"),
                tr("Save as the local Opacra node for future starts?\n") + path,
            ):
                self.dispatch(host, cmd, path)
            return
        if legacy and (
            cmd in ("config", "install", "light")
            or (cmd in ("update", "check") and not self.info.get(host, {}).get("group"))
        ):
            return self.write(tr("Existing system services · Use the original tools."))
        if cmd == "config":
            return self.profiles.select(host)
        if cmd in ("install", "remove", "reboot") and host == LOCAL:
            return self.write(tr("This action requires a registered SSH computer."))
        if cmd in ("bench", "gpu-bench", "apply") and host != LOCAL:
            return self.write(tr("Select This PC to run a benchmark."))
        if cmd == "bench":
            counts = self.dialog.askstring(
                "Offline · XMRig", tr("Threads per run (35 seconds)"), initialvalue="2,3"
            )
            if isinstance(counts, str) and counts:
                try:
                    self.dispatch(host, cmd, [int(x) for x in counts.split(",")])
                except ValueError:
                    self.write(tr("Enter comma-separated numbers."))
            return
        questions = {
            "gpu-bench": tr(
                "Measure with real GPU load on the configured pool for 180 seconds?"
            ),
            "reboot": tr("Restart the computer now? Unsaved work may be lost."),
            "remove": tr("Remove from this list? Miners will keep running."),
            "auto-on": tr("Start mining at sign-in? A manual stop stays in effect."),
            "auto-off": tr("Disable automatic mining at sign-in?"),
            "install": tr("Install or overwrite public suite files in the user folder?"),
            "update": tr("Download and replace miners from the publisher?"),
            "apply": tr("Apply the highest CPU throughput from the last test?"),
            "start": tr("Start the saved profile?"),
            "light": tr("Start Light with up to two CPU threads?"),
            "node-install": tr(
                "Install the verified opacrad executable from GitHub? It will not start automatically."
            ),
            "node-start": tr(
                "Start a local Opacra node or use an existing one? Synchronization requires disk space."
            ),
            "node-stop": tr("Stop the suite-managed node? Connected wallets will disconnect."),
            "opca-pool": tr(
                "Start OPCA on the configured pool along with the saved GPU profile?"
            ),
            "opca-solo": tr(
                "Start OPCA on your synchronized node along with the saved GPU profile?"
            ),
        }
        if not legacy:
            questions["disable"] = tr("Stop mining until the next manual start?")
        if legacy and cmd.startswith("opca-"):
            questions[cmd] = (
                tr("Pause current CPU mining and start ")
                + cmd
                + tr(
                    " on the target? GPU and autostart settings stay unchanged. A normal start restores the previous mode.\n"
                )
                + fleet.cpu_target(fleet.selected(fleet.config(), cmd))
                if fleet.group_status()
                and self.info[host]["group"].get("revision")
                == fleet.group_status().get("revision")
                else tr("Start OPCA with the selected profile and pause current CPU mining?")
            )
        if legacy and cmd in ("update", "check"):
            questions[cmd] = tr(
                "Check or update only the additional OPCA miner on this device?"
            )
        if cmd in ("start", "light", "gpu-bench", "opca-solo", "opca-pool") and host == LOCAL:
            try:
                c = fleet.selected(fleet.config(), cmd)
            except ValueError as error:
                return self.write(error)
            if cmd != "gpu-bench":
                questions[cmd] += "\n" + fleet.cpu_target(c)
            if c["gpu"] != "off":
                questions[cmd] += "\nGPU " + c["gpu_pool"] + " · " + fleet.login(c, "gpu")
        if cmd in questions and not self.dialog.askyesno(
            host, questions[cmd] + tr("\n\nTarget · ") + host
        ):
            return
        if cmd == "remove":
            rigs = fleet.read("devices.json", {})
            rigs.pop(host, None)
            fleet.save("devices.json", rigs)
            self.page = 0
            self.turn(0)
            self.table.selection_set(LOCAL)
            return self.refresh()
        self.dispatch(host, cmd)


def show():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    show()
