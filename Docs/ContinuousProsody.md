# 完整韵律迁移质量实验

**更新：EmotiVoice 8051 参考方案未通过用户试听，听感类似外国人说中文，已停用。** 8051 对应 Maria Kasper，来自英语 LibriTTS/HiFiTTS 声音目录。它能够输出中文，不等于参考说话人具有经过核实的母语普通话表现。前述转写与 F0 指标不能排除口音；本轮来源核查和修正见 [普通话参考修正](MandarinReferenceFix.md)。以下 EmotiVoice 情绪样本保留为失败实验记录，不再作为质量基线。

## 当前决定

停止以 FastSpeech 2 音素平均音高作为质量主线。完整曲线、实测标定和音素时序适配的机制继续研究，参考来源已切换为普通话训练数据。原 EmotiVoice 方案失败在参考选型，当前先稳定普通话基线，情绪条件暂缓。最终音频只由原生 DSE 与原版声库生成；参考波形不混入成品，不做声线克隆或音频换声。

这一版**允许内部生成参考 PCM**，优先验证质量上限。它取代前一轮“为省掉参考音频而丢弃字内音高信息”的实验选择。直接参数预测留待取得足够细、经过训练的韵律预测器后再评估；不把模型可初始化、可出音或预测耗时短当作质量通过。

```mermaid
flowchart LR
    T[文本与情绪] --> M[中文情绪模型]
    M --> A[内部 PCM 与模型音素时序]
    A --> P[连续音高与元音重音分析]
    P --> C[实测标定与韵母起点对齐]
    C --> V[原生 DSE 与原版 V4 萌]
    V --> W[最终 PCM 或 WAV]
```

## 前版为何不能作为质量方案

前版预测器仅提供每音素平均音高，没有完整字内曲线；训练集的反归一化统计也未随公开 ONNX 包提供。用固定比例把归一化数值转换成 MIDI，不等于得到真实 F0。参数传输、出音和识别正确，都不能证明自然度合格。用户已明确否定该版听感。

进一步的原生对照还发现：音符按整字起点放置，会与原生发声的韵母起点不一致。本次两个普通话控制样本中，改用韵母起点后，有声时段覆盖分别从约 71%/81% 提高到 97%/94%。这是同一参考、同一声库上的时序对照，不是换声库的结果。

## 已完成的实现

- `src/prosody_transfer.py`：用 Praat/Parselmouth 分析连续有声 F0，保留真实曲线；在无声区插值，不把 0 Hz 转成音高。声母/韵母时序、软词界及硬标点分别映射到原生音符。元音中心强弱控制缓慢的重音包络，避免把波形中已有的辅音衰减再次乘入 DYN。
- 原生标定：在本机 V4 萌上测量 6 个稳定音，音高偏差中位数约 -3.39 音分；DYN 响应约 0.186 dB/单位。映射使用这些实测值，不再猜测归一化音高等于多少 Hz。
- `src/emotive_teacher.py`：接入 [网易有道 EmotiVoice](https://github.com/netease-youdao/EmotiVoice) 的中文情绪条件、完整声学生成及模型时序。内部参考说话人使用公开模型中的 8051，不读取或训练洛天依数据；最终声库固定为 `BK8H76TAEHXWSKDB`。
- 所有情绪共用由中性参考确定的音域移动和语速比例，保留模型产生的情绪间音高/节奏差异。不会对每个情绪分别重新居中从而抹掉差异。本轮试听统一匹配整体响度，以便比较。
- 默认 APP 与现有规则前端保持原样；新实现当前只通过独立研究脚本调用。

代码、权重和依赖均隔离在 `.research/`，未加入绿色包或 Git。上游源码保留 Apache-2.0 LICENSE；`SOURCE.json` 保存源码树和权重 SHA256。源码树为 `59f0f36de4db12825f4705dd4e0780d79dd6bb01`；此值是 **Git tree SHA**，不是提交 SHA。生成器严格加载官方权重；风格编码器仅抽出原始 BERT 参数，旧的顺序 position_ids 由当前框架重建，没有修改学习到的权重。

## 音频与证据

第一组文案：“你终于来了！我还以为你不会来了。”

- [原方案之后接新中性方案](../outputs/emotive-transfer-v1/clips/compare_current_then_neutral.wav)
- [新方案中性、开心、悲伤连续试听](../outputs/emotive-transfer-v1/clips/compare_neutral_happy_sad.wav)

第二组文案：“别着急，我会一直陪着你。你可以慢慢告诉我。”

- [原方案之后接新中性方案](../outputs/emotive-transfer-dialogue/clips/compare_current_then_neutral.wav)
- [新方案中性、开心、悲伤连续试听](../outputs/emotive-transfer-dialogue/clips/compare_neutral_happy_sad.wav)

每段间隔 650 ms。各目录 `clips/` 保留单独音频；`report.json` 记录文案、情绪、参数、模型来源、声库、音频哈希、转写及分项计时。`debug/` 保留真实音素时序、F0 分析和送入原生后端的完整参数。内部参考波形未导出成音频文件。

六段情绪音频均通过真实 PCM、无削波及目标声库检查。独立离线 SenseVoice 未提供文案提示或热词，六段内部参考与最终 V4 萌音频均转写正确；原方案和失败的均值方案在前两个控制文案上也能转写正确。因此识别只作丢字/错字检查，不当作自然度或情绪评分。

六段原生有声区相对参考曲线的音高误差中位数约 6.5–8.9 音分，相关系数约 0.994–0.998。这只证明曲线迁移较准确。第二组有声覆盖约 80%–82%，仍低于第一组约 94%；不同模型的软对齐和原版声库的发声差异仍需进一步检查。它们都不能替代主观听感验收，也不证明哭腔、气息等音色特征被完整迁移。

CPU 两线程：内部情绪参考生成约 0.62–1.00 s，原声库渲染约 0.62–0.82 s，分析另计。首次模型加载、独立 ASR 质检和导出不包含在这两项计时里；这些也不是流式首包延迟。当前优先质量，不为省掉几百毫秒而删除完整韵律。

## 开发者复现

当前机器的独立环境为 `.research/fs2-env`。这是研究环境，不要求最终 APP 用户安装它。

```powershell
python -m pip --python .research/fs2-env/Scripts/python.exe install `
  --extra-index-url https://download.pytorch.org/whl/cpu -r requirements-prosody-research.txt
.\.research\fs2-env\Scripts\python.exe scripts/prepare_emotive_teacher.py
.\.research\fs2-env\Scripts\python.exe -m unittest discover -s tests -p test_prosody_transfer.py -v
.\.research\fs2-env\Scripts\python.exe scripts/render_mandarin_transfer.py --out outputs/mandarin-new
```

准备脚本下载官方模型并核验哈希，可能需要较长下载时间；推理不联网。风格 BERT 检查点的优化器状态仅用于准备阶段，推理只加载抽取后的 BERT 参数。

`render_emotive_transfer.py` 当前还复用本机已完成的原生标定和研究 ASR 资源：`outputs/continuous-prosody-v1/debug/native_calibration.json`、`.research/route-review/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17/`。标定由 `scripts/evaluate_continuous_prosody.py` 产生。跨机器必须重新标定，不能把本机 dB/PIT 响应当作所有引擎版本的常数。

旧 `render_emotive_transfer.py` 已默认拒绝跨语言参考；仅为复现失败实验时可显式传入 `--allow-cross-lingual-reference`。旧脚本仍保留 `--text`、`--emotion`、`--rate` 等参数。当前普通话验证入口使用 `render_mandarin_transfer.py`，不提供未经验证的情绪效果。

后续先围绕这条路径改善对齐和检验更多真实角色对白，再考虑接入 APP 与进一步加速。只有后续直接预测器在相同文案上保住完整声调、节奏和原版声库表现后，才替换这一质量基线。
