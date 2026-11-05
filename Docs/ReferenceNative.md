# 参考源码调声与纯代码音频生成

用户最新要求：直接采用 `ThirdParty/VocaloidTTS_src` 的规则与预设，增加原生音频导出，保留脚本参数，主要朗读角色扮演 API 返回的文本。该决定取代此前以独立改写韵律为主的优化方向。原 A 算法继续通过 `--prosody rules` 保留。

## 实现边界

`src/reference_rules/pinyin.py`、`prosody.py`、`vsqx.py` 与提供的 MIT 源码逐字节一致。文本、五声基准、重音、节奏与声调曲线仍由这套源码生成。默认在原生适配层增加下述连读修正；原逐字设置通过 `--articulation reference` 保留。声库发现和声音合成使用我们的原生后端；不导入参考工程的 GUI、编辑器桥、托盘或安装扫描模块。

参考源码实际提供 7 种预设：`read` 自然朗读、`news` 新闻播报、`sweet` 甜系撒娇、`soft` 气声耳语、`story` 故事旁白、`drama` 戏剧朗读、`robot` 机械念白。风格先载入预设，再应用显式参数覆盖。

源工程通过 VSQX 作为工作进程内部传输格式，交给 VSM 原生解析器后完成实际 DSE 合成和 WAV 校验。VSQX 生成或解析成功不代表任务完成，只有有效 PCM 音频导出成功才发布结果。

迁移时遇到并处理的差异：

- 源码导出的 `DYN/BRE/BRI/CLE/OPE/GEN/POR` 使用描述名称；本机原生解析器使用 `D/B/R/C/O/G/T`。只转换传输名称，控制值不改写。
- 原生序列使用 480 PPQN。非默认时间分辨率的工程需换算 tick 单位，保留实际时间；直接导入 960 PPQN 曾导致时长翻倍，已修正。
- 原生导入未保留全部旧版 `nStyle`，因此从 XML 读出音符表情并写入原生音符，再合成。原逐字模式沿用上一版本的 Opening 控制取样；连读模式保留各音符原有 Opening，关闭重复的 Accent/Decay/Bend 和原生颤音，避免与显式中文曲线叠加。
- 导入后没有待提交编辑时，`Commit(false)` 可以返回 false 且错误码为 0；这不应被误判为合成失败。

保留了源算法和参数不等于已证明与 VOCALOID4 编辑器完整混音逐采样一致；目前仍以实际试听为准，不宣称自然度已被自动验收。

## 2026-11-05 连读与首尾修正

用户反馈字间断续、首尾字异常。实际对照发现：源 DYN 在每字开头/结尾大幅衰减，上一字的 `end + 10` 收尾点还会落进下一字；我方将这些描述控制器转换为原生可识别 ID 后，这些逐字门控确实参与了合成。源码一致不能证明本机导入结果与视频中的 V4 效果一致。

默认 `--articulation connected` 在 `reference_articulation.py` 中作以下合成前适配，三个原始模块不修改：

- 以重音、力度生成连续音量包络，取消每字降到低电平的门控；标点的音符间隔保留。
- `flat_notes` 开启时，将原 MIDI + PIT 的目标音高重编码到共同音符基准，减少原生音符滑动与 PIT 补偿同时变化的干扰。各原控制点的目标重编码误差小于 0.2 音分；这不是对实际声波 F0 的误差保证。必要时内部 PBS 可扩大到原生支持的 24，源用户 PBS 的声调剪裁语义先保留。极端自定义跨度超过可表示范围时保留原音符，诊断中写明原因。关闭 `flat_notes` 可保留逐声音符。
- 增加 180 ms 预发音空间和 220 ms 释放空间。当前实测修正前 WAV 从非零采样直接起步，修正后首尾回到静音，保留起始辅音提前发声的空间。
- 不做 PCM 拼字、变调或 AI 处理；仍为同一 V4 萌原生 DSE 合成。

同文对照及角色对白位于 `outputs/articulation-v2-demos`，`samples.json` 记录配置，`debug` 保留适配后的真实工程。包络/边界检查属于客观工程检查，不能代替自然度试听验收。原 A 继续由 `--prosody rules` 保留。

## 脚本调用

2026-11-05 参数响应修正：用户记录显示各风格已传入后端，但原音量匹配将所有力度归一到 -24 dBFS，原“语调起伏”主要改变微小句调，颤音上限仅约 0.24 半音且只对较长音节生效。“一声基准”只影响一声字，BPM/拍号/分辨率也不是实际语速。

当前连贯模式的修正如下；三个参考模块保持原文件，原逐字模式保留旧响应：

- 新增 `pitch_shift` / `--pitch-shift`，整数 -12..12，整体移动全部音节，0 保持原调。GUI 常用项置顶，高级项保留分声调 MIDI。
- 语调起伏以 1.35 为原自然朗读基准，对显式 PIT 偏移进行响应更明显的缩放；增大时用连续软限幅保留原有一八度内的落调余量，避免产生更深的陡降。
- 尾音颤动增加 `0.6 * (vibrato / 100)^2` 半音以内的平滑起落变化；较高取值可作用于更短音节。低取值保持轻微效果，原生歌唱颤音仍关闭，变化全部由 PIT 完成。
- 匹配音量的目标改为 `-24 + 20log10(energy / 1.25)` dBFS，并保留 -1 dBFS 峰值上限；默认自然朗读不变，柔和/强调可保留响度差异。`--raw` 保留原生音量，原 A 不变。
- 气声控制已通过实际 PCM 对照确认变化，未替换原库发声；它不能提供完全无声耳语。工程时基等项收进高级设置并解释用途。

同文单变量对照位于 `outputs/voice-controls-before`、`outputs/voice-controls-after`。后者包括三段风格预设，`parameter-check.json` 记录真实 WAV 的响度及首元音基频比例。参数改变与自然度验收分别判断。已有导出文件不随设置变化，需“试听文本”或重新导出。

桌面入口现为 `dist/天依旁白-参数修正版/天依旁白.exe`。底部“试听文本”无需导出文件夹，优先读取选区，否则按全文分句。隐藏工作进程沿用同一参考调声和原生声库，从原生 PCM 缓存读取音频到内存，经匿名管道传回界面，再由 WinMM 播放；该路径不调用 WAV 导出接口，不创建应用层 WAV。引擎内部临时缓存仍存在，不能声称完全不写磁盘。停止按钮取消后续合成并释放播放缓冲，不改变已经导出的文件。

`scripts/validate_preview.py` 使用真正的 pythonw 或打包 GUI 工作进程，验证没有 output 字段时的双句 PCM 传输、包内 V4 萌身份、无应用层 WAV、无可见工作窗口。单元检查另覆盖传输截断、长度限制、缓冲生存期及停止/队列取消。

绿色包内 `天依旁白.exe` 是桌面界面，`天依旁白CLI.exe` 是真实命令行入口。二者共用包内运行环境、声库和引擎，不需要另装 Python。

```powershell
# 直接朗读文本，使用全部源算法和“甜系撒娇”预设。
& ".\dist\天依旁白-参数修正版\天依旁白CLI.exe" --text "今天终于见到你了，真开心！" --style sweet --pitch-shift -3 --out outputs\turn-001

# 读取角色扮演程序写出的结构化请求。
& ".\dist\天依旁白-参数修正版\天依旁白CLI.exe" --request-json examples\roleplay.json --out outputs\turn-002

# 原 A 算法兼容入口。
.\Narrate.cmd --text "你好，我是洛天依。" --prosody rules --out outputs\legacy-A
```

源代码运行仍可用 `Narrate.cmd`。默认每句一个 WAV，文件名保留句子原文，另生成整篇合并 WAV、句级 SRT 与 `batch.json`。`--split none` 可将一条角色台词作为一个输出片段；`--filename-mode indexed` 保留旧版编号摘要命名。

脚本参数包括 `--style`、`--pitch`、`--tone2-pitch`、`--tone3-pitch`、`--tone4-pitch`、`--tone5-pitch`、`--rate`、`--tone-strength`、`--energy`、`--pause-scale`、`--breath`、`--vibrato`、`--seed`、`--pbs`、`--flat-notes/--no-flat-notes`、`--bpm`、`--resolution`、`--numerator`、`--denominator`、`--input-mode`、`--normalization`、`--articulation`，同时保留输入文件/文件夹、声库、词典、拆分、音量、诊断、超时等现有参数。完整范围通过 `--help` 查看。

`--normalization enhanced` 为默认值，增加时间、日期、数字等朗读预处理；`--normalization reference` 完全沿用参考源码的文本预处理。文字预处理与连读适配分别选择。`--input-mode pinyin` 保留声调数字/标记和 `ni3|n_i` 音素覆盖，用于修正专名读音。

JSON 结构只包含 `text`、可选 `voice`、`style`、`options`。`options` 的键使用源 `VoiceOptions` 的字段名或组合参数，例如 `tone2_pitch`、`tone_strength`、`breath`、`seed`、`bpm`、`input_mode`。显式命令行参数优先于 JSON；JSON 优先于风格默认值。

## 接角色扮演 API

上游 API 负责生成台词，将需要朗读的文本放入 `text`，并可选择一个预设。语音工具不调用大模型、不训练声线、不使用参考 TTS 音频。若不希望括号动作描写或 Markdown 被读出，上游应把台词与动作分开，只把台词传入 `text`；当前不会猜测并删除台词内容。

```python
import json
from pathlib import Path
import subprocess

exe = Path(r"E:\Code\VocaloidSpeech\dist\天依旁白-参数修正版\天依旁白CLI.exe")
request_path = Path("turn.json").resolve()
output = Path("voice-turn-001").resolve()  # 每次使用新的输出目录。
request_path.write_text(json.dumps({
    "text": "别担心，我会一直陪着你。",
    "style": "soft",
    "options": {"rate": 0.95, "breath": 35, "vibrato": 6},
}, ensure_ascii=False), encoding="utf-8")
subprocess.run([str(exe), "--request-json", str(request_path), "--out", str(output)],
    check=True, creationflags=subprocess.CREATE_NO_WINDOW)
result = json.loads((output / "batch.json").read_text(encoding="utf-8"))
audio_files = [s["file"] for d in result["documents"] for s in d["segments"]]
```

这是本地文件合成接口；对话系统可以按回合调用，并从清单读取真实音频路径。每个命令内会复用同一个原生引擎。
