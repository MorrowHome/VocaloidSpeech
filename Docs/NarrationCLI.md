# 命令行生成配音旁白

在 PowerShell 或 CMD 中运行 `E:\Code\VocaloidSpeech\Narrate.cmd`。需要本项目 `.venv` 和本机已安装、可用的 VOCALOID 原生组件；当前电脑的环境已就绪。其他电脑的安装步骤见 README。

## 最常用的三种输入

```powershell
Set-Location E:\Code\VocaloidSpeech

# 文字直接作为参数。
.\Narrate.cmd --text "你好，我是洛天依。我们现在就出发。"

# 单篇或多篇 TXT；有空格的路径加双引号。
.\Narrate.cmd examples\narration.txt
.\Narrate.cmd examples\narration.txt examples\narration_numbers.txt

# 文件夹；--recursive 同时读取子文件夹。
.\Narrate.cmd --input-dir examples --recursive
```

这三种输入方式互斥。TXT 默认先尝试 UTF-8（含 BOM），再尝试 GB18030；可用 `--encoding` 显式指定。多个输入文件按路径去重，文件夹输入按路径排序。每篇最多 20,000 个字符，较长文稿请拆成多个文件。

不指定 `--out` 时，在项目 `outputs` 下按时间创建新目录。指定 `--out outputs\my-narration` 时，该目录必须不存在或为空。相对输入和显式输出路径以当前终端目录为准。

## 生成的文件

单篇文稿的输出目录直接包含 `clips`、`combined.wav`、`combined.srt` 和 `manifest.json`。多篇文稿各占一个带编号的子目录；整批运行信息在根目录 `batch.json` 和 `run.jsonl`。

- `clips/001_文字摘要.wav`：按文稿顺序编号的逐句音频。
- `combined.wav`：把该篇所有片段顺序合并，44,100 Hz / 单声道 / PCM16。
- `combined.srt`：按实际片段帧数计算的句级字幕，包含每句自身停顿，未做逐字强制对齐。
- `manifest.json`：每句原文、规范化文本、声库 ID、时长、SHA-256、耗时及增益；合并后记录开始/结束采样帧。
- `batch.json`：整批状态、配置、初始化耗时与结果。
- `run.jsonl`：原生声库选择、参数回读、渲染、已加载组件与窗口采样记录。

默认每个句号、问号、感叹号、省略号或换行结束一个片段，保留句末引号，不拆开 `23.5` 之类的小数。`--split paragraph` 按非空行拆分；`--split none` 整篇作为一个输出片段，内部仍会按原有算法分块合成。

## 调整与检查

```powershell
# 先看实际分句，不加载声库，不创建输出。
.\Narrate.cmd examples\narration.txt --dry-run

# 稍慢、稍长的停顿，合并时额外加 100 毫秒句间静音。
.\Narrate.cmd examples\narration.txt --rate 0.9 --pause-scale 1.1 --gap-ms 100

# 其他声库、专名词典、保留原生音量。
.\Narrate.cmd --text "长乐的天气很好。" --voice v4-meng --lexicon examples\lexicon.json --raw

.\Narrate.cmd --help
```

默认声库 `v4-meng`（洛天依 V4 萌，`BK8H76TAEHXWSKDB`）；可选 `v4-ning`、`v5-ning`、`v5-wan`、`v5-meng`，仅能调用本机已登记的声库。找不到所选声库会报错，不替换角色。韵律固定采用用户选定的 A 方案。

参数范围：`--rate 0.65..1.5`，`--pitch 56..72`（MIDI，默认 63），`--tone-strength 0.5..1.5`，`--pause-scale 0.5..1.8`。`--gap-ms 0..5000` 只控制合并文件额外增加的静音，默认 0；每句已有的标点停顿保留。

默认音量处理仅对每个片段施加固定线性增益，目标 RMS -24 dBFS、峰值上限 -1 dBFS，以便直接试听和剪辑；不使用压缩器、变调或声线模型。`--raw` 关闭增益匹配。`--keep-debug` 保留 `debug` 下的原生 WAV 分块和规则计划。

自定义词典为 JSON，例如 `{"长乐": ["chang2", "le4"]}`，读音需逐字对应。默认规则不能保证所有人名、地名和复杂语境的多音字都正确；词典可指定读音。无法生成的读音会报错，跳过的非朗读符号会显示提示。

## 连续生成与出错处理

一个命令中的所有文稿共享一次原生引擎和词典初始化，每句合成后释放序列，再处理下一句。任务在独立的无窗口工作进程执行，终端实时显示进度，无需打开编辑器。

正常完成退出码为 0；生成错误为非零；整批超时为 124；按 Ctrl+C 为 130。`--timeout` 是整批超时秒数，默认 900，可按文稿长度调大。中断或报错后已完成的 WAV 保留；只有整篇完成才发布 `combined.wav`。原生进程异常退出也会在整批状态中标记失败。程序不自动重跑或覆盖已有目录，重新生成请使用新输出目录。

## 本机实测

命令：`Narrate.cmd --input-dir examples --out outputs\narration-cli-demo`。

2 篇文稿共 7 句，生成 20.7877 秒音频。工作任务用时 5.6978 秒，其中引擎与词典初始化 0.6228 秒；命令完整执行约 6.4 秒。原生日志中 `dse.initialize` 仅出现一次，声库选择和参数回读各 7 次。7 个音频均非静音且无削波；两篇合并 PCM 均与对应逐句音频逐采样一致；167 次工作进程窗口采样未发现可见窗口。

试听位于 `outputs/narration-cli-demo/01_narration/combined.wav` 和 `outputs/narration-cli-demo/02_narration_numbers/combined.wav`。这是离线旁白文件生成，耗时不代表实时 PCM 首包延迟。自然度沿用 A 方案，本阶段未改写四声与语句韵律规则。
