"""suite integration navigation. Keep settings on this PC and fleet actions in the dashboard."""

import json
import tkinter as tk
from tkinter import ttk

import suite_link as link
from i18n import LANGUAGE, tr

MINT = "#69e6c5"
DIM = "#b0c9c0"


def label(p, text, color=DIM):
    w = ttk.Label(
        p,
        text=text,
        justify="right" if LANGUAGE == "ar" else "left",
        foreground=color,
        wraplength=745,
    )
    w.pack(anchor="e" if LANGUAGE == "ar" else "w", pady=7)
    return w


def box(p, height=6, edit=False):
    w = tk.Text(
        p,
        height=height,
        width=50,
        wrap="word",
        padx=14,
        pady=12,
        font=("Consolas", 11),
        bg="#11251e" if edit else "#091310",
        fg="#f0f5fc",
        insertbackground=MINT,
        relief="flat",
        state="normal" if edit else "disabled",
    )
    w.pack(fill="both", expand=not edit, pady=8)
    return w


def put(w, text):
    if w.get("1.0", "end-1c") == text:
        return
    w.configure(state="normal")
    w.delete("1.0", "end")
    w.insert("1.0", text)
    w.configure(state="disabled")


def viewport(parent):
    """Provide scrollbars only when the content would otherwise be clipped."""
    canvas = tk.Canvas(parent, width=1, height=1, background="#070e0c", highlightthickness=0)
    v = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
    h = ttk.Scrollbar(parent, orient="horizontal", command=canvas.xview)
    parent.columnconfigure(0, weight=1)
    parent.rowconfigure(0, weight=1)
    canvas.grid(row=0, column=0, sticky="nsew")
    v.grid(row=0, column=1, sticky="ns")
    h.grid(row=1, column=0, sticky="ew")
    canvas.configure(yscrollcommand=v.set, xscrollcommand=h.set)
    body = ttk.Frame(canvas)
    item = canvas.create_window(0, 0, window=body, anchor="nw")

    def resize(*_):
        width, height = body.winfo_reqwidth(), body.winfo_reqheight()
        w, hgt = parent.winfo_width(), parent.winfo_height()
        if w < 2 or hgt < 2:
            return
        horizontal = width > w
        vertical = height > hgt - (h.winfo_reqheight() if horizontal else 0)
        horizontal = width > w - (v.winfo_reqwidth() if vertical else 0)
        if horizontal:
            h.grid()
        else:
            h.grid_remove()
        if vertical:
            v.grid()
        else:
            v.grid_remove()
        canvas.itemconfigure(
            item,
            width=max(width, w - (v.winfo_reqwidth() if vertical else 0)),
            height=max(height, hgt - (h.winfo_reqheight() if horizontal else 0)),
        )
        canvas.configure(scrollregion=canvas.bbox("all"))

    for widget in (body, parent):
        widget.bind("<Configure>", resize, add="+")

    def scroll(e):
        if str(e.widget).startswith(str(body) + ".") and not isinstance(
            e.widget, (ttk.Treeview, ttk.Combobox, tk.Text)
        ):
            canvas.yview_scroll(-1 if e.delta > 0 or e.num == 4 else 1, "units")

    for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        parent.winfo_toplevel().bind(event, scroll, add="+")
    return body


class Navigation:
    def __init__(self, app, home):
        self.app = app
        self.book = app.tabs
        self.cfg = link.prefs()
        self.stack = []
        self.pages = {
            "overview": home,
            "settings.devices": app.settings,
            "settings.mining": app.profiles,
        }
        self.details = {}
        self.ssh_built = False
        self.keys = list(link.ROUTES)
        self.buttons = {}
        self.side = ttk.Frame(app.shell, padding=(15, 0, 5, 0))
        self.back = ttk.Button(self.side, text=tr("←   Back"), command=self.prev)
        self.back.pack(fill="x", pady=(0, 7))
        style = ttk.Style()
        style.configure(
            "Nav.TButton",
            anchor="e" if LANGUAGE == "ar" else "w",
            foreground=DIM,
            background="#070e0c",
            padding=(13, 4),
        )
        style.configure("Active.Nav.TButton", foreground=MINT, background="#163b3c")
        style.map("Nav.TButton", background=[("active", "#183b2a")])
        for k, name in link.ROUTES.items():
            if k == "settings.general":
                label(self.side, tr("   SETTINGS"), MINT)
            if k == "settings.mining":
                label(self.side, "   MINING FLEET", MINT)
            w = ttk.Button(
                self.side,
                text=name,
                style="Nav.TButton",
                command=lambda key=k: self.open(key),
            )
            self.buttons[k] = w
            w.pack(fill="x", pady=1)
            if k not in self.pages:
                page = ttk.Frame(self.book, padding=(22, 12))
                self.book.add(page, text=name)
                self.pages[k] = page
                ttk.Label(page, text=name, font=("Segoe UI", 19, "bold")).pack(
                    anchor="e" if LANGUAGE == "ar" else "w", pady=(0, 10)
                )
                self.build(k, page)
        self.canvas = tk.Canvas(
            self.side, width=185, height=36, background="#070e0c", highlightthickness=0
        )
        self.canvas.pack(fill="both", expand=True, pady=8)
        self.compact = ttk.Frame(app.shell)
        ttk.Button(self.compact, text=tr("←  Back"), command=self.prev).pack(
            side="left", padx=10
        )
        self.combo = ttk.Combobox(
            self.compact,
            state="readonly",
            width=40,
            values=[
                (
                    "Mining Fleet  /  "
                    if k.removeprefix("settings.") in link.APP_SETTINGS
                    else tr("Settings  /  ")
                    if k.startswith("settings.")
                    else ""
                )
                + n
                for k, n in link.ROUTES.items()
            ],
        )
        self.combo.pack(side="left")
        self.combo.bind(
            "<<ComboboxSelected>>", lambda _: self.open(self.keys[self.combo.current()])
        )
        self.small = None
        self.apply()
        app.shell.bind("<Configure>", self.resize)
        app.root.bind("<Alt-Left>", self.prev)
        app.root.bind("<Escape>", self.prev)
        app.root.bind("<F1>", lambda _: self.open("help"))
        self.book.bind("<<NotebookTabChanged>>", self.changed)
        start = self.cfg.get("start_view")
        self.open(start if start in self.keys else "overview")
        self.changed()
        self.frame = 0
        app.root.after(300, self.pulse)

    def resize(self, e):
        small = (
            e.width < (1260 if self.cfg["large"] else 1150)
            or e.height
            < self.back.winfo_reqheight()
            + sum(b.winfo_reqheight() + 2 for b in self.buttons.values())
            + 93
        )
        if small == self.small:
            return
        self.small = small
        self.side.pack_forget()
        self.compact.pack_forget()
        if small:
            self.compact.pack(before=self.book, fill="x", padx=12, pady=(0, 6))
        else:
            self.side.pack(
                before=self.book, side="right" if LANGUAGE == "ar" else "left", fill="y"
            )

    def open(self, key):
        if self.app.dialog.active is not None:
            return
        if key in self.details:
            self.book.select(self.details[key][0])
        else:
            self.book.select(self.pages[key])
            if key == "settings.interfaces":
                import runtime314

                info = runtime314.shared_setup()
                self.shared_status.configure(
                    text=f"SharedSetup v3 · base · {info['approval']} · verified={info['verified']}"
                )
            if key in ("settings.devices", "settings.mining"):
                panel = self.pages[key]
                if not panel.generation:
                    panel.select(panel.host)
            if key == "settings.ssh" and not self.ssh_built:
                self.ssh_built = True
                self.app.registration_form(self.pages[key])
        self.changed()

    def detail(self, key, title, parent="settings.devices", scroll=False):
        # Nested settings live inside the same notebook. Keep the calling view mounted.
        if key in self.details:
            self.details.pop(key)[0].destroy()
            self.stack = [k for k in self.stack if k != key]
        page = ttk.Frame(self.book, padding=(18, 4))
        self.details[key] = (page, title, parent)
        self.book.add(page, text=title)
        bar = ttk.Frame(page)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Button(bar, text=tr("←  Back"), command=self.prev).pack(side="left")
        ttk.Label(bar, text=title, foreground=MINT).pack(side="left", padx=16)
        if scroll:
            canvas = tk.Canvas(page, background="#070e0c", highlightthickness=0)
            sb = ttk.Scrollbar(page, command=canvas.yview)
            canvas.configure(yscrollcommand=sb.set)
            sb.pack(side="right", fill="y")
            canvas.pack(fill="both", expand=True)
            body = ttk.Frame(canvas)
            idx = canvas.create_window(0, 0, window=body, anchor="nw")
            canvas.bind("<Configure>", lambda e: canvas.itemconfigure(idx, width=e.width))
            body.bind(
                "<Configure>",
                lambda e: canvas.configure(scrollregion=canvas.bbox("all")),
            )
        else:
            body = ttk.Frame(page)
            body.pack(fill="both", expand=True)
        self.open(key)
        return body

    def changed(self, *_):
        key = next(
            (k for k, w in self.pages.items() if str(w) == self.book.select()),
            "overview",
        )
        key = next(
            (k for k, (page, _, _) in self.details.items() if str(page) == self.book.select()),
            key,
        )
        if not self.stack or key != self.stack[-1]:
            self.stack.append(key)
            self.stack = self.stack[-100:]
        for ident in list(self.details):
            if ident not in self.stack:
                self.details.pop(ident)[0].destroy()
        if key in self.details:
            _, title, key = self.details[key]
        else:
            title = link.ROUTES[key]
        self.combo.current(self.keys.index(key))
        self.app.trail.configure(text="   /   " + title)
        self.app.root.title("Mining Fleet   /   " + title)
        for k, b in self.buttons.items():
            b.configure(style="Active.Nav.TButton" if key == k else "Nav.TButton")
        self.back.configure(state="normal" if len(self.stack) > 1 else "disabled")
        self.snapshot()

    def prev(self, *_):
        if self.app.dialog.cancel():
            return "break"
        if len(self.stack) > 1:
            self.stack.pop()
            self.open(self.stack[-1])
        return "break"

    def snapshot(self):
        if self.stack[-1] == "history":
            host = self.app.selected() if self.only_selected.get() else None
            version = (self.app.journal.version, host)
            if version != self.history_version:
                put(self.history, self.app.journal.text(host))
                self.history_version = version
        elif self.stack[-1] == "jobs":
            put(
                self.jobs,
                "\n".join(tr("In progress   /   ") + s for s in sorted(self.app.busy))
                or tr("No management tasks in progress."),
            )

    def pulse(self):
        self.snapshot()
        c = self.canvas
        if (
            self.cfg["matrix"]
            and not self.cfg["reduce"]
            and not self.cfg["high"]
            and c.winfo_viewable()
            and not self.app.busy
        ):
            self.frame += 1
            c.delete("all")
            for x in range(12):
                for j, color in enumerate(("#244437", "#183b2a", "#11251e")):
                    y = (self.frame * 4 + x * x * 7) % (c.winfo_height() + 64) - j * 15
                    c.create_text(
                        x * 16 + 8,
                        y,
                        text="01"[(x + self.frame // 4 + j) % 2],
                        fill=color,
                        font=("Consolas", 10),
                    )
        else:
            c.delete("all")
        self.app.root.after(320 if c.winfo_viewable() else 900, self.pulse)

    def apply(self):
        high = self.cfg["high"]
        style = ttk.Style()
        style.configure("TButton", borderwidth=2 if high else 0)
        style.configure("Nav.TButton", foreground="#ffffff" if high else DIM)
        style.configure(
            "Active.Nav.TButton",
            background="#005447" if high else "#163b3c",
            foreground="white" if high else MINT,
        )
        style.configure(
            "Treeview",
            fieldbackground="#000000" if high else "#091310",
            foreground="white" if high else "#f0f5fc",
        )
        style.configure(
            ".",
            background="black" if high else "#070e0c",
            foreground="white" if high else "#f0f5fc",
            font=("Segoe UI", 12 if self.cfg["large"] else 10),
        )
        for w in (
            self.ai_input,
            self.ai_output,
            self.jobs,
            self.history,
            self.help_text,
            self.report,
            self.update,
        ):
            w.configure(
                bg="black" if high else ("#11251e" if w == self.ai_input else "#091310"),
                fg="white" if high else "#f0f5fc",
                font=("Consolas", 13 if self.cfg["large"] else 11),
            )

    def toggle(self, p, k, name):
        v = tk.BooleanVar(value=self.cfg[k])

        def save():
            try:
                self.cfg = link.save_pref(k, v.get())
            except (OSError, ValueError) as e:
                v.set(not v.get())
                self.cfg[k] = v.get()
                self.app.dialog.showerror(tr("Could not save"), str(e), parent=self.app.root)
            self.apply()

        ttk.Checkbutton(p, text=name, variable=v, command=save).pack(anchor="w", pady=8)

    def actions(self, p, output, items):
        row = ttk.Frame(p)
        row.pack(fill="x", before=output, pady=6)

        def run(fn):
            for w in row.winfo_children():
                if isinstance(w, ttk.Button):
                    w.state(["disabled"])
            put(output, tr("Checking …"))

            def done(value, err):
                for w in row.winfo_children():
                    if isinstance(w, ttk.Button):
                        w.state(["!disabled"])
                put(
                    output,
                    err
                    or (
                        value
                        if isinstance(value, str)
                        else json.dumps(value, indent=2, ensure_ascii=False)
                    ),
                )

            text = (
                self.ai_input.get("1.0", "end-1c")
                if output is getattr(self, "ai_output", None)
                else ""
            )
            self.app.async_call(done, lambda: fn(text))

        for title, fn in items:
            ttk.Button(row, text=title, command=lambda f=fn: run(f)).pack(
                side="left", padx=(0, 8)
            )

    def build(self, k, p):
        if k == "jobs":
            label(
                p,
                tr("Management tasks by computer. See Overview for active miners."),
            )
            self.jobs = box(p)
        elif k == "history":
            label(p, tr("Messages from this window since startup."))
            self.only_selected = tk.BooleanVar(p, False)
            self.history_version = None
            ttk.Checkbutton(
                p,
                text=tr("Selected computer only"),
                variable=self.only_selected,
                command=self.snapshot,
            ).pack(anchor="w")
            self.history = box(p)
        elif k == "diagnostics":
            label(
                p,
                tr(
                    "Active miner counts are unknown when status is stale. The connection test only checks local status."
                ),
            )
            self.report = box(p)
            self.actions(
                p,
                self.report,
                [
                    (tr("Miner status"), lambda _: link.Session().run("fleet-status", {})),
                    (tr("Check AI Suite"), lambda _: link.health()),
                ],
            )
        elif k == "help":
            label(
                p,
                tr(
                    "Alt + ← goes back. F1 opens help. Mining profiles contains workers, pools and resource settings. Devices & startup contains drivers and GPU tools. Stop until resumed stays in effect after reboot."
                ),
            )
            label(p, tr("Find commands   /   MiningFleet.exe --cli commands"), MINT)
            term = tk.StringVar()
            ttk.Entry(p, textvariable=term).pack(fill="x")
            self.help_text = box(p)

            def search(*_):
                put(
                    self.help_text,
                    "\n".join(
                        s
                        for name, label_ in link.COMMANDS.items()
                        if term.get().lower() in (s := f"{name:28} {label_}").lower()
                    )
                    or tr("No results"),
                )

            term.trace_add("write", search)
            search()
        elif k == "settings.general":
            label(p, tr("Language"), MINT)
            from i18n import LANGUAGES

            codes = list(LANGUAGES)
            self.language_combo = ttk.Combobox(
                p, values=list(LANGUAGES.values()), width=36, state="readonly"
            )
            self.language_combo.current(codes.index(LANGUAGE))
            self.language_combo.pack(anchor="e" if LANGUAGE == "ar" else "w", pady=6)
            note = label(p, tr("Restart the app to apply the language."))

            def set_language(event):
                try:
                    self.cfg = link.save_pref("language", codes[self.language_combo.current()])
                    note.configure(foreground=MINT)
                except (OSError, ValueError) as exc:
                    self.language_combo.current(codes.index(LANGUAGE))
                    self.app.dialog.showerror(tr("Could not save"), str(exc))

            self.language_combo.bind("<<ComboboxSelected>>", set_language)
            label(p, tr("Start view"), MINT)
            options = list(link.ROUTES)
            self.start_combo = ttk.Combobox(
                p, values=list(link.ROUTES.values()), width=36, state="readonly"
            )
            self.start_combo.pack(anchor="e" if LANGUAGE == "ar" else "w", pady=6)
            start = self.cfg.get("start_view")
            self.start_combo.current(options.index(start) if start in options else 0)

            def change(_):
                try:
                    self.cfg = link.save_pref("start_view", options[self.start_combo.current()])
                except (OSError, ValueError) as exc:
                    self.start_combo.current(
                        options.index(self.cfg["start_view"])
                        if self.cfg.get("start_view") in options
                        else 0
                    )
                    self.app.dialog.showerror(tr("Start view"), str(exc))

            self.start_combo.bind("<<ComboboxSelected>>", change)
            label(
                p,
                tr(
                    "This view opens on this computer only. It does not start mining or change device profiles."
                ),
            )
            row = ttk.Frame(p)
            row.pack(anchor="e" if LANGUAGE == "ar" else "w", pady=14)
            for key, name in link.APP_SETTINGS.items():
                ttk.Button(
                    row,
                    text=name,
                    command=lambda item=key: self.open("settings." + item),
                ).pack(side="left", padx=(0, 8))
        elif k == "settings.presentation":
            self.toggle(p, "matrix", tr("Matrix animation in the sidebar"))
            label(
                p,
                tr("The animation pauses while minimized or during management tasks."),
            )
        elif k == "settings.accessibility":
            self.toggle(p, "reduce", tr("Reduce motion"))
            self.toggle(p, "high", tr("High contrast"))
            self.toggle(p, "large", tr("Larger text for controls and text fields"))
        elif k == "settings.ai":
            self.toggle(p, "ai", tr("Allow model requests to local AI Suite"))
            label(
                p,
                tr(
                    "Only your input goes to the local service. Do not paste keys or wallet data. Answers are for display only."
                ),
            )
            self.ai_input = box(p, 5, True)
            self.ai_output = box(p)
            self.actions(
                p,
                self.ai_output,
                [
                    (tr("Models"), lambda _: link.model("model-list")),
                    (tr("Ask"), lambda t: link.model("model-answer", t)),
                    (tr("Summarize"), lambda t: link.model("model-summary", t)),
                ],
            )
        elif k == "settings.interfaces":
            label(
                p,
                tr(
                    "MCP uses standard input and output. It opens no network port and cannot control miners or drivers."
                ),
            )
            self.shared_status = label(p, "", MINT)
            label(p, "MiningFleet.exe --cli mcp", MINT)
            self.toggle(
                p,
                "mcp_ai",
                tr("Allow AI via MCP (also requires local AI access)"),
            )
            self.toggle(p, "release", tr("Allow GitHub update checks via MCP"))
        elif k == "settings.privacy":
            label(
                p,
                tr(
                    "These settings apply only to this computer. The overview queries saved SSH targets. AI does not automatically receive logs. The local AI service determines how requests are handled."
                ),
            )
            label(
                p,
                tr(
                    "Online version checks contact GitHub. The offline updater requires no network."
                ),
            )
        elif k == "settings.update":
            label(
                p,
                tr("Mining Fleet {v1}   /   Windows x64   /   Planned source  {v3}").format(
                    v1=link.VERSION, v3=link.REPO
                ),
                MINT,
            )
            label(
                p,
                tr(link.update_info()["reason"])
                + tr(" Manage miner updates separately in Overview."),
            )
            self.update = box(p)
            self.actions(
                p,
                self.update,
                [(tr("Check for updates"), lambda _: link.check_release())],
            )
            ttk.Button(p, text=tr("Install update"), state="disabled").pack(anchor="w")
        elif k == "settings.about":
            label(p, "Mining Fleet Suite   /   " + link.VERSION, MINT)
            label(
                p,
                tr(
                    "Preview for Windows and Linux. Suite integration 2.1 connects local diagnostics, AI and help. Manage mining and devices from Overview."
                ),
            )


class InlineDialog:
    """A focused confirmation inside the app. Never let Enter approve by default."""

    def __init__(self, root):
        self.root = root
        self.active = None

    def cancel(self):
        if self.active is not None:
            self.active.set("cancel")
            return True
        return False

    def show(self, title, message, buttons, initial=None):
        if self.active is not None:
            return None
        value = self.active = tk.StringVar(master=self.root, value="")
        pane = ttk.Frame(self.root, padding=(38, 24))
        pane.place(x=0, y=0, relwidth=1, relheight=1)
        pane.lift()
        before = self.root.focus_get()
        ttk.Label(pane, text=title, font=("Segoe UI", 18, "bold"), foreground=MINT).pack(
            anchor="w", pady=(8, 18)
        )
        row = ttk.Frame(pane)
        row.pack(side="bottom", fill="x", pady=12)
        cancel = ttk.Button(
            row, text=tr("Cancel") if buttons else tr("Back"), command=self.cancel
        )
        cancel.pack(side="left", padx=(0, 12))
        for key, caption in buttons:
            ttk.Button(row, text=caption, command=lambda k=key: value.set(k)).pack(
                side="left", padx=4
            )
        entry = None
        if initial is not None:
            entry = ttk.Entry(pane)
            entry.insert(0, initial)
            entry.pack(side="bottom", fill="x", pady=12)
        bar = ttk.Scrollbar(pane)
        bar.pack(side="right", fill="y")
        body = box(pane)
        body.configure(yscrollcommand=bar.set)
        bar.configure(command=body.yview)
        put(body, message)
        pane.grab_set()
        (cancel if entry is None else entry).focus_set()
        try:
            pane.wait_variable(value)
            if value.get() == "cancel":
                return None
            return entry.get() if entry is not None else value.get() == "yes"
        finally:
            self.active = None
            pane.grab_release()
            pane.destroy()
            if before and before.winfo_exists():
                before.focus_set()

    def showinfo(self, title, message, parent=None):
        return self.show(title, message, [])

    showerror = showinfo

    def askyesno(self, title, message, parent=None):
        return bool(self.show(title, message, [("yes", tr("Confirm"))]))

    def askyesnocancel(self, title, message, parent=None):
        return self.show(title, message, [("yes", tr("Yes, restart")), ("no", tr("No, later"))])

    def askstring(self, title, message, initialvalue=""):
        return self.show(title, message, [("yes", tr("Start test"))], initialvalue)
