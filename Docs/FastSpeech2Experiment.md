# FastSpeech 2 直接参数预测实验

**状态：未通过用户试听，停止推荐。** 用户明确反馈 B 比原方案更差。本实验保留供复现和诊断，APP 默认从未切换到它。后续主线及已完成的验证见 [完整韵律迁移](ContinuousProsody.md)。

本轮已通过纯代码将中文输入转换为 FastSpeech 2 预测的时长、音高和能量，再由原生 DSE 与原版洛天依 V4 萌（`BK8H76TAEHXWSKDB`）输出真实 PCM/WAV。没有生成参考语音，没有运行神经声码器，没有启动 VOCALOID 编辑器。APP 默认规则、现有 CLI 和绿色包未替换。

## 模型和推理范围

使用 [PaddleSpeech 官方 CSMSC FastSpeech 2 ONNX 0.2.0](https://paddlespeech.cdn.bcebos.com/Parakeet/released_models/fastspeech2/fastspeech2_csmsc_onnx_0.2.0.zip)，来源见 [官方示例](https://github.com/PaddlePaddle/PaddleSpeech/tree/develop/examples/csmsc/tts3)。它是普通中文朗读权重，不宣称包含情绪条件。

- 原始 ZIP SHA256：`e875e1f2294bea743c547c86f254613f653b15f3f99098ae62add79face8f794`。
- 原图 2,113 个节点，裁出的预测图 1,292 个节点，约 78.2 MB。只保留文本编码器及三个预测器；预测器之后的嵌入、长度展开和频谱解码分支已移除。
- 保留的算子和权重与原图逐字节一致；输出顺序为时长帧数、音素平均音高、音素平均能量。原图节点名与权重归属由准备脚本校验。
- 时长单位为训练声学帧：24,000 Hz / 300 样本，即每帧 12.5 ms。按累计帧边界一次性换算为原生 tick，避免重复换算或逐音素舍入漂移。
- 模型、第三方研究资料和独立 Python 环境放在 `.research/`，不进入 Git 或现有绿色包。研究目录保留 PaddleSpeech 的 Apache-2.0 LICENSE；本轮未打包分发模型。

## 参数如何驱动原版声库

词典读音、轻声和连续变调仍使用现有文字前端，之后由模型预测参数，不添加旧方案的四声曲线或句式音高模板。

每个汉字的声母、韵母预测时长合并成一个原生音符，标点使用模型预测的 `sp` 时长。零时长或无法映射的音节明确报错，不丢字，不用其他发音替代。声母在原生音符内的长度尚未单独标定，Velocity 固定为 64。

公开 ONNX 包不包含训练集的 pitch/energy 反归一化统计。本轮明确使用声库映射值：`MIDI = 63 + 3.5 × 归一化音高预测`，`DYN = 64 + 8 × 归一化能量预测`。这不等于恢复了训练说话人的真实 Hz 或声压。通过各音素目标中心的平滑插值形成 PIT/DYN；静音 token 的音高和能量不参与插值。PBS 按目标范围扩展，无法表示时拒绝合成，不悄悄剪裁音高。

## 对照试听

产物位于 `outputs/fastspeech2-direct-v1/`。每组包含单独的 A/B WAV 和合并试听；合并版先 A 后 B，间隔 650 ms。

- A：APP 当前 `read` 预设及 `connected` 衔接修正，不是旧的 `--prosody rules` 路线。
- B：FastSpeech 2 直接预测 D/P/E，采用同一原版 V4 萌，固定发声参数以当前 read 的基底值为参照。
- 两者都匹配至约 -24 dBFS RMS，无削波。保留各自的时值和停顿，B 明显较快；这项实验比较完整规划方案，不是只改某一个参数。

1. 妈妈说，今天的天气真好。 [A/B 试听](../outputs/fastspeech2-direct-v1/clips/01_statement_AB.wav)
2. 别着急，我会一直陪着你。你可以慢慢告诉我。 [A/B 试听](../outputs/fastspeech2-direct-v1/clips/02_dialogue_AB.wav)
3. 你刚才说什么？我们不是已经约好了吗？ [A/B 试听](../outputs/fastspeech2-direct-v1/clips/03_question_AB.wav)
4. 你终于来了！我还以为你不会来了。 [A/B 试听](../outputs/fastspeech2-direct-v1/clips/04_exclamation_AB.wav)

`samples.json` 记录所有设置、模型哈希、每段音频哈希、音量、时长和计时。`debug/*.prediction.json` 保存真实模型输出，`debug/*.score.json` 保存实际送入原生后端的音符与曲线。`native.jsonl` 记录声库选择、渲染和窗口监测，不包含声库安装凭据。

## 本机结果与限制

CPUExecutionProvider，两个推理线程。四段的预测器计算为 5.76–10.54 ms；B 从参数预测到最终 WAV 的单段处理为 0.762–0.926 s，模型首次加载另计约 0.771 s。原生声库渲染部分为 0.424–0.583 s。它们是离线整段生成的分项计时，不是网络首包延迟或 APP 冷启动计时。

8 次 A/B 渲染均确认实际选择目标声库；进程窗口采样 245 次，未发现合成进程的可见顶层窗口。6 项针对音素映射、时基、静音排除、参数转换和异常输入的测试通过。

最主要的质量限制是音高只有音素均值。插值无法恢复模型没有输出的字内完整四声和情绪细节。本轮没有额外叠加规则来掩盖这一限制，也没有主观认定 B 比 A 更自然。当前权重无情绪输入，因此感叹/安慰文案不是“情绪模型已实现”的证据。

## 复现与脚本参数

在项目根目录运行，已有 Python 3.13 即可创建独立环境：

```powershell
uv venv --python 3.13 .research/fs2-env
python -m pip --python .research/fs2-env/Scripts/python.exe install -r requirements-fastspeech2.txt
.\.research\fs2-env\Scripts\python.exe scripts/prepare_fastspeech2.py
.\.research\fs2-env\Scripts\python.exe -m unittest discover -s tests -p test_fastspeech2.py -v
.\.research\fs2-env\Scripts\python.exe scripts/render_fastspeech2_demos.py --out outputs/fastspeech2-new
```

输出目录必须是新目录，避免覆盖已有试听。网络下载曾遇到包镜像低速/断开，本机最终使用核验 PyPI SHA256 的缓存 wheel 离线安装；运行阶段不联网下载模型。

`render_fastspeech2_demos.py` 支持 `--text`（可重复）、`--rate`、`--pitch-center`、`--pitch-scale`、`--energy-scale`、`--threads`、`--model-dir`、`--engine-dir`、`--expression-dir` 和 `--out`。例如：

```powershell
.\.research\fs2-env\Scripts\python.exe scripts/render_fastspeech2_demos.py `
  --text "你好，我是洛天依。" --rate 1 --pitch-center 63 --pitch-scale 3.5 `
  --out outputs/fastspeech2-custom
```

这会同时输出现有规则与 FastSpeech 2 的原生声库音频。当前依赖本机已登记的 V4 萌及现有原生引擎，不代表 FastSpeech 2 本身包含这些商业资源。
