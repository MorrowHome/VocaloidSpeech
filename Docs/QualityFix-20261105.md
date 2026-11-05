# 朗读效果问题与参数布局修正

默认仍为洛天依 V4 萌；用户在同文、同声库、匹配音量的试听中选择了 **A：原规则方案 + 原生参数修正**。CLI 默认 `--prosody rules`，参考工程方案仅通过 `--prosody reference` 显式选择。

## 实质错误

原生 `VSMNoteExpression` 的真实内存顺序为：五个整数 Accent、Decay、BendDepth、BendLength、Opening，后接一字节 RisePort 和一字节 FallPort。Opening 的偏移是 16，RisePort/FallPort 的偏移分别是 20/21，结构体总大小为 24。

此前 Python 定义错误地把两个布尔字段放在前面。两个结构体的总大小相同，因此仅核对大小无法发现错误。第二阶段设置“开口 127”时，实际把 Opening 写成了 0，把 RisePort 所在字节写成了 127。这会影响发音清晰度和音高连接，是实现错误；不能归因于用户听感或声库能力。

错误来源是把反编译 C# 显示的字段/属性排列误当成实际字段顺序。现已使用安装组件的 CLR 元数据与 `Marshal.OffsetOf` 核实全部四个互操作结构体，快照保存在 `fixtures/native_abi_6_1.json`。启动时校验字段偏移，每个原生分块还会读回首个音符的实际表情参数。

第一阶段仅把原生默认表情缓冲区原样传回，未按错位字段修改，因此原生出声结论仍成立。第二阶段旧试听保留作历史对照，不能再作为修正后的主试听。

## 同输入对照

旧版与 A 使用完全相同的歌词、音符、时长和控制点，score SHA-256 都为 `5b5416eb3709b34c3f2ba52726c3e4e3afe4cb9a4547776c54b9d3cf6b427a49`。A 仅改变原生参数布局；原生读回 Opening=127、RisePort=false、FallPort=false。

B 使用本地 VocaloidTTS 的 MIT 文本/韵律模块，保留其声调音符分档、时值、PIT、动态及起音风格，再通过相同原生后端渲染。没有调用其 GUI、编辑器桥或 VSQX 写入器。部分连续 OPE/GEN 控制没有直接对应的本机 API，记录为未映射，不宣称完全复刻编辑器输出。

两段以固定增益匹配整体 RMS 音量，避免把单纯响度差当成质量差。用户选择了 A，故保留 A 为默认；这只表示相对偏好，不等于整体自然度已验收。

修正后的主试听位于 `outputs/quality-fix`：

- `01_layout_fix.listen.wav`：日常，5.78 秒。
- `03_questions.listen.wav`：疑问与连读，7.22 秒。
- `04_story.listen.wav`：数字与叙事，19.12 秒，两块连续合成。

原生 WAV/PCM、计划、运行日志和试听增益结果分别保留，索引为 `accepted-profile.json`。32 项检查已通过，其中新增的是外部 ABI 字段偏移、参数写入和参考前端转接的一致性；测试数量不能代替自然度试听。

## 参考工程差异

即便修复接口错误，我原先的规则也与本地参考工程不同：基准音高、声调音域、语速、音节间平滑、音符分档和动态包络都经过了简化。同一句参考方案为 7.20 秒，原规则为 5.78 秒，不能据“都有四声”认定表现相同。本轮保留这个可切换对照，不再未经试听替换用户更喜欢的 A。

## VvTalk 调查

[VvTalk](https://github.com/GalaxieT/VvTalk) 本次阅读基于提交 `4c8f7c047a9dd864750f636f4010a8a7b0ee8619`。

- `reliance/tyTalk/talker.py` 是专家规则路线，包含词/韵律单位的节奏分配、句子下倾、短语音高重置和跨音节的目标衔接。它提示后续应围绕词和短语组织韵律，而不能只验证孤立四声音高方向。[TyTalk 源码](https://github.com/GalaxieT/VvTalk/blob/4c8f7c047a9dd864750f636f4010a8a7b0ee8619/reliance/tyTalk/talker.py)
- `reliance/imitation` 是另一条路线：已有/参考 TTS 音频、音素对齐、音高分析。它不等同于纯文本规则算法；本项目未调用其 TTS 服务，也未引入参考音频生成依赖。[模仿流程](https://github.com/GalaxieT/VvTalk/blob/4c8f7c047a9dd864750f636f4010a8a7b0ee8619/reliance/imitation/imitation.py)
- 其仓库许可证是 CC BY-NC-SA 4.0。当前仅研究算法设计，没有复制或并入 VvTalk 的代码；本地 VocaloidTTS 的 MIT 模块另行保留许可证。[许可证](https://github.com/GalaxieT/VvTalk/blob/4c8f7c047a9dd864750f636f4010a8a7b0ee8619/LICENSE)

VvTalk 的后续价值是韵律分组、音节连接和辅音/元音时序的校准。本轮先固定已经完成 A/B 选择的参数修正，未继续扩大规则改动。

### 二次调查与实际音频实验

重新读取同一提交，重点检查 `core.py`、`tyTalk/talker.py`、`output/vsqxWrite.py`、`output/svpWrite.py` 与 `imitation/imitation.py`。本次结论以源码执行和真实原生音频为依据：

- 纯文本专家路线是 `Talker(online=False).get_result(...)`。它按词性和韵律单位分配时长，对字调作上下文准备、句子下倾、短语音高重置，并覆盖疑问句末尾若干字。不是一套现成的气声耳语/情绪发声引擎。[规则源码](https://github.com/GalaxieT/VvTalk/blob/4c8f7c047a9dd864750f636f4010a8a7b0ee8619/reliance/tyTalk/talker.py)
- VvTalk 主程序实际使用音符基准 **61**、PBS **17**；其 VSQX 写入器默认声库 ID 已是 **BK8H76TAEHXWSKDB（V4 萌）**，固定音符基准配合连续 PIT。API 的 `vsqx=True` 已按 480 PPQN/120 BPM 换成 tick，不应再把它当毫秒。[主程序](https://github.com/GalaxieT/VvTalk/blob/4c8f7c047a9dd864750f636f4010a8a7b0ee8619/reliance/core.py)、[写入器](https://github.com/GalaxieT/VvTalk/blob/4c8f7c047a9dd864750f636f4010a8a7b0ee8619/reliance/output/vsqxWrite.py)
- 辅音拆分是写入器的可选路径，需要额外的辅音时序；本次纯文本 API 实验没有这些时序，不宣称启用了该功能。SVP 中虽列出 breathiness/tension/voicing 字段，但初始化为空，实际此写入路径只填音符与音高，不能把字段存在当成情绪算法已经实现。
- 模仿路线通过录音或 TTS 音频、强制对齐与音高分析获得韵律。本次不导入 GUI、imitation 或 TTS 模块，不调用任何参考声音服务。[模仿流程](https://github.com/GalaxieT/VvTalk/blob/4c8f7c047a9dd864750f636f4010a8a7b0ee8619/reliance/imitation/imitation.py)

`scripts/render_vvtalk_research.py` 已实际执行原版专家 API 和原版 Writer，随后调用现有 VSM/DSE 后端输出 V4 萌 WAV。唯一传输适配是 180 ms 预发音、220 ms 尾音空间，以及从 tick 0 保持首个 PBS/PIT。没有编辑器操作；没有把导出工程、初始化成功或参数变化当成音频成功。实验保留作者的音符基准、Velocity 64 和默认表情，其音色/力度控制与当前 APP 默认预设也有区别，因此这不是只改变一个参数的 A/B。

`outputs/vvtalk-expert-research/samples.json` 记录陈述、对白、疑问三组，共六段真实 WAV；所有音频均为 V4 萌、无削波，运行窗口采样中未见可见工作窗口。自然度未经用户试听验收，APP 默认规则未替换。研究依赖 `pypinyin-dict 0.9.0` 独立放在 `.research/vvtalk-deps`，未增加绿色包依赖。代码副本和许可见 `.research/vvtalk-review/SOURCE.json` 与 LICENSE，原作的 CC BY-NC-SA 4.0 条件保留；未并入应用运行代码。

### 11 号柔和示例的复现核对

`scripts/probe_preview_parity.py` 对同一原生工程比较缓存与 WAV 导出：缓存多约 499 ms 的前导区域，去除后波形相关性大于 0.99999999，未发现试听丢失气声控制的证据。

以 `examples/soft-demo11.json` 的同文同参调用现有打包 CLI，真实输出在 `outputs/soft-demo11-frozen`。它与 11 号示例同为 153600 帧，相关性约 0.9999999996，波形差异仅为极小量化差异；详见 `outputs/soft-demo11-reproduction.json`。当前用户成功导出的记录中语速为 1.0，11 号示例为 0.88；另一个试听记录还改过三声/四声基准。实际文案也不同，不能据此断言预设没有传入。主窗口加设置对话框的后台往返检查可保持 soft 的 0.88/42 等参数；未发现这个路径自动把预设改成 1.0 的证据。
