# VocaloidSpeech：命令行旁白工具

当前质量研究采用 [经过普通话来源核实的完整韵律参考](Docs/MandarinReferenceFix.md)，最终仍由原版 V4 萌发声，纯代码无编辑器。此前英语参考音色的跨语言情绪实验已因口音问题停用，情绪控制暂缓；APP 继续使用现有默认。[FastSpeech 2 均值参数实验](Docs/FastSpeech2Experiment.md) 也未通过用户试听，停止推荐。

Git 仓库保存源码、测试、文档、配置示例和附带 MIT 许可证的参考工程。商业声库及引擎、安装登记数据、绿色构建包、生成音频、开发环境和研究副本保留在本机，不纳入版本控制；`dist/`、`outputs/` 中的试听及构建链接对应本机生成的产物。

当前绿色版：`dist/天依旁白-参数修正版/天依旁白.exe`。新增整体音高 `pitch_shift`，修正力度被统一音量抵消、语调/颤音范围过弱的问题。常用声音项置顶，工程时基收进高级设置。输入文字后点击“▶ 试听文本”可听当前参数，无需导出路径；“播放选中音频”仍播放之前导出的文件。试听经内存通道播放，引擎仍有临时缓存。见 [参数修正与原生合成](Docs/ReferenceNative.md)。

## 当前新版：V4 萌连读修正 + 原生音频导出

按用户最新决定，采用提供的 `VocaloidTTS_src` 调声算法与全部参数，默认 V4 萌。`pinyin.py`、`prosody.py`、`vsqx.py` 与原源码逐字节一致；通过原生解析器直接合成音频，不打开编辑器。保留源码全部 7 种风格和五声、气声、颤音、力度、种子、BPM/拍号等参数，旧 A 用 `--prosody rules` 兼容。

新版绿色目录为 `dist/天依旁白-参数修正版`：`天依旁白.exe` 是桌面应用，`天依旁白CLI.exe` 是供脚本调用的命令行程序，共用内置运行环境与声库。旧目录保留作历史对照。

```powershell
Set-Location E:\Code\VocaloidSpeech
.\Narrate.cmd --text "今天终于见到你了，真开心！" --style sweet
.\Narrate.cmd --request-json examples\roleplay.json

# 绿色版不依赖 Python，适合角色扮演 API 的下游脚本。
& ".\dist\天依旁白-参数修正版\天依旁白CLI.exe" --request-json examples\roleplay.json --out outputs\turn-001
```

APP 内点击“声音与风格设置”可选择预设和调整完整参数，主窗口右下角“开始生成”自动导出逐句音频，支持内置试听。CLI 默认也按句子原文命名，重名和 Windows 非法字符自动处理。

[完整参数与角色扮演 API 调用示例](Docs/ReferenceNative.md)。下面的旧版记录保留作历史对照；新版自然度仍需实际试听，不以源码一致或 PCM 非静音代替听感验收。

## Windows 桌面绿色版

完整目录在 `dist/天依旁白-绿色版`，入口为 `天依旁白.exe`；压缩包为 `dist/天依旁白-绿色版.zip`。完整解压后双击 EXE 即可输入文本、选择保存位置并逐句导出，支持软件内试听与停止播放，也可以合并整篇。包内含 Python/Tk、原生引擎、VC++ 运行环境和完整复制的洛天依 V4 萌数据，不要求另下声库或编辑器。

桌面版的文件名直接使用句子原文，不加编号、不按摘要截短；Windows 禁用的字符替换为全角，重名添加 `（2）`，超长路径按限制处理并保留完整生成记录。默认仍为 V4 萌 + A 方案，44.1 kHz / 单声道 / PCM16 无损 WAV，本阶段未为提速简化合成规则。

本机已完成进程私有登记、包内声库/DLL 路径和不使用 Python 安装环境的实际音频验证。全新 Windows 机器尚未验证；GUI 检查期间用户按 Esc 停止自动操作，内置试听的手动点击验收未完成。原生组件状态沿用前期记录，不声称已经证明未修改的官方零售环境可零配置运行。详见[绿色版使用说明](Docs/DesktopQuickStart.txt)与[运行资源及验证范围](Docs/DesktopDependencies.md)。

源码构建：安装 `requirements-build.txt`，先运行 `scripts/prepare_portable_resources.py --out outputs/portable-resource-stage` 复制本机资源，再运行 `scripts/build_desktop.py --out dist/天依旁白-绿色版 --zip`。已有资源目录勿重复覆盖。

## 命令行工具

直接在终端输入文字或 TXT 文稿，默认用**洛天依 V4 萌 + 用户选定的 A 方案**生成旁白。每句一个 WAV，同时生成整篇 `combined.wav`、句级 `combined.srt` 和结果清单。支持多个文件或整个文件夹，整批复用一个原生引擎和词典。

本机环境已就绪，可以直接运行：

```powershell
Set-Location E:\Code\VocaloidSpeech

# 直接输入文字；不指定 --out 时自动创建新的输出目录。
.\Narrate.cmd --text "你好，我是洛天依。欢迎来到今天的故事。"

# 读取一篇文稿。
.\Narrate.cmd examples\narration.txt

# 批量读取文件夹中的 TXT。
.\Narrate.cmd --input-dir examples

# 调整语速，指定新的输出目录。
.\Narrate.cmd examples\narration.txt --rate 0.9 --out outputs\my-narration
```

只查看分句用 `--dry-run`；完整参数见 `.\Narrate.cmd --help` 和[命令行说明](Docs/NarrationCLI.md)。输出目录必须是新目录或空目录，避免覆盖已有成果。

本机实际批处理：2 篇、7 句、20.79 秒音频，合成任务用时 5.70 秒，包含一次 0.62 秒的引擎与词典初始化；命令完整执行约 6.4 秒。这是离线文件生成耗时。样例：[故事旁白](outputs/narration-cli-demo/01_narration/combined.wav)、[数字与天气](outputs/narration-cli-demo/02_narration_numbers/combined.wav)、[运行清单](outputs/narration-cli-demo/batch.json)。

## 原生中文规则合成

第二阶段已实现：输入中文文本，自动生成普通话读音、四声/连续变调、时长和语句韵律，直接调用本机 VOCALOID 原生 DSE 输出 WAV/PCM。**默认声库为洛天依 V4「萌」**，组件 `BK8H76TAEHXWSKDB`。

全程纯代码无界面；没有编辑器自动化、AI 克隆、生成式语音、参考 TTS 或训练流程。V5 声库可选，V3 按用户要求暂缓。签名状态沿用第一阶段记录，不再阻塞当前工作。

**质量修正：**已修复原生音符表情字段错位导致 Opening=0、误开端点弯音的问题。按实际 A/B 选择，默认采用 A（本项目规则 + 修正后的原生参数）。[原因与对照记录](Docs/QualityFix-20261105.md)

## V4 萌试听

当前试听使用修正后的参数。试听版仅增加固定线性增益，整体 RMS 约 -24 dBFS，峰值上限 -1 dBFS；原生 WAV/PCM 保留，未变调、改共振峰或重新合成。旧 `outputs/phase2` 音频仅作为历史对照。

- [日常朗读，5.78 秒](outputs/quality-fix/01_layout_fix.listen.wav) · [原生 WAV](outputs/quality-fix/01_v4_meng_layout_fix.wav)
- [疑问与连读，7.22 秒](outputs/quality-fix/03_questions.listen.wav) · [原生 WAV](outputs/quality-fix/03_v4_meng_layout_fix_questions.wav)
- [数字与叙事，19.12 秒](outputs/quality-fix/04_story.listen.wav) · [原生 WAV](outputs/quality-fix/04_v4_meng_layout_fix_story.wav)
- [可选 B：参考工程规则，同文对照](outputs/quality-fix/02_reference_rules.listen.wav)

[阶段二实现说明](Docs/Phase2.md) · [当前主试听与验证汇总](outputs/quality-fix/accepted-profile.json) · [A/B 音量对照记录](outputs/quality-fix/comparison.json)

## 环境安装与底层 CLI

需要 Windows x64、Python 3.11+ x64，及本机已经可用的原生组件/中文声库。当前适配 `vdm.dll` / `vsm.dll` / `dse.dll` 6.1.0.1；默认安装目录为 `D:\POCALOID5ESV\Editor`。

```powershell
Set-Location E:\Code\VocaloidSpeech
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 日常旁白使用 Narrate.cmd；下面的 run_speech.py 用于原生 PCM 和规则诊断。

# 默认 V4 萌；输出实际 WAV、裸 PCM、逐字规则计划和运行日志。
.\.venv\Scripts\python.exe -X utf8 scripts/run_speech.py --text "你好，我想买一把雨伞，不是一本书。" --output outputs/my-reading.wav

# UTF-8 长文本，自动分块后顺序接成完整 WAV。
.\.venv\Scripts\python.exe -X utf8 scripts/run_speech.py --text-file input.txt --output outputs/my-story.wav

# 语速、基准音高和停顿；pitch 使用 MIDI 数字。
.\.venv\Scripts\python.exe -X utf8 scripts/run_speech.py --text "别着急，慢慢说就好。" --rate 0.9 --pitch 63 --pause-scale 1.1 --output outputs/my-slow-reading.wav

# 可选声库。
.\.venv\Scripts\python.exe -X utf8 scripts/run_speech.py --voice v5-ning --text "今天天气很好。" --output outputs/my-v5-reading.wav
```

声库选项：`v4-meng`（默认）、`v4-ning`、`v5-ning`、`v5-wan`、`v5-meng`。显式 `--voice-id` 可指定已登记的中文声库组件 ID；找不到就报错，不替换其他声库。

韵律选项：`--prosody rules` 为用户选择的 A，也是默认值。`--prosody reference` 为本地 VocaloidTTS 的 MIT 规则转接方案；仍是纯代码原生合成，不启动其编辑器流程。rules 的默认音高中心为 MIDI63；reference 的默认一声锚点为 MIDI67。

`--rate` 为 0.65–1.5，`--pitch` 为 MIDI 56–72，`--tone-strength` 为 0.5–1.5，`--pause-scale` 为 0.5–1.8。默认进程超时 120 秒，可用 `--timeout` 调整。每次使用新的输出名，程序拒绝覆盖已有音频或证据文件。

只查看计划：

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/run_speech.py --text "你好，我们一起出去走走吧。" --plan-only --output outputs/inspect-reading.wav
```

这只生成 `.plan.json`，不代表已经合成音频。

自定义专名/多音字：`--lexicon my-lexicon.json`，例如 `{"长乐": ["chang2", "le4"]}`。读音必须逐字对应，声调为 1–5。无法识别的汉字/音素会提示补充词典，不能保证所有专名都能自动消歧。

## 已实现的规则

- 普通话四声、半三声/完整三声、轻声及其前调相关音高。
- “一/不”变调、三声词内/跨词连读、A一A/A不A、常见轻声词和重叠式。
- 词典多音字、数字、日期、时间、百分数、摄氏温度；混合拉丁字母按中文近似字母名拼读。
- 轻声缩短、句末延长、标点停顿、长句呼吸边界、陈述/一般疑问/特殊疑问/选择疑问/感叹的句子包络。
- 原生 PIT/PBS/DYN 曲线，关闭歌唱式颤音与音符弯音；长文本分块合成和完整 PCM 校验。

```mermaid
flowchart LR
    T[中文文本] --> F[词典读音与规则变调]
    F --> P[时长、四声及语句曲线]
    P --> N[原生音符、音素、PIT/PBS/DYN]
    N --> D[VOCALOID DSE 无界面合成]
    D --> A[实际 WAV、PCM 和诊断]
```

这是可调整的规则朗读基线；复杂语境的重音、可选三声分组、儿化和多音字仍有改进空间。自然度与角色音色以实际试听为准。

## 验证与复现试听

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v

# 在新目录重新生成清单中的所有试听，包括 V4 主试听和 V5 对照。
.\.venv\Scripts\python.exe -X utf8 scripts/render_speech_demos.py --output-dir outputs/new-demos
```

40 项单元检查通过，覆盖规则、ABI、文件输入、分句、PCM 合并与字幕时间、音量匹配、进程退出状态。原生接口另有参数回读，批处理实测确认 DSE 仅初始化一次、7 句均非静音且无削波、合并 PCM 与逐句音频一致。19.12 秒叙事另已完成同进程两块合成。听感不由这些检查代替，仍需实际试听。

底层 `run_speech.py` 的产物：`.wav` 是未经试听增益处理的原生音频，`.pcm` 是相同采样的 44,100 Hz / 单声道 / s16le 裸数据，`.plan.json` 记录逐字读音/变调/时长/曲线，`.jsonl` 是原生执行证据，`.parts` 保留各块 WAV。`Narrate.cmd` 默认以固定线性增益匹配试听音量，`--raw` 可保留原生音量；音高和音色合成参数沿用 A。

当前是离线朗读 CLI。网络 PCM 流、首包延迟、情绪模板和 Unity 6 接口尚未实现，不将整段导出速度当作这些能力。

第一阶段的固定音符原型仍可使用 `scripts/run_phase1.py`，原始调查与实测记录保留在 [Phase1Findings](Docs/Phase1Findings.md)。第三方来源见 [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES.md)。
