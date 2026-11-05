# 普通话参考来源修正

**用户反馈：相较上一版“大进步”。** 本轮普通话参考修正版作为后续优化的发音对照基线。此反馈确认相对改善，不等同于完整自然度、情绪能力或 APP 发布验收；后续改动需与本轮同文、同声库对照，保住已确认的改善。

用户反馈上一版听起来像外国人说中文。本次核查找到明确的选型疏漏：内部参考音色 `8051` 为 Maria Kasper，上游声音目录主要来自英语 LibriTTS/HiFiTTS 数据。之前使用的是跨语言中文生成，不能以“模型支持中文”推断该音色具有母语普通话韵律。

来源：[上游音色目录](https://github.com/netease-youdao/EmotiVoice/blob/main/data/youdao/text/README.md)、[LibriTTS 英语语料说明](https://www.openslr.org/60/)。英语参考很可能把跨语言韵律带入成品；这不是对全部口音成因的排除结论。

## 实际修正

- `EmotiveTeacher` 默认在加载框架/权重前拒绝英语参考用于普通话质量合成。保留显式复现失败实验的开关，不再把这组音色当作中文情绪基线。
- 改用已经在本机核验的 PaddleSpeech CSMSC/BZNSYP 普通话单人模型。使用完整声学模型及内部参考波形提取连续 F0，**不是**前一轮已淘汰的音素平均音高参数方案。
- 沿用同一原版 V4 萌、相同标定、韵母起点对齐和原生后端；全程纯代码，无编辑器、无声线克隆、无参考波形混音。
- 暂不迁移英语参考的情绪。当前参考为普通话普通朗读权重，不宣称已经实现自然的中文情绪表达。
- 同文案的三种输出匹配总时长与整体音量，便于定位参考来源的差别。APP 默认未切换。

模型来源：[PaddleSpeech CSMSC 示例与官方权重](https://github.com/PaddlePaddle/PaddleSpeech/tree/develop/examples/csmsc/tts3)。原始模型、图裁切/声学输出、声码器及权重哈希沿用此前研究记录；本次没有下载新模型。

## 实际音频

`outputs/mandarin-reference-fix-v1/` 保存两组新 V4 萌 WAV 及对照。

1. “你终于来了！我还以为你不会来了。” [上一版跨语言参考 → 本轮普通话参考修正](../outputs/mandarin-reference-fix-v1/clips/exclamation_rejected_then_mandarin.wav)
2. “别着急，我会一直陪着你。你可以慢慢告诉我。” [上一版跨语言参考 → 本轮普通话参考修正](../outputs/mandarin-reference-fix-v1/clips/dialogue_rejected_then_mandarin.wav)

`*_mandarin_v4.wav` 为单独的新输出；`*_rules_then_rejected_then_mandarin.wav` 按“原规则、上一版跨语言实验、本轮普通话参考修正”排列。每段间隔 650 ms。

`report.json` 记录来源语言、模型、声库、实际曲线、时值、转写、音频哈希和计时。两段新参考及最终 V4 音频均转写正确、无削波、使用目标原版声库。它们不能替代自然度与口音试听验收；本次结论是已修正可确认的参考语言错误，不宣称所有口音问题已解决。

## 复现与检查

在已有研究环境、CSMSC 权重、原生标定及 ASR 资源就绪时：

```powershell
.\.research\fs2-env\Scripts\python.exe scripts/render_mandarin_transfer.py --out outputs/mandarin-reference-new
.\.research\fs2-env\Scripts\python.exe -m unittest discover -s tests -p test_prosody_transfer.py -v
```

可通过 `--case exclamation` 或 `--case dialogue` 限定文案，不重复渲染其他控制组。输出必须使用新目录，避免覆盖历史试听。保留所有失败实验的音频与参数，作为之后的回归对照。

后续小范围实验见 [V4 萌辅音时长校准](ConsonantTiming.md)。本轮认可的音频仍是对照基线，辅音候选未替换默认方案。
