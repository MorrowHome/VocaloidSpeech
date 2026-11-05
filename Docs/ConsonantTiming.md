# V4 萌辅音时长校准实验

本轮基于已认可的普通话参考版本 `8488abf`，只研究声母衔接。**未替换 APP 默认方案，也未确认整体听感改善。** 两段认可的 WAV 保持原样；新候选继续由原版 V4 萌声库 `BK8H76TAEHXWSKDB` 通过原生 DSE 输出，无编辑器窗口、无参考波形混音。

## 障碍与测量方法

`probe_native_timing.py` 在实际渲染认可的谱面后读取音素时序。14 个音符的 `numPhonemePosition`、`numOriginalPhonemePosition`、`consonantOffset` 均为 0，因此当前 DSE 路径没有提供可用的音素时间表。没有将 API 成功返回、DLL 初始化或工程文件当作合成成功。

改用同一声库实际渲染 13 个拼音、每个拼音 5 个 Velocity（32、48、64、80、96），从真实 PCM 测量噪声起点到稳定浊音的时长。测量使用相对 RMS 阈值与 5 ms 网格，排除前一韵母的连续浊音。结果显示 Velocity 对不同音节的响应差异明显，不能统一换算。

这不是完整的音素对齐器：只对可辨认的 `f/h/s/sh/x` 无声摩擦段尝试校准；浊声声母、塞音/塞擦音的静音闭塞、不稳定边界、不足或不单调的校准曲线均保持原参数。参考来自相同的已核验 CSMSC 普通话模型，在内存中分析，不导出参考语音。

## 有限结果

- “你终于来了！我还以为你不会来了。”只修改“还”的 Velocity：64 → 56；PIT、DYN、音符位置/时长、停顿、声库均保持一致。
- “还”的目标无声段约 114.7 ms，原生基线约 100 ms，候选约 110 ms；测得误差从 14.7 ms 降至 4.7 ms，稳定浊音起点未偏移。该测量受 5 ms 分辨率及基频分析边界影响，不代表精确的人工音素标注。
- 新 WAV 转写正确（CER 0）、无削波，F0 相关系数约 0.9991。音高与转写仅用作退化检查，不是自然度评分。
- “别着急，我会一直陪着你。你可以慢慢告诉我。”没有达到可靠修改条件的音节，直接保留认可的基线，没有重复合成相同音频。
- 全程监测未发现合成进程的可见顶层窗口；这属于采样检查，不是对所有系统窗口的穷尽证明。

实际试听：[认可基线 → 辅音候选](../outputs/consonant-timing-v1/clips/exclamation_baseline_then_candidate.wav)，中间间隔 650 ms。幅度很小，**不能据此宣称整体更自然或更有感情**；候选继续独立保留，默认版本不切换。

`outputs/consonant-timing-v1/report.json` 保存逐字测量、预测与实际误差、音频哈希、转写和回归结果。校准原始音频在 `outputs/consonant-calibration-v1/`；`v2` 只重分析该录音，未重复渲染。探针记录在 `outputs/native-timing-probe-v1/`。

## 复现

需要现有研究环境、已核验普通话权重、原版声库与原生运行库。所有输出目录必须使用新名称，避免覆盖历史音频。

```powershell
# 首次实际渲染校准；一次渲染包含全部测试音节
.\.research\fs2-env\Scripts\python.exe scripts/calibrate_consonants.py --out outputs/consonant-calibration-new

# 仅测量/规划时添加 --measure-only，不初始化原生引擎
.\.research\fs2-env\Scripts\python.exe scripts/evaluate_consonant_timing.py --calibration outputs/consonant-calibration-new/report.json --out outputs/consonant-timing-new

.\.research\fs2-env\Scripts\python.exe -m unittest discover -s tests -p test_consonant_timing.py -v
```

修正只允许在默认 64 的 ±24 范围内插值。预测误差改善须至少 12.5 ms，实际重新合成后须改善至少 10 ms，且稳定浊音起点偏移不超过 12.5 ms；还需通过原有 F0、转写和削波检查。任一门槛失败则不发布该句候选，不通过反复试参追逐指标。其他声库或引擎版本必须重新校准，不复用此曲线。
