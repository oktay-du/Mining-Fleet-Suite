"""One settings view for the local PC and trusted SSH targets."""

import tkinter as tk
import webbrowser
from tkinter import filedialog, ttk
from typing import Literal

import fleet
import vbios
from i18n import tr

BG, PANEL, TEXT, MUTED, ACCENT = "#070e0c", "#091310", "#f0f5fc", "#b0c9c0", "#69e6c5"
LOCAL = tr("This PC")


def tip(widget, text):
    popup = None

    def close(event=None):
        nonlocal popup
        if popup:
            popup.destroy()
            popup = None

    def show(event):
        nonlocal popup
        close()
        root = widget.winfo_toplevel()
        popup = tk.Label(
            root,
            text=text,
            justify="left",
            wraplength=380,
            padx=12,
            pady=9,
            background="#e3f4f3",
            foreground=BG,
        )
        popup.update_idletasks()
        x = event.x_root - root.winfo_rootx()
        y = widget.winfo_rooty() - root.winfo_rooty()
        below = y + widget.winfo_height() + 4
        popup.place(
            x=max(0, min(x, root.winfo_width() - popup.winfo_reqwidth() - 6)),
            y=below
            if below + popup.winfo_reqheight() < root.winfo_height()
            else max(0, y - popup.winfo_reqheight() - 3),
        )
        popup.lift()

    widget.bind("<Enter>", show)
    for evt in ("<Leave>", "<ButtonPress>", "<Destroy>", "<Unmap>"):
        widget.bind(evt, close, add="+")


def row(parent, top=8):
    frame = ttk.Frame(parent)
    frame.pack(fill="x", pady=(top, 0))
    return frame


def button(
    frame, label, fn, accent=False, side: Literal["left", "right", "top", "bottom"] = "left"
):
    btn = ttk.Button(frame, text=label, command=fn, style="Go.TButton" if accent else "TButton")
    btn.pack(side=side, padx=(0, 8))
    return btn


class Settings(ttk.Frame):
    def __init__(self, parent, app, profile=False):
        super().__init__(parent, padding=(18, 8))
        self.app = app
        self.profile = profile
        self.fields = {}
        self.original = {}
        self.host, self.data, self.generation = LOCAL, None, 0
        self.hosts = [LOCAL]
        top = row(self)
        ttk.Label(top, text=tr("Target computer"), foreground=ACCENT).pack(
            side="left", padx=(0, 14)
        )
        self.combo = ttk.Combobox(
            top,
            state="readonly",
            width=39,
            values=self.hosts,
            postcommand=lambda: self.targets(self.app.info),
        )
        self.combo.pack(side="left", padx=(0, 14))
        self.combo.current(0)
        self.combo.bind(
            "<<ComboboxSelected>>",
            lambda e: self.select(self.hosts[self.combo.current()]),
        )
        button(top, tr("Reload"), lambda: self.select(self.host))
        self.meta = ttk.Label(top, foreground=MUTED)
        self.meta.pack(side="right")
        self.body = ttk.Frame(self)
        self.body.pack(fill="both", expand=True)
        self.note = ttk.Label(self, foreground=ACCENT, wraplength=850, justify="left")
        self.note.pack(anchor="w", pady=8)

    def targets(self, status):
        if status:
            self.hosts = list(status)
            self.combo.configure(
                values=[
                    h + "   ·   " + s["host"] if s.get("host") and s["host"] != h else h
                    for h, s in status.items()
                ]
            )
            if self.host in status:
                self.combo.current(self.hosts.index(self.host))
            else:
                self.combo.set("")
                self.note.configure(text=tr("Stale"))

    def dirty(self):
        if self.profile:
            return any(v.get() != self.original[k] for k, v in self.fields.items())
        if not self.data:
            return False
        return self.device_state() != self.original

    def device_state(self):
        return (self.auto.get(), self.mining.get(), self.boot.get(), self.temp.get())

    def select(self, host, note="", after_save=False):
        if not after_save:
            self.app.tabs.select(self)
            if self.dirty() and not self.app.dialog.askyesno(
                tr("Unsaved changes"),
                tr("Discard changes and reload the target?"),
            ):
                if self.host in self.hosts:
                    self.combo.current(self.hosts.index(self.host))
                return
        self.fields = {}
        self.original = {}

        self.host = host
        if host in self.hosts:
            self.combo.current(self.hosts.index(host))
        self.generation += 1
        ticket = self.generation
        self.data = None
        for child in self.body.winfo_children():
            child.destroy()
        self.meta.configure(text="")
        self.note.configure(text=tr("Querying device …"))

        def done(info, error):
            if ticket != self.generation:
                return
            if error or not info:
                self.note.configure(text=error or tr("Device unreachable"))
                return
            self.data = info
            if self.profile:
                self.meta.configure(text=info["host"] + "   /   " + info["os"])
                if info["legacy"] or not info.get("config"):
                    self.note.configure(
                        text=tr("Legacy device with its own services. Use the original tools.")
                    )
                    return
                self.app.edit(host, info, self.body)
                self.note.configure(
                    text=note
                    or tr(
                        "This profile applies to the selected computer. The controller manages shared settings."
                    )
                )
                return
            self.draw(info)
            self.note.configure(
                text=note
                or tr("The active driver is read from the target. Apply saves changes.")
            )

        def read_settings():
            import optimizer as opt

            return opt.send(None if host == LOCAL else host, "read")

        self.app.request_settings(self.profile, host, done, read_settings)

    def submit(self, host, info, task, **data):
        import optimizer as opt

        if host in self.app.busy:
            return self.app.dialog.showinfo(host, tr("Task already running."))
        self.app.busy.add(host)

        def state():
            return (
                {k: v.get() for k, v in self.fields.items()}
                if self.profile
                else self.device_state()
            )

        submitted = state()
        self.note.configure(text=host + tr(" · Task running …"))

        def done(result, error):
            self.app.busy.discard(host)
            msg = error or str(result)
            self.app.write(host + " · " + msg, host)
            self.app.refresh(reset=True)
            if error or task == "install":
                (self.app.dialog.showerror if error else self.app.dialog.showinfo)(
                    host, msg, parent=self
                )
            if self.host == host and self.data is info:
                if not error and task in ("configure", "apply"):
                    other = self.app.settings if self.profile else self.app.profiles
                    if other.host == host and other.data and not other.dirty():
                        other.generation = 0
                    if state() == submitted:
                        self.select(host, note=tr("Settings saved."), after_save=True)
                    else:
                        self.note.configure(
                            text=tr("Submitted settings saved. Newer edits are still pending.")
                        )
                else:
                    self.note.configure(text=msg[:235])

        self.app.async_call(
            done, lambda: opt.send(None if host == LOCAL else host, task, info, **data)
        )

    def save_config(self, host, snapshot, data):
        self.submit(host, snapshot, "configure", config=data)

    def draw(self, info):
        self.meta.configure(
            text=info["os"] + "   /   " + info["kernel"] + "   ·   " + info["arch"]
        )
        header = row(self.body, 16)
        ttk.Label(header, text=info["host"], font=("Segoe UI", 16, "bold")).pack(side="left")
        if not info["legacy"]:
            button(
                header,
                tr("Configure miners"),
                lambda: self.app.profiles.select(self.host),
                side="right",
            )
        button(header, tr("Driver details"), lambda: self.app.drivers(self.host), side="right")
        self.auto = tk.BooleanVar(value=info["app"])
        self.mining = tk.BooleanVar(value=info["mining"])
        self.boot = tk.StringVar(value=info["boot"])
        self.temp = tk.StringVar(value=str(info.get("temp", "")))
        self.original = self.device_state()
        startup = row(self.body, 14)
        ttk.Checkbutton(
            startup, text=tr("Open the app at desktop sign-in"), variable=self.auto
        ).pack(side="left", padx=(0, 20))
        ttk.Checkbutton(
            startup, text=tr("Start mining automatically"), variable=self.mining
        ).pack(side="left", padx=(0, 20))
        if type(info.get("temp")) is int:
            ttk.Label(startup, text=tr("Stop GPU at °C")).pack(side="left")
            ttk.Spinbox(
                startup, from_=60, to=info["temp"], width=4, textvariable=self.temp
            ).pack(side="left", padx=8)
        ttk.Label(
            self.body,
            text=tr(
                "Linux requires a graphical session with Tk for this interface. The mining service runs independently."
            )
            if info["os"] == "Linux"
            else tr(
                "Both startup settings apply at Windows sign-in. Manual mining stops remain active."
            ),
            foreground=MUTED,
        ).pack(anchor="w", pady=(8, 12))
        heading = row(self.body)
        ttk.Label(
            heading, text=tr("GRAPHICS CARDS    /    ACTIVE DRIVER"), foreground=ACCENT
        ).pack(side="left")
        ttk.Label(heading, text=tr("Boot profile & tools"), foreground=MUTED).pack(side="right")
        area = ttk.Frame(self.body)
        area.pack(fill="both", expand=True, pady=8)
        canvas = tk.Canvas(area, bg=BG, highlightthickness=0, height=100)
        bar = ttk.Scrollbar(area, command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        grid = ttk.Frame(canvas)
        win = canvas.create_window(0, 0, window=grid, anchor="nw")
        grid.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win, width=e.width))
        if not info["cards"]:
            ttk.Label(grid, text=tr("No GPU detected. Check driver status.")).pack()
        for i, c in enumerate(info["cards"]):
            box = row(grid)
            box.columnconfigure(0, weight=1)
            ttk.Label(
                box,
                text=f"GPU {i}    {c['name']}",
                font=("Segoe UI", 11, "bold"),
                wraplength=405,
            ).grid(row=0, column=0, sticky="w")
            line = f"{c['bus']}    {c['vendor']}:{c['code']}    {c['driver']} {c['version']}"
            ttk.Label(box, text=line, foreground=MUTED).grid(
                row=1, column=0, sticky="w", pady=4
            )
            managed = c["bus"] in info["managed"] and len(info["managed"]) == 1
            if managed:
                choice = ttk.Combobox(
                    box,
                    width=13,
                    state="readonly",
                    values=["nvidia", "nvidia_rs"],
                    textvariable=self.boot,
                )
                tip(
                    choice,
                    tr(
                        "Driver for the next boot. This device has a local driver switch with fallback."
                    ),
                )
            else:
                choice = ttk.Combobox(box, width=13, state="disabled", values=[c["driver"]])
                choice.current(0)
                tip(
                    choice,
                    tr(
                        "No managed Linux boot profile. Experimental sessions do not change startup."
                    ),
                )
            choice.grid(row=0, column=1, rowspan=2, padx=10)
            btn = ttk.Button(
                box,
                text=tr("Optimize GPU"),
                style="Go.TButton",
                command=lambda g=c: Optimizer(self, self.host, info, g),
            )
            btn.grid(row=0, column=2, rowspan=2, padx=6)
            if c["vendor"] != "10de":
                btn.configure(text=tr("VBIOS & Tools"), command=lambda g=c: BiosView(self, g))
            ttk.Separator(grid).pack(fill="x", pady=6)
        actions = row(self.body)
        button(actions, tr("Apply"), lambda: self.apply(info), True, "right")
        ttk.Label(
            actions,
            text=tr("Only managed Linux GPUs can switch boot profiles.")
            if info["os"] == "Linux"
            else tr("Linux driver switching requires a Linux target."),
            foreground=MUTED,
        ).pack(side="left")

    def apply(self, info):
        reboot = False
        if self.boot.get() == info["boot"] and not self.app.dialog.askyesno(
            self.host, tr("Save the startup and temperature settings for this device?")
        ):
            return
        if self.boot.get() != info["boot"]:
            reboot = self.app.dialog.askyesnocancel(
                info["host"],
                tr("Switch on boot to ")
                + self.boot.get()
                + tr(
                    "? Desktop or GPU access may fail.\n\nYes – save and restart in 1 minute\nNo – apply on the next normal boot\nCancel – discard changes"
                ),
                parent=self,
            )
            if reboot is None:
                return
        try:
            temp = int(self.temp.get()) if type(info.get("temp")) is int else info.get("temp")
        except ValueError:
            return self.app.dialog.showerror(
                tr("Temperature"), tr("Enter a whole number of degrees.")
            )
        self.submit(
            self.host,
            info,
            "apply",
            app=self.auto.get(),
            mining=self.mining.get(),
            bus=next(iter(info["managed"]), None),
            boot=self.boot.get(),
            reboot=reboot,
            temp=temp,
        )


class BiosView(ttk.Frame):
    def __init__(self, parent, card):
        panel = parent.panel if isinstance(parent, Optimizer) else parent
        nav = panel.app.navigation
        info = parent.info if isinstance(parent, Optimizer) else parent.data
        super().__init__(
            nav.detail("bios", "VBIOS & Tools · " + info["host"], scroll=True),
            padding=(14, 6),
        )
        self.pack(fill="both", expand=True)
        self.card = card
        key = vbios.identity(card)
        ref = vbios.BOARDS.get(key)
        ttk.Label(self, text=card["name"], font=("Segoe UI", 15, "bold"), wraplength=640).pack(
            anchor="w"
        )
        ttk.Label(
            self,
            text=f"{key}   ·   {card['bus']}   ·   VBIOS {card.get('vbios') or tr('unknown')}",
            foreground=MUTED,
        ).pack(anchor="w", pady=6)
        hint = tr("No exact board reference. Model matches are search hints only.")
        if ref:
            hint = tr("Reference   ·   {v1}   ·   {v3}   ·   {v5}").format(
                v1=ref[0], v3=ref[1], v5=ref[2] or "check memory separately"
            )
        if card.get("mobile"):
            hint = tr("Laptop – check firmware with the device manufacturer only.")
        ttk.Label(self, text=hint, wraplength=640, foreground=ACCENT).pack(anchor="w", pady=6)
        self.links(vbios.links(card))
        line = row(self, 16)
        button(line, tr("Check local ROM …"), self.choose, True)
        button(line, tr("Copy search query"), self.copy)
        self.result = tk.StringVar(
            value=tr("Select a ROM dump or comparison file. The file stays on this computer.")
        )
        ttk.Label(
            self,
            textvariable=self.result,
            background=PANEL,
            foreground=TEXT,
            padding=12,
            wraplength=615,
            justify="left",
        ).pack(fill="x", pady=12)
        ttk.Label(self, text=tr("Minerstat   /   External tools"), foreground=ACCENT).pack(
            anchor="w"
        )
        self.links(vbios.TOOLS)
        ttk.Label(
            self,
            text=tr(
                "Comparison only. This cannot verify origin or flash compatibility. No upload or automatic flashing. Links open in your browser."
            ),
            foreground=MUTED,
            wraplength=635,
        ).pack(anchor="w", pady=12)

    def links(self, entries):
        line = None
        for i, (name, url) in enumerate(entries.items()):
            if line is None or i % 3 == 0:
                line = row(self)
            tip(button(line, name, lambda u=url: webbrowser.open(u)), url)

    def copy(self):
        c = self.card
        self.clipboard_clear()
        self.clipboard_append(
            fleet.diagnostic(
                " ".join([c["name"], vbios.identity(c), c.get("vbios", ""), "VBIOS"])
            )
        )

    def choose(self):
        filename = filedialog.askopenfilename(
            parent=self, filetypes=[("VBIOS", "*.rom *.bin"), (tr("All files"), "*.*")]
        )
        if not filename:
            return
        try:
            r = vbios.inspect_rom(filename)
            self.result.set(
                "\n".join(
                    [
                        vbios.compare(self.card, r),
                        f"{r['size']:,} Bytes   ·   " + ", ".join(r["ids"][:4]),
                        "Subsystem   "
                        + (r["sub"] or tr("unknown"))
                        + "   ·   "
                        + ", ".join(r["boards"][:2]),
                        tr("Identifier   ") + (", ".join(r["labels"][:3]) or tr("unknown")),
                        tr("Memory hints   ") + (", ".join(r["memory"][:3]) or tr("unknown")),
                        "SHA-256   " + r["sha256"],
                    ]
                )
            )
        except (OSError, ValueError) as exc:
            self.result.set(tr("Check canceled. ") + str(exc)[:200])


class Optimizer(ttk.Frame):
    def __init__(self, panel, host, info, c):
        import optimizer as opt

        self.panel, self.host, self.info, self.gpu = panel, host, info, c
        self.app = panel.app
        super().__init__(
            self.app.navigation.detail("optimize", tr("GPU optimization")), padding=(12, 4)
        )
        self.pack(fill="both", expand=True)
        self.selected_keys = []
        self.reasons = {p["key"]: opt.reason(p, c, info) for p in opt.PROJECTS}
        self.values = {k: tk.BooleanVar(self) for k in self.reasons}
        self.show_all = tk.BooleanVar(self)
        top = row(self)
        ttk.Label(top, text=tr("Optimize GPU"), font=("Segoe UI", 18, "bold")).pack(side="left")
        ttk.Label(top, text=info["host"] + "   /   " + info["os"], foreground=ACCENT).pack(
            side="right"
        )
        ttk.Label(
            self,
            text=f"{c['name']}    ·    {c['vendor']}:{c['code']}   {c['sub']}    ·    {c['driver']} {c['version']}    ·    VBIOS {c['vbios'] or '–'}",
            foreground=MUTED,
        ).pack(anchor="w", pady=6)
        line = row(self)
        button(line, tr("Recommended"), self.defaults)
        button(line, tr("None"), lambda: self.set_keys([]))
        bios = button(line, tr("VBIOS & Tools"), lambda: BiosView(self, c))
        tip(
            bios,
            tr("Compare IDs, check a local file and open sources. No flashing."),
        )
        ttk.Checkbutton(
            line,
            text=tr("Include incompatible projects"),
            variable=self.show_all,
            command=self.render,
        ).pack(side="right")
        ttk.Label(
            self,
            text=tr("Manual selection creates a checklist. Hover over a project for details."),
            foreground=MUTED,
        ).pack(anchor="w", pady=10)
        area = ttk.Frame(self)
        area.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(area, bg=BG, highlightthickness=0, height=180)
        bar = ttk.Scrollbar(area, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.gridbox = ttk.Frame(self.canvas)
        win = self.canvas.create_window(0, 0, window=self.gridbox, anchor="nw")
        self.gridbox.bind(
            "<Configure>",
            lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(win, width=e.width))
        self.bind(
            "<MouseWheel>",
            lambda e: self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"),
        )
        self.bind("<Button-4>", lambda e: self.canvas.yview_scroll(-1, "units"))
        self.bind("<Button-5>", lambda e: self.canvas.yview_scroll(1, "units"))
        self.detail = ttk.Label(self, wraplength=675, foreground=MUTED, justify="left")
        self.detail.pack(fill="x", pady=8)
        end = row(self)
        self.count = ttk.Label(end, foreground=ACCENT)
        self.count.pack(side="left")
        self.install = button(end, tr("Install"), self.apply, True, "right")
        button(end, tr("Copy plan"), self.copy, side="right")
        self.render()
        self.defaults()

    def render(self):
        import optimizer as opt

        for widget in self.gridbox.winfo_children():
            widget.destroy()
        for p in opt.PROJECTS:
            k = p["key"]
            r = self.reasons[k]
            if r:
                reason, sep, detail = r.partition(" · ")
                r = tr(reason) + sep + detail
            if (
                r
                and not self.show_all.get()
                and not (
                    k == "rs"
                    and self.gpu["code"] in ("1b06", "1c03", "2182")
                    and self.info["os"] == "Linux"
                )
            ):
                continue
            line = row(self.gridbox, 2)
            check = ttk.Checkbutton(
                line,
                text=tr(p["name"]),
                variable=self.values[k],
                command=lambda key=k: self.toggle(key),
            )
            check.pack(side="left")
            if r:
                check.configure(state="disabled")
            tip(check, tr(p["tip"]) + ("\n" + r if r else ""))
            button(
                line,
                tr("Source ↗"),
                lambda url=p["url"]: webbrowser.open(url),
                side="right",
            )
            mode = opt.method(p, self.info)
            ttk.Label(
                line,
                text=r or tr(mode),
                foreground=MUTED if r or mode == "Manual" else ACCENT,
                wraplength=250,
            ).pack(side="right", padx=10)
        self.canvas.yview_moveto(0)

    def automatic(self):
        import optimizer as opt

        return [
            k for k in self.selected_keys if opt.method(opt.INDEX[k], self.info) != "Manual"
        ]

    def defaults(self):
        import optimizer as opt

        self.set_keys(
            [
                k
                for k in self.values
                if not self.reasons[k]
                and opt.INDEX[k]["default"]
                and opt.method(opt.INDEX[k], self.info) != "Manual"
            ]
        )
        self.detail.configure(
            text=tr(
                "Default selections include diagnostics and tools without automatic overclocking. Compatibility does not guarantee performance."
            )
        )

    def set_keys(self, keys):
        self.selected_keys = keys
        for k, v in self.values.items():
            v.set(k in keys)
        n = len(self.automatic())
        self.count.configure(
            text=tr("{v0} packages    ·    {v2} manual").format(v0=n, v2=len(keys) - n)
        )
        self.install.configure(state="normal" if n else "disabled")
        self.detail.configure(text="")

    def toggle(self, k):
        import optimizer as opt

        old = self.selected_keys
        self.set_keys(
            opt.choose(old, k) if self.values[k].get() else [x for x in old if x != k]
        )
        changed = [opt.INDEX[x]["name"] for x in old if x not in self.selected_keys and x != k]
        self.detail.configure(
            text=(
                tr("Deselected due to conflict: ") + ", ".join(changed)
                if changed
                else tr(opt.INDEX[k]["tip"])
            )
        )

    def copy(self):
        import optimizer as opt

        lines = [self.gpu["name"] + " · " + self.info["os"]]
        for k in self.selected_keys:
            p = opt.INDEX[k]
            lines.extend(
                [
                    tr(p["name"]) + " (" + tr(opt.method(p, self.info)) + ")",
                    tr(p["tip"]),
                    p["url"],
                ]
            )
        self.clipboard_clear()
        self.clipboard_append("\n".join(map(fleet.diagnostic, lines)))
        self.detail.configure(text=tr("Plan and project links copied to clipboard."))

    def apply(self):
        import optimizer as opt

        keys = self.automatic()
        if not keys:
            return
        msg = [self.info["host"] + " · " + self.gpu["name"], ""]
        for k in keys:
            asset = opt.MODELS["assets"].get(k + "-" + self.info["os"])
            msg.append("• " + (asset["name"] if asset else opt.INDEX[k]["name"]))
        if "rs" in keys:
            msg.append(
                tr(
                    "Prepare the Linux module system-wide with sudo. No activation. Small RAM log volumes get a rotation check."
                )
            )
        if "curve" in keys and self.info["os"] == "Windows":
            msg.append(
                tr(
                    "Confirm Windows setup separately. On remote computers the installer is only staged."
                )
            )
        msg.append(
            tr(
                "\nManual steps are skipped. No firmware is flashed. Packages already installed remain in place on failure. Continue?"
            )
        )
        if self.app.dialog.askyesno(tr("Review installation"), "\n".join(msg), parent=self):
            self.panel.submit(self.host, self.info, "install", keys=keys, bus=self.gpu["bus"])
            self.app.navigation.prev()
