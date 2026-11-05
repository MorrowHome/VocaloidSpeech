"""A portable, beginner-friendly Windows narration desktop application."""

from datetime import datetime
import json
import os
import queue
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import uuid
import winsound

from desktop_export import sentence_filename
from narration_text import read_text, split_text
from runtime_paths import app_root, default_runtime, resource_root
from reference_synthesis import reference_settings
from reference_rules.prosody import STYLE_PRESETS
from dataclasses import asdict
from memory_playback import MemoryWavePlayer
from preview_transport import receive_audio

BG, CARD, INK, MUTED = "#EDF4F5", "#FFFFFF", "#193E46", "#607A82"
TEAL, TEAL_DARK, LINE, PALE = "#168B85", "#116A66", "#D9E5E7", "#DEEFEB"
RED = "#B5473D"


def stop_process(process):
    if process is None or process.poll() is not None:
        return
    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    if process.poll() is None:
        process.kill()
    process.wait(timeout=5)


class NarratorApp:
    def __init__(self, root, runtime=None, data_dir=None):
        self.root = root
        self.runtime = (runtime or default_runtime()).resolve()
        self.data = (data_dir or app_root() / "data").resolve()
        self.settings = self._load_settings()
        try:
            voice = dict(self.settings.get("reference", {}))
            style = voice.pop("style", "read")
            options, composition = reference_settings(style, voice)
        except (TypeError, ValueError):
            options, composition = reference_settings()
        self.reference_options = {**asdict(options), **composition}
        self.process = self.job = None
        self.active_mode = "export"
        self.can_export = self.can_listen = False
        self.memory_player = None
        self.preview_failure = None
        self.event_offset, self.event_buffer = 0, b""
        self.files, self.sentences = {}, []
        self.preview_timer = self.play_timer = None
        self.cancel_deadline = None
        self.output = tk.StringVar(value=self.settings.get("output", str(app_root() / "导出音频")))
        self.rate = tk.DoubleVar(value=float(self.settings.get("rate", options.rate)))
        self.combine = tk.BooleanVar(value=bool(self.settings.get("combine", False)))
        self.status = tk.StringVar(value="输入文字，可直接试听或导出旁白。")
        self.count = tk.StringVar(value="0 字 · 0 句")
        self.play_status = tk.StringVar(value="可先试听文本，也可播放已导出的句子。")
        self.resource_error = self._check_resources()
        self._build()
        self.output.trace_add("write", lambda *_: self.schedule_preview())
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<Control-Return>", lambda _: self.start())
        self.root.bind("<Control-Shift-Return>", lambda _: self.listen_text())
        self.root.bind("<Control-o>", lambda _: self.import_text())
        self.root.report_callback_exception = self._callback_error
        if self.resource_error:
            self.status.set(self.resource_error)

    def _load_settings(self):
        try:
            value = json.loads((self.data / "settings.json").read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_settings(self):
        try:
            self.data.mkdir(parents=True, exist_ok=True)
            value = {"output": self.output.get(), "rate": round(self.rate.get(), 2), "combine": self.combine.get(), "reference": self.reference_options}
            (self.data / "settings.json").write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    def _check_resources(self):
        try:
            manifest = json.loads((self.runtime / "files.json").read_text(encoding="utf-8"))
            for item in manifest["files"]:
                path = self.runtime / item["file"]
                if not path.is_file() or path.stat().st_size != item["bytes"]:
                    return "资源不完整，请完整解压绿色包后再打开程序。"
            if not (self.runtime / "bank.json").is_file():
                return "未找到内置声库信息，请完整解压绿色包。"
            return None
        except (OSError, ValueError, KeyError):
            return "未找到完整运行资源，请完整解压绿色包后再打开程序。"

    def _build(self):
        root = self.root
        root.title("天依旁白 · 参数修正版")
        scale = max(1.0, root.winfo_fpixels("1i") / 96)
        root.geometry(f"{round(min(1040 * scale, root.winfo_screenwidth() * .92))}x{round(min(780 * scale, root.winfo_screenheight() * .90))}")
        root.minsize(round(min(920 * scale, root.winfo_screenwidth() * .92)),
            round(min(700 * scale, root.winfo_screenheight() * .90)))
        root.configure(bg=BG)
        root.option_add("*Font", ("Microsoft YaHei UI", 10))
        icon = resource_root() / "assets/app.ico"
        if icon.exists():
            root.iconbitmap(str(icon))
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("TFrame", background=CARD)
        style.configure("TLabel", background=CARD, foreground=INK)
        style.configure("TButton", background="#EFF5F5", foreground=INK, borderwidth=0, padding=(13, 8), font=("Microsoft YaHei UI", 10))
        style.map("TButton", background=[("active", "#E0EBEC"), ("disabled", "#F0F3F3")], foreground=[("disabled", "#A5B1B5")])
        style.configure("Primary.TButton", background=TEAL, foreground="white", padding=(18, 13), font=("Microsoft YaHei UI", 12, "bold"))
        style.map("Primary.TButton", background=[("active", TEAL_DARK), ("disabled", "#B8D4D0")], foreground=[("disabled", "white")])
        style.configure("TEntry", padding=7, fieldbackground="#F8FAFB", bordercolor=LINE, lightcolor=LINE, darkcolor=LINE)
        style.configure("TCheckbutton", background=CARD, foreground=INK, padding=(0, 7))
        style.map("TCheckbutton", background=[("active", CARD)])
        style.configure("Horizontal.TScale", background=CARD, troughcolor=PALE, borderwidth=0)
        style.configure("Horizontal.TProgressbar", background=TEAL, troughcolor=LINE, borderwidth=0)
        style.configure("Treeview", background=CARD, fieldbackground=CARD, foreground=INK, rowheight=32,
            borderwidth=0, font=("Microsoft YaHei UI", 10))
        style.configure("Treeview.Heading", background="#F0F6F6", foreground=MUTED, relief="flat", padding=8, font=("Microsoft YaHei UI", 9))
        style.map("Treeview", background=[("selected", "#DCF0E9")], foreground=[("selected", TEAL_DARK)])
        root.grid_columnconfigure(0, weight=1)
        root.grid_columnconfigure(1, minsize=round(302 * scale))
        root.grid_rowconfigure(1, weight=5)
        root.grid_rowconfigure(2, weight=4)

        header = tk.Frame(root, bg=BG)
        header.grid(row=0, column=0, columnspan=2, sticky="ew", padx=26, pady=(22, 18))
        logo = tk.Canvas(header, width=48, height=48, highlightthickness=0, bg=BG)
        logo.pack(side="left", padx=(0, 13))
        logo.create_oval(0, 0, 47, 47, fill=TEAL, outline="")
        for i, height in enumerate((12, 23, 31, 19, 12)):
            x = 12 + i * 5
            logo.create_line(x, 24 - height / 2, x, 24 + height / 2, fill="white", width=3, capstyle="round")
        title = tk.Frame(header, bg=BG)
        title.pack(side="left")
        tk.Label(title, text="天依旁白", bg=BG, fg=INK, font=("Microsoft YaHei UI", 23, "bold")).pack(anchor="w")
        tk.Label(title, text="输入文字直接试听，满意后导出逐句旁白。", bg=BG, fg=MUTED, font=("Microsoft YaHei UI", 10)).pack(anchor="w")
        tk.Label(header, text="V4 萌 · 本地合成", bg=PALE, fg=TEAL_DARK, padx=14, pady=8,
            font=("Microsoft YaHei UI", 10)).pack(side="right")

        text_card = tk.Frame(root, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        text_card.grid(row=1, column=0, sticky="nsew", padx=(26, 14), pady=(0, 14))
        text_card.grid_columnconfigure(0, weight=1)
        text_card.grid_rowconfigure(1, weight=1)
        top = tk.Frame(text_card, bg=CARD)
        top.grid(row=0, column=0, columnspan=2, sticky="ew", padx=18, pady=(15, 10))
        tk.Label(top, text="旁白文本", bg=CARD, fg=INK, font=("Microsoft YaHei UI", 12, "bold")).pack(side="left")
        self.import_button = ttk.Button(top, text="导入 TXT", command=self.import_text)
        self.import_button.pack(side="right")
        self.example_button = ttk.Button(top, text="试试示例", command=self.example)
        self.example_button.pack(side="right", padx=(0, 8))
        self.text = tk.Text(text_card, wrap="word", undo=True, relief="flat", background=CARD, foreground=INK,
            insertbackground=TEAL, selectbackground=PALE, selectforeground=INK, padx=18, pady=5,
            font=("Microsoft YaHei UI", 12), spacing1=4, spacing3=7, width=40, height=8)
        self.text.grid(row=1, column=0, sticky="nsew", pady=(0, 8))
        scrollbar = ttk.Scrollbar(text_card, orient="vertical", command=self.text.yview)
        scrollbar.grid(row=1, column=1, sticky="ns", padx=(0, 6), pady=(0, 8))
        self.text.configure(yscrollcommand=scrollbar.set)
        self.text.bind("<<Modified>>", self._modified)
        text_footer = tk.Frame(text_card, bg=CARD)
        text_footer.grid(row=2, column=0, columnspan=2, sticky="ew", padx=18, pady=(0, 12))
        tk.Label(text_footer, text="句号、问号、感叹号和换行会自动分句。", bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9)).pack(side="left")
        tk.Label(text_footer, textvariable=self.count, bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9)).pack(side="right")

        settings = tk.Frame(root, bg=CARD, highlightthickness=1, highlightbackground=LINE, width=282)
        settings.grid(row=1, column=1, rowspan=2, sticky="nsew", padx=(0, 26), pady=(0, 14))
        settings.grid_columnconfigure(0, weight=1)
        inner = tk.Frame(settings, bg=CARD)
        inner.pack(fill="both", expand=True, padx=20, pady=19)
        tk.Label(inner, text="生成设置", bg=CARD, fg=INK, font=("Microsoft YaHei UI", 12, "bold")).pack(anchor="w")
        tk.Label(inner, text="声音", bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9)).pack(anchor="w", pady=(21, 5))
        tk.Label(inner, text="洛天依 V4 · 萌", bg="#F0F7F5", fg=TEAL_DARK, padx=12, pady=12,
            font=("Microsoft YaHei UI", 12, "bold"), anchor="w").pack(fill="x")
        self.style_label = tk.Label(inner, text=STYLE_PRESETS[self.reference_options["style"]]["label"] + " · 无损 WAV", bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9))
        self.style_label.pack(anchor="w", pady=(6, 0))
        self.voice_settings_button = ttk.Button(inner, text="声音与风格设置…", command=self.voice_settings)
        self.voice_settings_button.pack(fill="x", pady=(7, 0))
        tk.Label(inner, text="保存到（导出时使用）", bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9)).pack(anchor="w", pady=(20, 6))
        self.output_entry = ttk.Entry(inner, textvariable=self.output, width=23)
        self.output_entry.pack(fill="x")
        self.browse_button = ttk.Button(inner, text="选择导出文件夹…", command=self.choose_folder)
        self.browse_button.pack(fill="x", pady=(7, 0))
        rate_header = tk.Frame(inner, bg=CARD)
        rate_header.pack(fill="x", pady=(23, 4))
        tk.Label(rate_header, text="朗读语速", bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9)).pack(side="left")
        self.rate_label = tk.Label(rate_header, text=f"{self.rate.get():.2f}×", bg=CARD, fg=TEAL_DARK)
        self.rate_label.pack(side="right")
        self.rate_scale = ttk.Scale(inner, from_=0.6, to=1.6, variable=self.rate, command=self.rate_changed)
        self.rate_scale.pack(fill="x")
        rate_ends = tk.Frame(inner, bg=CARD)
        rate_ends.pack(fill="x")
        tk.Label(rate_ends, text="舒缓", bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8)).pack(side="left")
        tk.Label(rate_ends, text="轻快", bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8)).pack(side="right")
        self.combine_check = ttk.Checkbutton(inner, text="同时合并为整篇音频", variable=self.combine)
        self.combine_check.pack(anchor="w", pady=(18, 0))
        tk.Label(inner, text="每句一个 WAV，文件名就是句子文本。\n重名会自动加序号，不会覆盖已有文件。", bg=CARD,
            fg=MUTED, justify="left", wraplength=240, font=("Microsoft YaHei UI", 9)).pack(anchor="w", pady=(9, 15))
        tk.Label(inner, text="所有合成均在本机完成。", bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9)).pack(side="bottom", anchor="center")

        result_card = tk.Frame(root, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        result_card.grid(row=2, column=0, sticky="nsew", padx=(26, 14), pady=(0, 14))
        result_card.grid_columnconfigure(0, weight=1)
        result_card.grid_rowconfigure(1, weight=1)
        result_top = tk.Frame(result_card, bg=CARD)
        result_top.grid(row=0, column=0, columnspan=2, sticky="ew", padx=18, pady=(15, 10))
        tk.Label(result_top, text="音频清单", bg=CARD, fg=INK, font=("Microsoft YaHei UI", 12, "bold")).pack(side="left")
        ttk.Button(result_top, text="打开文件夹", command=self.open_folder).pack(side="right")
        self.tree = ttk.Treeview(result_card, columns=("name", "duration", "status"), show="headings", height=5, selectmode="browse")
        for name, title_text, width in (("name", "导出文件名", 380), ("duration", "时长", 70), ("status", "状态", 85)):
            self.tree.heading(name, text=title_text)
            self.tree.column(name, width=round(width * scale), minwidth=round(55 * scale), stretch=name == "name", anchor="w" if name == "name" else "center")
        self.tree.grid(row=1, column=0, sticky="nsew", padx=(10, 0))
        tree_scroll = ttk.Scrollbar(result_card, orient="vertical", command=self.tree.yview)
        tree_scroll.grid(row=1, column=1, sticky="ns", padx=(0, 5))
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.bind("<<TreeviewSelect>>", lambda _: self._play_available())
        self.tree.bind("<Double-1>", lambda _: self.play())
        play_bar = tk.Frame(result_card, bg=CARD)
        play_bar.grid(row=2, column=0, columnspan=2, sticky="ew", padx=15, pady=12)
        self.play_button = ttk.Button(play_bar, text="▶ 播放选中音频", command=self.play, state="disabled")
        self.play_button.pack(side="left")
        ttk.Button(play_bar, text="■ 停止播放", command=self.stop_playing).pack(side="left", padx=7)
        tk.Label(play_bar, textvariable=self.play_status, bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9)).pack(side="left", padx=8)

        footer = tk.Frame(root, bg=BG)
        footer.grid(row=3, column=0, columnspan=2, sticky="ew", padx=26, pady=(0, 20))
        footer.grid_columnconfigure(0, weight=1)
        self.status_label = tk.Label(footer, textvariable=self.status, bg=BG, fg=MUTED, anchor="w",
            wraplength=round(430 * scale), justify="left", font=("Microsoft YaHei UI", 10))
        self.status_label.grid(row=0, column=0, sticky="ew", pady=(0, 7))
        self.cancel_button = ttk.Button(footer, text="停止生成", command=self.cancel, state="disabled")
        self.cancel_button.grid(row=0, column=1, rowspan=2, padx=(15, 0))
        self.listen_button = ttk.Button(footer, text="▶ 试听文本", command=self.listen_text, state="disabled")
        self.listen_button.grid(row=0, column=2, rowspan=2, sticky="ns", padx=(12, 0))
        self.generate_button = ttk.Button(footer, text="开始生成", style="Primary.TButton", command=self.start, state="disabled")
        self.generate_button.grid(row=0, column=3, rowspan=2, sticky="ns", padx=(12, 0))
        self.progress = ttk.Progressbar(footer, orient="horizontal", mode="determinate", maximum=1)
        self.progress.grid(row=1, column=0, sticky="ew")

    def rate_changed(self, value):
        changed = self.reference_options.get("rate") != round(float(value), 2)
        self.reference_options["rate"] = round(float(value), 2)
        self.rate_label.configure(text=f"{float(value):.2f}×")
        if changed:
            self._voice_settings_changed()

    def _voice_settings_changed(self):
        if not hasattr(self, "tree"):
            return
        self._stop_audio()
        for row_id in self.files:
            if self.tree.exists(row_id):
                values = list(self.tree.item(row_id, "values"))
                values[2] = "原设置音频"
                self.tree.item(row_id, values=values)
        self.play_status.set("设置已更新。点击“试听文本”听当前声音。")

    def voice_settings(self):
        if self.process:
            return
        from voice_settings_dialog import show_voice_settings
        values = {**self.reference_options, "rate": round(self.rate.get(), 2)}
        def apply(result):
            self.reference_options = result
            self.rate.set(result["rate"])
            self.rate_changed(result["rate"])
            self.style_label.configure(text=STYLE_PRESETS[result["style"]]["label"] + " · 无损 WAV")
            self._voice_settings_changed()
            self.save_settings()
        show_voice_settings(self.root, values, apply)

    def _modified(self, _):
        if self.text.edit_modified():
            self.text.edit_modified(False)
            self.schedule_preview()

    def schedule_preview(self):
        if self.process:
            return
        if self.preview_timer:
            self.root.after_cancel(self.preview_timer)
        self.preview_timer = self.root.after(220, self.preview)

    def preview(self):
        self.preview_timer = None
        if self.process:
            return
        text = self.text.get("1.0", "end-1c")
        self.sentences = []
        self.can_export = self.can_listen = False
        try:
            sentences = split_text(text) if text.strip() else []
        except ValueError as error:
            self.status.set(str(error))
            self.generate_button.configure(state="disabled")
            self.listen_button.configure(state="disabled")
            return
        self.sentences = sentences
        self.count.set(f"{len(text)} 字 · {len(sentences)} 句")
        self.can_listen = bool(sentences) and not self.resource_error
        self.listen_button.configure(state="normal" if self.can_listen else "disabled")
        try:
            directory = Path(self.output.get()).expanduser()
            used = set()
            names = [sentence_filename(s, directory, used) for s in sentences]
        except (OSError, ValueError) as error:
            self.status.set(str(error))
            self.generate_button.configure(state="disabled")
            return
        self.files = {}
        self.tree.delete(*self.tree.get_children())
        for i, name in enumerate(names):
            self.tree.insert("", "end", iid=str(i), values=(name, "—", "待生成"))
        self.can_export = self.can_listen and bool(self.output.get().strip())
        self.generate_button.configure(state="normal" if self.can_export else "disabled")
        self.play_button.configure(state="disabled")
        self.play_status.set("可先试听文本，也可播放已导出的句子。")
        self.progress.configure(maximum=max(1, len(sentences)), value=0)
        self.status_label.configure(fg=MUTED)
        self.status.set(self.resource_error or (f"共 {len(sentences)} 句，可直接试听；选中文字可只试听选中部分。" if sentences else "输入文字，可直接试听或导出旁白。"))

    def example(self):
        if self.process:
            return
        self.text.delete("1.0", "end")
        self.text.insert("1.0", "你好，我是洛天依。\n窗外的风轻轻吹过，树叶慢慢落下。\n准备好了吗？我们现在就出发。")

    def import_text(self):
        if self.process:
            return
        path = filedialog.askopenfilename(parent=self.root, title="选择旁白文稿", filetypes=[("文本文稿", "*.txt"), ("所有文件", "*.*")])
        if path:
            try:
                text, _ = read_text(Path(path))
                self.text.delete("1.0", "end")
                self.text.insert("1.0", text)
            except (OSError, ValueError, UnicodeError) as error:
                messagebox.showerror("无法读取文稿", str(error), parent=self.root)

    def choose_folder(self):
        folder = filedialog.askdirectory(parent=self.root, title="选择音频保存位置", mustexist=False)
        if folder:
            self.output.set(folder)

    def _set_busy(self, busy):
        for widget in (self.import_button, self.example_button, self.output_entry, self.browse_button, self.rate_scale, self.combine_check, self.voice_settings_button):
            widget.configure(state="disabled" if busy else "normal")
        self.text.configure(state="disabled" if busy else "normal")
        self.generate_button.configure(state="disabled" if busy or not self.can_export else "normal")
        self.listen_button.configure(state="disabled" if busy or not self.can_listen else "normal")
        self.cancel_button.configure(state="normal" if busy else "disabled")
        self.cancel_button.configure(text="停止试听" if busy and self.active_mode == "preview" else "停止生成")
        self._play_available()

    def start(self):
        if self.process:
            return
        self.preview()
        if not self.sentences or self.resource_error:
            return
        self.stop_playing()
        if not self.output.get().strip():
            messagebox.showinfo("请选择文件夹", "请选择音频的保存位置。", parent=self.root)
            return
        if not self.can_export:
            return
        request = {"text": self.text.get("1.0", "end-1c"),
            "output": str(Path(self.output.get()).expanduser().resolve()), "combine": self.combine.get()}
        self._launch_request(request, "export")

    def listen_text(self):
        if self.process or self.resource_error:
            return
        try:
            text = self.text.get("sel.first", "sel.last")
        except tk.TclError:
            text = self.text.get("1.0", "end-1c")
        if not text.strip():
            return
        try:
            self.preview_total = len(split_text(text))
        except ValueError as error:
            self.status.set(str(error))
            return
        if not self.preview_total:
            return
        if self.preview_timer:
            self.root.after_cancel(self.preview_timer)
            self.preview_timer = None
            self.preview()
        self.can_listen = True
        self.stop_playing()
        self.preview_played = 0
        self.preview_failure = None
        self.preview_audio = queue.Queue(maxsize=2)
        self.preview_errors = queue.Queue()
        self.preview_cancel = threading.Event()
        self.preview_read_done = threading.Event()
        # No output directory or filenames are required for this request.
        self._launch_request({"text": text}, "preview")

    @staticmethod
    def _receive_preview(stream, audio_queue, errors, cancelled, done):
        try:
            with stream:
                while not cancelled.is_set():
                    packet = receive_audio(stream)
                    if packet is None:
                        break
                    while not cancelled.is_set():
                        try:
                            audio_queue.put(packet, timeout=.1)
                            break
                        except queue.Full:
                            pass
        except (OSError, EOFError, ValueError) as error:
            if not cancelled.is_set():
                errors.put(str(error))
        finally:
            done.set()

    def _launch_request(self, values, mode):
        try:
            self.data.mkdir(parents=True, exist_ok=True)
            self.job = self.data / "jobs" / (datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8])
            self.job.mkdir(parents=True)
            request = {"id": self.job.name, "runtime": str(self.runtime), "mode": mode,
                "rate": round(self.rate.get(), 2), "prosody": "reference", "reference": self.reference_options, **values}
            path = self.job / "request.json"
            path.write_text(json.dumps(request, ensure_ascii=False, indent=2), encoding="utf-8")
            if getattr(sys, "frozen", False):
                command = [sys.executable, "--worker", str(path)]
            else:
                pythonw = Path(sys.executable).with_name("pythonw.exe")
                command = [str(pythonw if pythonw.exists() else Path(sys.executable)), str(resource_root() / "scripts/desktop_app.py"), "--worker", str(path)]
            self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if mode == "preview" else subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        except OSError as error:
            self.status.set(f"无法启动：{error}")
            self.status_label.configure(fg=RED)
            return
        self.active_mode = mode
        if mode == "preview":
            threading.Thread(target=self._receive_preview, args=(self.process.stdout, self.preview_audio,
                self.preview_errors, self.preview_cancel, self.preview_read_done), daemon=True).start()
        if self.preview_timer:
            self.root.after_cancel(self.preview_timer)
            self.preview_timer = None
        self.save_settings()
        self.event_offset, self.event_buffer = 0, b""
        self.cancel_deadline = None
        self._set_busy(True)
        self.progress.configure(maximum=max(1, self.preview_total if mode == "preview" else len(self.sentences)), value=0)
        self.status.set("正在加载洛天依 V4 萌，请稍候…")
        self.root.after(120, self.poll)

    def poll(self):
        if not self.process:
            return
        progress_file = self.job / "progress.jsonl"
        if progress_file.exists():
            with progress_file.open("rb") as stream:
                stream.seek(self.event_offset)
                block = stream.read()
                self.event_offset += len(block)
            lines = (self.event_buffer + block).split(b"\n")
            self.event_buffer = lines.pop()
            for line in lines:
                if line:
                    self.handle_event(json.loads(line.decode("utf-8")))
        if self.cancel_deadline and time.monotonic() >= self.cancel_deadline:
            stop_process(self.process)
        if self.active_mode == "preview":
            self._pump_preview()
        if self.process.poll() is not None:
            if self.active_mode == "preview" and (not self.preview_read_done.is_set() or
                    not self.preview_cancel.is_set() and (not self.preview_audio.empty() or self.memory_player and self.memory_player.is_playing())):
                self.root.after(80, self.poll)
                return
            self.finished()
        else:
            self.root.after(120, self.poll)

    def handle_event(self, event):
        kind = event["event"]
        if self.active_mode == "preview":
            if kind == "rendering" and not (self.memory_player and self.memory_player.is_playing()):
                self.status.set(f"正在准备试听第 {event['index'] + 1} / {self.preview_total} 句…")
            elif kind == "preview_ready":
                self.progress.configure(value=event["index"] + 1)
            return
        if kind == "rendering":
            i = event["index"]
            row = list(self.tree.item(str(i), "values"))
            row[2] = "正在生成"
            self.tree.item(str(i), values=row)
            self.tree.see(str(i))
            self.status.set(f"正在生成第 {i + 1} / {len(self.sentences)} 句…")
        elif kind == "sentence":
            i = event["index"]
            self.files[str(i)] = event
            self.tree.item(str(i), values=(event["filename"], f"{event['duration_seconds']:.2f} 秒", "已导出"))
            self.progress.configure(value=len(self.files))
            if len(self.files) == 1:
                self.tree.selection_set(str(i))
            self._play_available()

    def finished(self):
        if self.active_mode == "preview":
            self._finish_preview()
            return
        process = self.process
        self.process = None
        self._set_busy(False)
        try:
            result = json.loads((self.job / "result.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            result = {"status": "failed", "files": [], "error": f"合成进程意外结束（{process.returncode}）。"}
        for item in result.get("files", []):
            self.files[str(item["index"])] = item
            self.tree.item(str(item["index"]), values=(item["filename"], f"{item['duration_seconds']:.2f} 秒", "已导出"))
        self.progress.configure(value=len(self.files))
        cancelled = self.cancel_deadline is not None
        if cancelled and result["status"] not in ("complete", "failed"):
            result["status"] = "cancelled"
            (self.job / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        if result["status"] == "complete":
            self.status.set(f"已完成 {len(self.files)} 句，全部保存到指定文件夹。")
            self.status_label.configure(fg=TEAL_DARK)
        elif cancelled or result["status"] == "cancelled":
            self.status.set(f"已停止，已生成的 {len(self.files)} 句已保留。")
        else:
            self.status.set(f"生成未完成，已保留 {len(self.files)} 句。可查看生成记录。")
            self.status_label.configure(fg=RED)
            messagebox.showerror("生成未完成", result.get("error", "请检查绿色包是否完整。") + f"\n\n生成记录：{self.job}", parent=self.root)
        for row_id in self.tree.get_children():
            if row_id not in self.files:
                values = list(self.tree.item(row_id, "values"))
                values[2] = "未生成"
                self.tree.item(row_id, values=values)
        self._cleanup_job()
        self._play_available()

    def _pump_preview(self):
        try:
            self.preview_failure = self.preview_errors.get_nowait()
        except queue.Empty:
            pass
        if self.preview_failure and not self.preview_cancel.is_set():
            self.cancel()
        if self.preview_cancel.is_set() or self.memory_player and self.memory_player.is_playing():
            return
        try:
            info, audio = self.preview_audio.get_nowait()
        except queue.Empty:
            return
        try:
            if self.memory_player is None:
                self.memory_player = MemoryWavePlayer()
            self.memory_player.play(audio)
            self.preview_played += 1
            self.status.set(f"正在试听第 {info['index'] + 1} / {self.preview_total} 句，不会导出文件…")
            self.play_status.set("正在播放当前文本，可点击停止播放。")
        except (OSError, ValueError, RuntimeError) as error:
            self.preview_failure = str(error)
            self.cancel()

    def _finish_preview(self):
        code = self.process.returncode
        self.process = None
        try:
            result = json.loads((self.job / "result.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            result = {"status": "failed", "error": f"试听进程意外结束（{code}）。"}
        cancelled = self.preview_cancel.is_set()
        self.preview_audio = None  # Release any queued audio after stop/completion.
        self.active_mode = "export"
        self._set_busy(False)
        self._cleanup_job()
        self._play_available()
        if self.preview_failure or not cancelled and result["status"] != "complete":
            self.status.set("试听未完成，未导出音频。")
            self.status_label.configure(fg=RED)
            messagebox.showerror("无法试听", self.preview_failure or result.get("error", "合成未完成。"), parent=self.root)
        elif cancelled:
            self.status.set("已停止试听，未导出音频。")
        else:
            self.status.set(f"已试听 {self.preview_played} 句，未导出音频。满意后可点击“开始生成”保存。")
            self.status_label.configure(fg=TEAL_DARK)
        self.play_status.set("可再次试听文本，或播放已导出的句子。")

    def _cleanup_job(self):
        # Only known subdirectories of this app's own current job, after exit.
        for name in ("registry", "audio_work"):
            directory = (self.job / name).resolve()
            if directory.parent != self.job.resolve() or not directory.is_relative_to(self.data):
                continue
            try:
                shutil.rmtree(directory)
            except FileNotFoundError:
                pass
            except OSError:
                pass

    def cancel(self):
        if self.process:
            if self.active_mode == "preview":
                self.preview_cancel.set()
                self._stop_audio()
            (self.job / "cancel").touch()
            self.cancel_deadline = time.monotonic() + 5
            self.cancel_button.configure(state="disabled")
            self.status.set("正在停止试听…" if self.active_mode == "preview" else "正在停止，已完成的音频会保留…")

    def _play_available(self):
        selected = self.tree.selection()
        self.play_button.configure(state="normal" if self.active_mode != "preview" and selected and selected[0] in self.files else "disabled")

    def play(self):
        if self.active_mode == "preview":
            return
        selected = self.tree.selection()
        item = self.files.get(selected[0]) if selected else None
        if not item:
            return
        self.stop_playing()
        try:
            winsound.PlaySound(item["file"], winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            self.play_status.set("正在试听选中的音频…")
            self.play_timer = self.root.after(round(item["duration_seconds"] * 1000) + 150, self.stop_playing)
        except RuntimeError:
            self.play_status.set("无法播放，请检查系统音频输出。")

    def stop_playing(self):
        if self.process and self.active_mode == "preview":
            self.cancel()
        self._stop_audio()
        self.play_status.set("选中句子后点击试听，或直接试听文本。")

    def _stop_audio(self):
        if self.play_timer:
            self.root.after_cancel(self.play_timer)
            self.play_timer = None
        winsound.PlaySound(None, 0)
        if self.memory_player:
            try:
                self.memory_player.stop()
            except RuntimeError:
                self.play_status.set("音频设备未能正常停止。")

    def open_folder(self):
        folder = Path(self.output.get()).expanduser()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(str(folder.resolve()))
        except OSError as error:
            messagebox.showerror("无法打开文件夹", str(error), parent=self.root)

    def _callback_error(self, kind, error, trace):
        import traceback
        try:
            self.data.mkdir(parents=True, exist_ok=True)
            (self.data / "app-error.log").write_text("".join(traceback.format_exception(kind, error, trace)), encoding="utf-8")
        except OSError:
            pass
        messagebox.showerror("操作未完成", str(error), parent=self.root)

    def close(self):
        self.stop_playing()
        if self.process:
            (self.job / "cancel").touch()
            stop_process(self.process)
            self._cleanup_job()
        self.save_settings()
        self.root.destroy()


def launch(runtime=None, data_dir=None):
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (OSError, AttributeError):
        pass
    root = tk.Tk()
    NarratorApp(root, runtime, data_dir)
    root.mainloop()
