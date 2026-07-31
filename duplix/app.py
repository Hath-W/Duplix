from __future__ import annotations

import mimetypes
import os
import queue
import subprocess
import sys
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from threading import Event, Thread
from tkinter import filedialog, messagebox, ttk

from .recycle import RecycleResult, recycle_selected
from .scanner import (
    DuplicateGroup,
    DuplicateScanner,
    FileRecord,
    FileSide,
    ScanCancelled,
    ScanIssue,
    ScanProgress,
    ScanResult,
)


BACKGROUND = "#eef1ee"
SURFACE = "#ffffff"
INK = "#17231d"
MUTED = "#66736c"
BORDER = "#d4dbd6"
BRAND = "#163f33"
BRAND_LIGHT = "#dceae3"
ACCENT = "#d95d43"
ACCENT_DARK = "#b84631"
DANGER_LIGHT = "#fbe9e5"

TEXT_EXTENSIONS = {
    ".bat",
    ".cfg",
    ".cmd",
    ".conf",
    ".css",
    ".csv",
    ".html",
    ".ini",
    ".js",
    ".json",
    ".log",
    ".md",
    ".py",
    ".toml",
    ".ts",
    ".txt",
    ".xml",
    ".yaml",
    ".yml",
}
TK_IMAGE_EXTENSIONS = {".gif", ".pgm", ".png", ".ppm"}


def format_bytes(size: int) -> str:
    value = float(size)
    units = ("B", "KB", "MB", "GB", "TB", "PB")
    for unit in units:
        if value < 1024 or unit == units[-1]:
            if unit == "B":
                return f"{int(value)} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


class DuplixApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Duplix")
        self.geometry("1180x760")
        self.minsize(920, 700)
        self.configure(background=BACKGROUND)

        self._scanner = DuplicateScanner()
        self._work_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._worker: Thread | None = None
        self._cancel_event: Event | None = None
        self._busy_kind: str | None = None
        self._progress_running = False
        self._result: ScanResult | None = None
        self._groups: tuple[DuplicateGroup, ...] = ()
        self._issues: tuple[ScanIssue, ...] = ()
        self._selected_paths: set[Path] = set()
        self._item_records: dict[str, FileRecord] = {}
        self._item_groups: dict[str, DuplicateGroup] = {}
        self._path_items: dict[Path, str] = {}
        self._group_items: dict[DuplicateGroup, str] = {}
        self._preview_record: FileRecord | None = None
        self._preview_image: tk.PhotoImage | None = None

        self.mode = tk.StringVar(value="single")
        self.folder_a = tk.StringVar()
        self.folder_b = tk.StringVar()
        self.status = tk.StringVar(value="Ready")
        self.groups_stat = tk.StringVar(value="0")
        self.files_stat = tk.StringVar(value="0")
        self.recoverable_stat = tk.StringVar(value="0 B")
        self.selected_stat = tk.StringVar(value="0 B")

        self._configure_styles()
        self._build_interface()
        self._on_mode_changed(clear_results=False)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Control-r>", lambda event: self._start_scan())
        self.bind("<Escape>", lambda event: self._cancel_scan())

    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        if "clam" in style.theme_names():
            style.theme_use("clam")

        style.configure(
            ".",
            background=BACKGROUND,
            foreground=INK,
            font=("Segoe UI Variable", 10),
        )
        style.configure("Surface.TFrame", background=SURFACE)
        style.configure("Surface.TLabel", background=SURFACE, foreground=INK)
        style.configure(
            "Muted.Surface.TLabel", background=SURFACE, foreground=MUTED
        )
        style.configure(
            "Section.Surface.TLabel",
            background=SURFACE,
            foreground=INK,
            font=("Bahnschrift", 13),
        )
        style.configure(
            "TButton",
            padding=(12, 8),
            borderwidth=1,
            relief="flat",
            background=SURFACE,
            foreground=INK,
        )
        style.map(
            "TButton",
            background=[("active", "#e4e9e5"), ("disabled", "#edf0ed")],
            foreground=[("disabled", "#9ba49e")],
        )
        style.configure(
            "Accent.TButton",
            background=ACCENT,
            foreground="#ffffff",
            bordercolor=ACCENT,
            font=("Segoe UI Variable", 10, "bold"),
        )
        style.map(
            "Accent.TButton",
            background=[("active", ACCENT_DARK), ("disabled", "#d8a79b")],
            foreground=[("disabled", "#f7ece9")],
        )
        style.configure(
            "Mode.Toolbutton",
            background="#e8ece9",
            foreground=MUTED,
            padding=(14, 7),
            borderwidth=0,
        )
        style.map(
            "Mode.Toolbutton",
            background=[("selected", BRAND), ("active", BRAND_LIGHT)],
            foreground=[("selected", "#ffffff"), ("active", INK)],
        )
        style.configure(
            "Treeview",
            background=SURFACE,
            fieldbackground=SURFACE,
            foreground=INK,
            borderwidth=0,
            rowheight=30,
            font=("Segoe UI Variable", 9),
        )
        style.configure(
            "Treeview.Heading",
            background="#e8ece9",
            foreground=INK,
            borderwidth=0,
            padding=(8, 8),
            font=("Segoe UI Variable", 9, "bold"),
        )
        style.map(
            "Treeview",
            background=[("selected", BRAND_LIGHT)],
            foreground=[("selected", INK)],
        )
        style.configure(
            "Horizontal.TProgressbar",
            troughcolor="#e2e7e3",
            background=BRAND,
            borderwidth=0,
        )
        style.configure("TEntry", padding=(8, 7), fieldbackground="#fbfcfb")

    def _build_interface(self) -> None:
        self._build_header()
        self._build_source_panel()
        self._build_summary_strip()
        self._build_status_bar()
        self._build_workspace()

    def _build_header(self) -> None:
        header = tk.Frame(self, background=BRAND, height=72)
        header.pack(fill="x")
        header.pack_propagate(False)

        brand_block = tk.Frame(header, background=BRAND)
        brand_block.pack(side="left", padx=26, pady=12)
        tk.Label(
            brand_block,
            text="DUPLIX",
            background=BRAND,
            foreground="#ffffff",
            font=("Bahnschrift", 20, "bold"),
        ).pack(anchor="w")
        tk.Label(
            brand_block,
            text="Duplicate file cleaner",
            background=BRAND,
            foreground="#bcd2c8",
            font=("Segoe UI Variable", 9),
        ).pack(anchor="w")

        tk.Label(
            header,
            text="CONTENT VERIFIED WITH SHA-256",
            background=BRAND,
            foreground="#bcd2c8",
            font=("Bahnschrift", 9),
        ).pack(side="right", padx=26)

    def _build_source_panel(self) -> None:
        panel = tk.Frame(
            self,
            background=SURFACE,
            highlightbackground=BORDER,
            highlightthickness=1,
        )
        panel.pack(fill="x", padx=18, pady=(16, 0))
        panel.columnconfigure(1, weight=1)

        ttk.Label(
            panel, text="Scan source", style="Section.Surface.TLabel"
        ).grid(row=0, column=0, padx=(16, 12), pady=(13, 10), sticky="w")

        mode_bar = ttk.Frame(panel, style="Surface.TFrame")
        mode_bar.grid(
            row=0, column=1, columnspan=3, padx=(0, 16), pady=(10, 7), sticky="e"
        )
        self.single_mode_button = ttk.Radiobutton(
            mode_bar,
            text="One folder",
            variable=self.mode,
            value="single",
            command=self._on_mode_changed,
            style="Mode.Toolbutton",
        )
        self.single_mode_button.pack(side="left")
        self.compare_mode_button = ttk.Radiobutton(
            mode_bar,
            text="Compare folders",
            variable=self.mode,
            value="compare",
            command=self._on_mode_changed,
            style="Mode.Toolbutton",
        )
        self.compare_mode_button.pack(side="left", padx=(4, 0))

        self.folder_a_label = ttk.Label(
            panel, text="Folder", style="Muted.Surface.TLabel"
        )
        self.folder_a_label.grid(row=1, column=0, padx=(16, 12), pady=6, sticky="w")
        self.folder_a_entry = ttk.Entry(panel, textvariable=self.folder_a)
        self.folder_a_entry.grid(row=1, column=1, padx=(0, 8), pady=6, sticky="ew")
        self.folder_a_browse = ttk.Button(
            panel, text="Browse", command=lambda: self._browse_folder(self.folder_a)
        )
        self.folder_a_browse.grid(row=1, column=2, padx=(0, 8), pady=6)

        self.folder_b_label = ttk.Label(
            panel, text="Folder B", style="Muted.Surface.TLabel"
        )
        self.folder_b_label.grid(row=2, column=0, padx=(16, 12), pady=6, sticky="w")
        self.folder_b_entry = ttk.Entry(panel, textvariable=self.folder_b)
        self.folder_b_entry.grid(row=2, column=1, padx=(0, 8), pady=6, sticky="ew")
        self.folder_b_browse = ttk.Button(
            panel, text="Browse", command=lambda: self._browse_folder(self.folder_b)
        )
        self.folder_b_browse.grid(row=2, column=2, padx=(0, 8), pady=6)
        self.swap_button = ttk.Button(panel, text="Swap", command=self._swap_folders)
        self.swap_button.grid(row=2, column=3, padx=(0, 16), pady=6)

        action_row = ttk.Frame(panel, style="Surface.TFrame")
        action_row.grid(
            row=3,
            column=0,
            columnspan=4,
            padx=16,
            pady=(8, 14),
            sticky="ew",
        )
        action_row.columnconfigure(0, weight=1)
        self.progress_bar = ttk.Progressbar(action_row, mode="indeterminate")
        self.progress_bar.grid(row=0, column=0, padx=(0, 12), sticky="ew")
        self.cancel_button = ttk.Button(
            action_row, text="Cancel", command=self._cancel_scan
        )
        self.cancel_button.grid(row=0, column=1, padx=(0, 8))
        self.cancel_button.state(["disabled"])
        self.scan_button = ttk.Button(
            action_row,
            text="Scan for duplicates",
            command=self._start_scan,
            style="Accent.TButton",
        )
        self.scan_button.grid(row=0, column=2)

        self._scan_controls = (
            self.single_mode_button,
            self.compare_mode_button,
            self.folder_a_entry,
            self.folder_a_browse,
            self.folder_b_entry,
            self.folder_b_browse,
            self.swap_button,
        )

    def _build_summary_strip(self) -> None:
        summary = tk.Frame(self, background=BACKGROUND)
        summary.pack(fill="x", padx=18, pady=10)
        summary.columnconfigure((0, 1, 2, 3), weight=1, uniform="summary")

        stats = (
            ("GROUPS", self.groups_stat),
            ("MATCHING FILES", self.files_stat),
            ("RECOVERABLE", self.recoverable_stat),
            ("SELECTED", self.selected_stat),
        )
        for column, (label, variable) in enumerate(stats):
            block = tk.Frame(summary, background=BACKGROUND)
            block.grid(row=0, column=column, sticky="ew", padx=(0, 18))
            tk.Label(
                block,
                text=label,
                background=BACKGROUND,
                foreground=MUTED,
                font=("Bahnschrift", 8),
            ).pack(anchor="w")
            tk.Label(
                block,
                textvariable=variable,
                background=BACKGROUND,
                foreground=INK,
                font=("Bahnschrift", 15),
            ).pack(anchor="w")

    def _build_workspace(self) -> None:
        workspace = ttk.Panedwindow(self, orient=tk.HORIZONTAL)
        workspace.pack(fill="both", expand=True, padx=18, pady=(0, 10))

        results_panel = tk.Frame(
            workspace,
            background=SURFACE,
            highlightbackground=BORDER,
            highlightthickness=1,
        )
        preview_panel = tk.Frame(
            workspace,
            background=SURFACE,
            highlightbackground=BORDER,
            highlightthickness=1,
            width=330,
        )
        workspace.add(results_panel, weight=3)
        workspace.add(preview_panel, weight=1)
        self._build_results_panel(results_panel)
        self._build_preview_panel(preview_panel)

    def _build_results_panel(self, panel: tk.Frame) -> None:
        toolbar = ttk.Frame(panel, style="Surface.TFrame")
        toolbar.pack(fill="x", padx=14, pady=(12, 10))
        ttk.Label(
            toolbar, text="Duplicate groups", style="Section.Surface.TLabel"
        ).pack(side="left")
        self.clear_selection_button = ttk.Button(
            toolbar, text="Clear", command=self._clear_deletion_selection
        )
        self.clear_selection_button.pack(side="right")
        self.suggested_button = ttk.Button(
            toolbar, text="Select suggested", command=self._select_suggested
        )
        self.suggested_button.pack(side="right", padx=(0, 7))

        footer = ttk.Frame(panel, style="Surface.TFrame")
        footer.pack(fill="x", side="bottom", padx=14, pady=12)
        self.recycle_button = ttk.Button(
            footer,
            text="Recycle selected",
            command=self._recycle_selected,
            style="Accent.TButton",
        )
        self.recycle_button.pack(side="right")
        self.recycle_button.state(["disabled"])

        tree_area = ttk.Frame(panel, style="Surface.TFrame")
        tree_area.pack(fill="both", expand=True, padx=1)
        tree_area.rowconfigure(0, weight=1)
        tree_area.columnconfigure(0, weight=1)
        self.results_tree = ttk.Treeview(
            tree_area,
            columns=("decision", "folder", "size", "modified"),
            selectmode="browse",
        )
        self.results_tree.heading("#0", text="Name", anchor="w")
        self.results_tree.heading("decision", text="Decision", anchor="w")
        self.results_tree.heading("folder", text="Folder", anchor="w")
        self.results_tree.heading("size", text="Size", anchor="e")
        self.results_tree.heading("modified", text="Modified", anchor="w")
        self.results_tree.column("#0", width=220, minwidth=150)
        self.results_tree.column("decision", width=86, minwidth=80, stretch=False)
        self.results_tree.column("folder", width=280, minwidth=140)
        self.results_tree.column("size", width=88, minwidth=72, stretch=False, anchor="e")
        self.results_tree.column(
            "modified", width=126, minwidth=110, stretch=False
        )
        self.results_tree.grid(row=0, column=0, sticky="nsew")
        vertical_scroll = ttk.Scrollbar(
            tree_area, orient="vertical", command=self.results_tree.yview
        )
        vertical_scroll.grid(row=0, column=1, sticky="ns")
        horizontal_scroll = ttk.Scrollbar(
            tree_area, orient="horizontal", command=self.results_tree.xview
        )
        horizontal_scroll.grid(row=1, column=0, sticky="ew")
        self.results_tree.configure(
            yscrollcommand=vertical_scroll.set,
            xscrollcommand=horizontal_scroll.set,
        )
        self.results_tree.tag_configure(
            "group", background="#f0f3f1", foreground=INK, font=("Bahnschrift", 9)
        )
        self.results_tree.tag_configure("delete", foreground=ACCENT_DARK)
        self.results_tree.tag_configure("protected", foreground=MUTED)
        self.results_tree.bind("<<TreeviewSelect>>", self._on_tree_selection)
        self.results_tree.bind("<Button-1>", self._on_tree_click, add=True)
        self.results_tree.bind("<Double-1>", self._on_tree_double_click)
        self.results_tree.bind("<space>", self._on_tree_space)

    def _build_preview_panel(self, panel: tk.Frame) -> None:
        header = ttk.Frame(panel, style="Surface.TFrame")
        header.pack(fill="x", padx=16, pady=(13, 8))
        ttk.Label(header, text="Preview", style="Section.Surface.TLabel").pack(
            anchor="w"
        )
        self.preview_title = ttk.Label(
            header,
            text="No file selected",
            style="Surface.TLabel",
            font=("Bahnschrift", 12),
            wraplength=300,
        )
        self.preview_title.pack(anchor="w", pady=(10, 2))
        self.preview_kind = ttk.Label(
            header, text="", style="Muted.Surface.TLabel"
        )
        self.preview_kind.pack(anchor="w")

        actions = ttk.Frame(panel, style="Surface.TFrame")
        actions.pack(fill="x", side="bottom", padx=16, pady=(4, 15))
        self.open_button = ttk.Button(
            actions, text="Open file", command=self._open_preview_file
        )
        self.open_button.pack(side="left")
        self.reveal_button = ttk.Button(
            actions, text="Show in folder", command=self._reveal_preview_file
        )
        self.reveal_button.pack(side="left", padx=(7, 0))
        self.open_button.state(["disabled"])
        self.reveal_button.state(["disabled"])

        details = ttk.Frame(panel, style="Surface.TFrame")
        details.pack(fill="x", side="bottom", padx=16, pady=(5, 8))
        details.columnconfigure(1, weight=1)
        self.preview_size = self._detail_row(details, 0, "Size")
        self.preview_modified = self._detail_row(details, 1, "Modified")
        self.preview_location = self._detail_row(details, 2, "Location")
        self.preview_digest = self._detail_row(details, 3, "SHA-256")

        content = tk.Frame(panel, background="#f4f6f4", height=150)
        content.pack(fill="both", expand=True, padx=16, pady=6)
        content.pack_propagate(False)
        self.preview_image_label = tk.Label(content, background="#f4f6f4")
        self.preview_text = tk.Text(
            content,
            background="#f4f6f4",
            foreground=INK,
            borderwidth=0,
            highlightthickness=0,
            wrap="word",
            height=8,
            padx=12,
            pady=12,
            font=("Cascadia Mono", 9),
            cursor="arrow",
        )
        self.preview_text.configure(state="disabled")
        self.preview_text.pack(fill="both", expand=True)

    @staticmethod
    def _detail_row(parent: ttk.Frame, row: int, label: str) -> ttk.Label:
        ttk.Label(
            parent, text=label, style="Muted.Surface.TLabel", width=10
        ).grid(row=row, column=0, sticky="nw", pady=2)
        value = ttk.Label(
            parent,
            text="-",
            style="Surface.TLabel",
            wraplength=230,
            justify="left",
        )
        value.grid(row=row, column=1, sticky="nw", pady=2)
        return value

    def _build_status_bar(self) -> None:
        bar = tk.Frame(self, background="#e3e8e4", height=34)
        bar.pack(fill="x", side="bottom")
        bar.pack_propagate(False)
        tk.Label(
            bar,
            textvariable=self.status,
            background="#e3e8e4",
            foreground=MUTED,
            font=("Segoe UI Variable", 9),
            anchor="w",
        ).pack(side="left", fill="x", expand=True, padx=18)
        self.issues_button = ttk.Button(
            bar, text="View skipped files", command=self._show_issues
        )
        self.issues_button.pack(side="right", padx=10, pady=2)
        self.issues_button.state(["disabled"])

    def _on_mode_changed(self, clear_results: bool = True) -> None:
        comparing = self.mode.get() == "compare"
        self.folder_a_label.configure(
            text="Folder A (protected)" if comparing else "Folder"
        )
        if comparing:
            self.folder_b_label.grid()
            self.folder_b_entry.grid()
            self.folder_b_browse.grid()
            self.swap_button.grid()
        else:
            self.folder_b_label.grid_remove()
            self.folder_b_entry.grid_remove()
            self.folder_b_browse.grid_remove()
            self.swap_button.grid_remove()
        if clear_results:
            self._clear_results()
            self.status.set("Ready")

    def _browse_folder(self, variable: tk.StringVar) -> None:
        current = Path(variable.get()).expanduser() if variable.get() else Path.home()
        initial = current if current.is_dir() else Path.home()
        selected = filedialog.askdirectory(
            parent=self, title="Choose a folder", initialdir=str(initial)
        )
        if selected:
            variable.set(selected)

    def _swap_folders(self) -> None:
        first, second = self.folder_a.get(), self.folder_b.get()
        self.folder_a.set(second)
        self.folder_b.set(first)
        self._clear_results()
        self.status.set("Folder A is protected")

    def _start_scan(self) -> None:
        if self._busy_kind is not None:
            return
        first = self.folder_a.get().strip()
        second = self.folder_b.get().strip()
        if not first or not Path(first).expanduser().is_dir():
            messagebox.showerror("Folder unavailable", "Choose an accessible folder.")
            return
        if self.mode.get() == "compare" and (
            not second or not Path(second).expanduser().is_dir()
        ):
            messagebox.showerror(
                "Folder unavailable", "Choose an accessible folder B."
            )
            return

        self._clear_results()
        self._busy_kind = "scan"
        self._cancel_event = Event()
        self._set_scan_controls_enabled(False)
        self.cancel_button.state(["!disabled"])
        self.scan_button.configure(text="Scanning")
        self._start_indeterminate_progress()
        self.status.set("Indexing folders")
        mode = self.mode.get()
        self._worker = Thread(
            target=self._run_scan,
            args=(mode, first, second, self._cancel_event),
            daemon=True,
            name="duplix-scan",
        )
        self._worker.start()
        self.after(60, self._drain_work_queue)

    def _run_scan(
        self, mode: str, first: str, second: str, cancelled: Event
    ) -> None:
        last_sent = 0.0
        last_phase = ""

        def report(progress: ScanProgress) -> None:
            nonlocal last_sent, last_phase
            now = time.monotonic()
            if progress.phase != last_phase or now - last_sent >= 0.08:
                self._work_queue.put(("progress", progress))
                last_sent = now
                last_phase = progress.phase

        try:
            if mode == "compare":
                result = self._scanner.compare_folders(
                    first, second, cancelled=cancelled, progress=report
                )
            else:
                result = self._scanner.scan_folder(
                    first, cancelled=cancelled, progress=report
                )
        except ScanCancelled:
            self._work_queue.put(("scan_cancelled", None))
        except Exception as error:
            self._work_queue.put(("worker_error", error))
        else:
            self._work_queue.put(("scan_result", result))

    def _cancel_scan(self) -> None:
        if self._busy_kind == "scan" and self._cancel_event is not None:
            self._cancel_event.set()
            self.cancel_button.state(["disabled"])
            self.status.set("Cancelling scan")

    def _drain_work_queue(self) -> None:
        while True:
            try:
                kind, payload = self._work_queue.get_nowait()
            except queue.Empty:
                break
            self._handle_worker_message(kind, payload)

        if self._worker is not None and self._worker.is_alive():
            self.after(60, self._drain_work_queue)

    def _handle_worker_message(self, kind: str, payload: object) -> None:
        if kind == "progress" and isinstance(payload, ScanProgress):
            self._show_progress(payload)
        elif kind == "scan_result" and isinstance(payload, ScanResult):
            self._worker = None
            self._finish_busy()
            self._populate_results(payload)
        elif kind == "scan_cancelled":
            self._worker = None
            self._finish_busy()
            self.status.set("Scan cancelled")
        elif kind == "recycle_result" and isinstance(payload, RecycleResult):
            self._worker = None
            self._finish_busy()
            self._finish_recycle(payload)
        elif kind == "worker_error" and isinstance(payload, Exception):
            self._worker = None
            self._finish_busy()
            self.status.set("Operation failed")
            messagebox.showerror("Duplix", str(payload))

    def _show_progress(self, progress: ScanProgress) -> None:
        if progress.phase == "discovering":
            self._start_indeterminate_progress()
            self.status.set(f"Indexing {progress.files_discovered:,} files")
        elif progress.phase == "hashing":
            self._stop_progress()
            self.progress_bar.configure(
                mode="determinate", maximum=max(progress.candidate_files, 1)
            )
            self.progress_bar["value"] = progress.files_hashed
            self.status.set(
                f"Verifying content {progress.files_hashed:,} of "
                f"{progress.candidate_files:,} candidates"
            )

    def _start_indeterminate_progress(self) -> None:
        if not self._progress_running:
            self.progress_bar.configure(mode="indeterminate")
            self.progress_bar.start(12)
            self._progress_running = True

    def _stop_progress(self) -> None:
        if self._progress_running:
            self.progress_bar.stop()
            self._progress_running = False

    def _finish_busy(self) -> None:
        self._stop_progress()
        self.progress_bar.configure(mode="determinate", maximum=1, value=0)
        self._busy_kind = None
        self._cancel_event = None
        self._set_scan_controls_enabled(True)
        self.cancel_button.state(["disabled"])
        self.scan_button.configure(text="Scan for duplicates")
        self._refresh_action_states()

    def _set_scan_controls_enabled(self, enabled: bool) -> None:
        state = "!disabled" if enabled else "disabled"
        for control in self._scan_controls:
            control.state([state])
        self.scan_button.state([state])

    def _populate_results(self, result: ScanResult) -> None:
        self._result = result
        self._groups = result.groups
        self._issues = result.issues
        self._selected_paths = {
            file.path
            for group in result.groups
            for file in group.suggested_deletions
        }
        self.issues_button.state(
            ["!disabled"] if self._issues else ["disabled"]
        )

        for index, group in enumerate(result.groups, start=1):
            group_item = self.results_tree.insert(
                "",
                "end",
                text=f"Group {index} - {len(group.files)} matching files",
                values=("", "", format_bytes(group.size), ""),
                open=True,
                tags=("group",),
            )
            self._group_items[group] = group_item
            for file in group.files:
                decision, tag = self._decision_for(file)
                item = self.results_tree.insert(
                    group_item,
                    "end",
                    text=file.path.name,
                    values=(
                        decision,
                        str(file.path.parent),
                        format_bytes(file.size),
                        self._format_timestamp(file.modified_ns),
                    ),
                    tags=(tag,),
                )
                self._item_records[item] = file
                self._item_groups[item] = group
                self._path_items[file.path] = item

        self.groups_stat.set(f"{len(result.groups):,}")
        self.files_stat.set(f"{result.duplicate_files:,}")
        self.recoverable_stat.set(format_bytes(result.reclaimable_bytes))
        self._update_selection_summary()
        self._refresh_action_states()
        if result.groups:
            issue_suffix = f"; {len(result.issues):,} skipped" if result.issues else ""
            self.status.set(
                f"Found {len(result.groups):,} duplicate groups among "
                f"{result.files_discovered:,} files{issue_suffix}"
            )
        else:
            self.status.set(
                f"No duplicates found among {result.files_discovered:,} files"
            )

    def _clear_results(self) -> None:
        self.results_tree.delete(*self.results_tree.get_children())
        self._result = None
        self._groups = ()
        self._issues = ()
        self._selected_paths.clear()
        self._item_records.clear()
        self._item_groups.clear()
        self._path_items.clear()
        self._group_items.clear()
        self.groups_stat.set("0")
        self.files_stat.set("0")
        self.recoverable_stat.set("0 B")
        self.selected_stat.set("0 B")
        self.issues_button.state(["disabled"])
        self._reset_preview()
        self._refresh_action_states()

    def _decision_for(self, file: FileRecord) -> tuple[str, str]:
        if file.side is FileSide.FIRST:
            return "Protected", "protected"
        if file.path in self._selected_paths:
            return "Delete", "delete"
        return "Keep", "keep"

    def _on_tree_click(self, event: tk.Event) -> None:
        if self.results_tree.identify_column(event.x) != "#1":
            return
        item = self.results_tree.identify_row(event.y)
        if item in self._item_records:
            self.after_idle(lambda: self._toggle_item(item))

    def _on_tree_space(self, event: tk.Event) -> str:
        selection = self.results_tree.selection()
        if selection and selection[0] in self._item_records:
            self._toggle_item(selection[0])
        return "break"

    def _on_tree_double_click(self, event: tk.Event) -> str | None:
        if self.results_tree.identify_column(event.x) == "#1":
            return "break"
        item = self.results_tree.identify_row(event.y)
        if item in self._item_records:
            self.results_tree.selection_set(item)
            self._open_preview_file()
        return None

    def _toggle_item(self, item: str) -> None:
        if self._busy_kind is not None:
            return
        file = self._item_records[item]
        group = self._item_groups[item]
        if file.side is FileSide.FIRST:
            self.status.set("Folder A is protected; swap folders to change it")
            return

        if file.path in self._selected_paths:
            self._selected_paths.remove(file.path)
        else:
            selected_in_group = sum(
                other.path in self._selected_paths for other in group.files
            )
            if selected_in_group >= len(group.files) - 1:
                self.status.set("At least one copy in each group must be kept")
                return
            self._selected_paths.add(file.path)
        self._update_decision_rows(group)
        self._update_selection_summary()
        self._refresh_action_states()

    def _update_decision_rows(self, group: DuplicateGroup) -> None:
        for file in group.files:
            item = self._path_items[file.path]
            values = list(self.results_tree.item(item, "values"))
            decision, tag = self._decision_for(file)
            values[0] = decision
            self.results_tree.item(item, values=values, tags=(tag,))

        selected_count = sum(
            file.path in self._selected_paths for file in group.files
        )
        group_item = self._group_items[group]
        values = list(self.results_tree.item(group_item, "values"))
        values[0] = f"{selected_count} selected" if selected_count else ""
        self.results_tree.item(group_item, values=values)

    def _select_suggested(self) -> None:
        self._selected_paths = {
            file.path
            for group in self._groups
            for file in group.suggested_deletions
        }
        for group in self._groups:
            self._update_decision_rows(group)
        self._update_selection_summary()
        self._refresh_action_states()

    def _clear_deletion_selection(self) -> None:
        self._selected_paths.clear()
        for group in self._groups:
            self._update_decision_rows(group)
        self._update_selection_summary()
        self._refresh_action_states()

    def _update_selection_summary(self) -> None:
        selected_bytes = sum(
            self._item_records[item].size
            for path, item in self._path_items.items()
            if path in self._selected_paths
        )
        self.selected_stat.set(format_bytes(selected_bytes))

    def _refresh_action_states(self) -> None:
        has_results = bool(self._groups) and self._busy_kind is None
        self.suggested_button.state(
            ["!disabled"] if has_results else ["disabled"]
        )
        self.clear_selection_button.state(
            ["!disabled"] if has_results else ["disabled"]
        )
        can_recycle = bool(self._selected_paths) and self._busy_kind is None
        self.recycle_button.state(
            ["!disabled"] if can_recycle else ["disabled"]
        )

    def _on_tree_selection(self, event: tk.Event | None = None) -> None:
        selection = self.results_tree.selection()
        if not selection or selection[0] not in self._item_records:
            return
        item = selection[0]
        self._show_preview(self._item_records[item], self._item_groups[item])

    def _show_preview(self, file: FileRecord, group: DuplicateGroup) -> None:
        self._preview_record = file
        self.preview_title.configure(text=file.path.name)
        mime_type = mimetypes.guess_type(file.path.name)[0] or "File"
        self.preview_kind.configure(text=mime_type)
        self.preview_size.configure(text=format_bytes(file.size))
        self.preview_modified.configure(text=self._format_timestamp(file.modified_ns))
        self.preview_location.configure(text=str(file.path.parent))
        self.preview_digest.configure(text=f"{group.digest[:16]}...")
        self.open_button.state(["!disabled"])
        self.reveal_button.state(["!disabled"])

        if not self._show_image_preview(file.path):
            preview = self._read_text_preview(file.path)
            if preview is None:
                extension = file.path.suffix.upper().lstrip(".") or "FILE"
                preview = f"{extension}\n\n{mime_type}\n{format_bytes(file.size)}"
            self._show_text_preview(preview)

    def _show_image_preview(self, path: Path) -> bool:
        if path.suffix.casefold() not in TK_IMAGE_EXTENSIONS:
            return False
        try:
            image = tk.PhotoImage(file=str(path))
        except (tk.TclError, OSError):
            return False
        scale = max(
            1,
            (image.width() + 279) // 280,
            (image.height() + 199) // 200,
        )
        if scale > 1:
            image = image.subsample(scale, scale)
        self._preview_image = image
        self.preview_text.pack_forget()
        self.preview_image_label.configure(image=image, text="")
        self.preview_image_label.pack(fill="both", expand=True)
        return True

    def _show_text_preview(self, text: str) -> None:
        self._preview_image = None
        self.preview_image_label.pack_forget()
        self.preview_text.configure(state="normal")
        self.preview_text.delete("1.0", "end")
        self.preview_text.insert("1.0", text)
        self.preview_text.configure(state="disabled")
        self.preview_text.pack(fill="both", expand=True)

    @staticmethod
    def _read_text_preview(path: Path) -> str | None:
        if path.suffix.casefold() not in TEXT_EXTENSIONS:
            return None
        try:
            data = path.read_bytes()[:32_768]
        except OSError as error:
            return f"Preview unavailable\n\n{error}"
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            return data.decode("utf-16", errors="replace")
        if b"\x00" in data:
            return None
        return data.decode("utf-8-sig", errors="replace")

    def _reset_preview(self) -> None:
        self._preview_record = None
        self._preview_image = None
        self.preview_title.configure(text="No file selected")
        self.preview_kind.configure(text="")
        for label in (
            self.preview_size,
            self.preview_modified,
            self.preview_location,
            self.preview_digest,
        ):
            label.configure(text="-")
        self._show_text_preview("")
        self.open_button.state(["disabled"])
        self.reveal_button.state(["disabled"])

    def _open_preview_file(self) -> None:
        if self._preview_record is None:
            return
        try:
            if sys.platform == "win32":
                os.startfile(self._preview_record.path)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(self._preview_record.path)])
            else:
                subprocess.Popen(["xdg-open", str(self._preview_record.path)])
        except OSError as error:
            messagebox.showerror("Open file", str(error))

    def _reveal_preview_file(self) -> None:
        if self._preview_record is None:
            return
        path = self._preview_record.path
        try:
            if sys.platform == "win32":
                subprocess.Popen(["explorer.exe", f"/select,{path}"])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path.parent)])
        except OSError as error:
            messagebox.showerror("Show in folder", str(error))

    def _recycle_selected(self) -> None:
        if self._busy_kind is not None or not self._selected_paths:
            return
        selected_records = [
            self._item_records[self._path_items[path]]
            for path in self._selected_paths
        ]
        selected_bytes = sum(file.size for file in selected_records)
        confirmed = messagebox.askyesno(
            "Move files to Recycle Bin",
            f"Move {len(selected_records):,} selected files "
            f"({format_bytes(selected_bytes)}) to the Recycle Bin?\n\n"
            "One verified copy from every group will be kept.",
            icon="warning",
        )
        if not confirmed:
            return

        groups = self._groups
        paths = tuple(self._selected_paths)
        self._busy_kind = "recycle"
        self._set_scan_controls_enabled(False)
        self._refresh_action_states()
        self._start_indeterminate_progress()
        self.status.set("Moving selected files to the Recycle Bin")
        self._worker = Thread(
            target=self._run_recycle,
            args=(groups, paths),
            daemon=True,
            name="duplix-recycle",
        )
        self._worker.start()
        self.after(60, self._drain_work_queue)

    def _run_recycle(
        self, groups: tuple[DuplicateGroup, ...], paths: tuple[Path, ...]
    ) -> None:
        try:
            result = recycle_selected(groups, paths)
        except Exception as error:
            self._work_queue.put(("worker_error", error))
        else:
            self._work_queue.put(("recycle_result", result))

    def _finish_recycle(self, result: RecycleResult) -> None:
        if result.failures:
            details = "\n".join(
                f"{failure.path.name}: {failure.message}"
                for failure in result.failures[:8]
            )
            extra = len(result.failures) - 8
            if extra > 0:
                details += f"\n...and {extra:,} more"
            messagebox.showwarning(
                "Recycle incomplete",
                f"Moved {len(result.recycled):,} files; "
                f"skipped {len(result.failures):,}.\n\n{details}",
            )
        elif result.recycled:
            messagebox.showinfo(
                "Recycle complete",
                f"Moved {len(result.recycled):,} files to the Recycle Bin.",
            )

        if result.recycled:
            self._start_scan()
        else:
            self.status.set("No files were moved")

    def _show_issues(self) -> None:
        if not self._issues:
            return
        details = "\n".join(
            f"{issue.path}\n{issue.message}" for issue in self._issues[:12]
        )
        extra = len(self._issues) - 12
        if extra > 0:
            details += f"\n\n...and {extra:,} more"
        messagebox.showwarning("Skipped files", details)

    @staticmethod
    def _format_timestamp(modified_ns: int) -> str:
        return datetime.fromtimestamp(modified_ns / 1_000_000_000).strftime(
            "%Y-%m-%d %H:%M"
        )

    def _on_close(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
        self.destroy()


def main() -> None:
    app = DuplixApp()
    app.mainloop()