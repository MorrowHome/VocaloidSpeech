"""The source project's complete voice parameters, without editor automation."""

from dataclasses import asdict
import tkinter as tk
from tkinter import messagebox, ttk

from reference_rules.prosody import STYLE_PRESETS
from reference_synthesis import reference_settings

FIELDS = (
    ("pitch_shift", "整体音高（半音）", int, -12, 12),
    ("rate", "语速（越大越快）", float, .6, 1.6),
    ("tone_strength", "语调起伏", float, .3, 2), ("energy", "力度与响度", float, .4, 1.8),
    ("breath", "气声", int, 0, 100), ("vibrato", "尾音颤动", int, 0, 100),
    ("pause_scale", "标点停顿倍率", float, .3, 1.8),
    ("pitch", "一声基准 MIDI", int, 36, 84), ("tone2_pitch", "二声基准 MIDI", int, 36, 84),
    ("tone3_pitch", "三声基准 MIDI", int, 36, 84), ("tone4_pitch", "四声基准 MIDI", int, 36, 84),
    ("tone5_pitch", "轻声基准 MIDI", int, 36, 84), ("pbs", "弯音范围", int, 1, 12),
    ("seed", "随机种子", int, -2147483648, 2147483647), ("bpm", "BPM", float, 30, 300),
    ("resolution", "时间分辨率", int, 96, 1920), ("numerator", "每小节拍数", int, 1, 16),
)
STYLE_HINTS = {"read": "均衡的语速与语调。", "news": "语速稍快，语调更收敛。",
    "sweet": "音高偏高，语速稍慢。", "soft": "音高偏低、语速较慢，增加气声。",
    "story": "语速稍慢，保留较大的语调变化。", "drama": "加强重音、响度与语调变化。",
    "robot": "收窄语调，减弱表情变化。"}


def show_voice_settings(parent, current, apply):
    initial = dict(current)
    style = initial.pop("style", "read")
    options, composition = reference_settings(style, initial)
    values = {**asdict(options), **composition}
    window = tk.Toplevel(parent)
    window.title("声音与风格设置")
    window.transient(parent)
    scale = max(1., window.winfo_fpixels("1i") / 96)
    width = min(round(600 * scale), round(window.winfo_screenwidth() * .9))
    height = min(round(710 * scale), round(window.winfo_screenheight() * .85))
    window.geometry(f"{width}x{height}")
    window.configure(bg="#FFFFFF")
    window.grab_set()
    bottom = ttk.Frame(window, padding=14)
    bottom.pack(side="bottom", fill="x")
    body = ttk.Frame(window)
    body.pack(fill="both", expand=True)
    canvas = tk.Canvas(body, bg="#FFFFFF", highlightthickness=0)
    scroll = ttk.Scrollbar(body, orient="vertical", command=canvas.yview)
    scroll.pack(side="right", fill="y")
    canvas.pack(side="left", fill="both", expand=True)
    canvas.configure(yscrollcommand=scroll.set)
    content = ttk.Frame(canvas, padding=18)
    item_id = canvas.create_window((0, 0), anchor="nw", window=content)
    content.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.bind("<Configure>", lambda event: canvas.itemconfigure(item_id, width=event.width))
    content.grid_columnconfigure(1, weight=1)
    ttk.Label(content, text="朗读声音设置", font=("Microsoft YaHei UI", 13, "bold")).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 5))
    ttk.Label(content, text="先选风格，再微调。所有风格都保持洛天依 V4 萌声线。",
        wraplength=round(500 * scale), foreground="#607A82").grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 12))
    labels = {key: value["label"] for key, value in STYLE_PRESETS.items()}
    reverse = {value: key for key, value in labels.items()}
    style_var = tk.StringVar(value=labels[style])
    ttk.Label(content, text="风格预设").grid(row=2, column=0, sticky="w", pady=6)
    selector = ttk.Combobox(content, textvariable=style_var, values=list(labels.values()), state="readonly")
    selector.grid(row=2, column=1, sticky="ew", pady=6)
    style_hint = tk.StringVar(value=STYLE_HINTS[style])
    ttk.Label(content, textvariable=style_hint, foreground="#607A82",
        wraplength=round(500 * scale)).grid(row=3, column=0, columnspan=2, sticky="w", pady=(0, 12))
    variables = {}
    advanced = ttk.Frame(content)
    advanced.grid_columnconfigure(1, weight=1)
    for index, (key, label, kind, low, high) in enumerate(FIELDS):
        parent = content if index < 7 else advanced
        row = index + 4 if index < 7 else index - 7
        variables[key] = tk.StringVar(value=str(values[key]))
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", padx=(0, 20), pady=5)
        ttk.Spinbox(parent, textvariable=variables[key], from_=low, to=high,
            increment=.05 if kind is float and high <= 2 else 1, width=18).grid(row=row, column=1, sticky="ew", pady=5)
    row = len(FIELDS) - 7
    enum_fields = (("denominator", "拍号分母", (2, 4, 8, 16), None),
        ("input_mode", "文字输入方式", ("中文文本", "拼音直输"), {"中文文本": "chinese", "拼音直输": "pinyin"}),
        ("normalization", "文字预处理", ("增强数字与时间识别", "参考源码原样"), {"增强数字与时间识别": "enhanced", "参考源码原样": "reference"}),
        ("articulation", "字间衔接", ("连贯朗读（推荐）", "原逐字设置（对照）"), {"连贯朗读（推荐）": "connected", "原逐字设置（对照）": "reference"}))
    for key, label, choices, mapping in enum_fields:
        display = next((label for label, value in (mapping or {}).items() if value == values[key]), str(values[key]))
        variables[key] = tk.StringVar(value=display)
        ttk.Label(advanced, text=label).grid(row=row, column=0, sticky="w", padx=(0, 20), pady=5)
        ttk.Combobox(advanced, textvariable=variables[key], values=choices, state="readonly").grid(row=row, column=1, sticky="ew", pady=5)
        row += 1
    flat = tk.BooleanVar(value=bool(values["flat_notes"]))
    ttk.Checkbutton(advanced, text="平稳音符衔接", variable=flat).grid(row=row, column=0, columnspan=2, sticky="w", pady=(10, 5))
    ttk.Label(advanced, text="五声基准只调对应声调。BPM、拍号、分辨率用于工程时基，\n不会代替“语速”改变朗读速度。", wraplength=round(500 * scale), foreground="#607A82").grid(row=row + 1, column=0, columnspan=2, sticky="w", pady=10)
    advanced.grid(row=12, column=0, columnspan=2, sticky="ew", pady=(8, 0))
    advanced.grid_remove()
    def toggle_advanced():
        expanded = bool(advanced.winfo_manager())
        advanced.grid_remove() if expanded else advanced.grid()
        advanced_button.configure(text="展开高级参数" if expanded else "收起高级参数")
    advanced_button = ttk.Button(content, text="展开高级参数", command=toggle_advanced)
    advanced_button.grid(row=11, column=0, columnspan=2, sticky="w", pady=(12, 4))
    ttk.Label(content, text="应用后点击“试听文本”听当前设置；已导出的文件保留原来的声音。",
        wraplength=round(500 * scale), foreground="#607A82").grid(row=13, column=0, columnspan=2, sticky="w", pady=(12, 0))

    def select_style(_):
        new_options, _ = reference_settings(reverse[style_var.get()])
        style_hint.set(STYLE_HINTS[new_options.style])
        for key, value in asdict(new_options).items():
            if key in variables:
                variables[key].set(str(value))
        flat.set(new_options.flat_notes)
    selector.bind("<<ComboboxSelected>>", select_style)

    def save():
        try:
            result = {key: kind(variables[key].get()) for key, _, kind, _, _ in FIELDS}
            result["denominator"] = int(variables["denominator"].get())
            for key, _, _, mapping in enum_fields[1:]:
                result[key] = mapping[variables[key].get()]
            result["flat_notes"] = flat.get()
            options, composition = reference_settings(reverse[style_var.get()], result)
            apply({**asdict(options), **composition})
        except (ValueError, KeyError) as error:
            messagebox.showerror("参数需要调整", str(error), parent=window)
            return
        window.destroy()
    ttk.Button(bottom, text="取消", command=window.destroy).pack(side="right", padx=(8, 0))
    ttk.Button(bottom, text="应用设置", style="Primary.TButton", command=save).pack(side="right")
