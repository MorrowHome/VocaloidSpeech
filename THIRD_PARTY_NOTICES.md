# 第三方参考

## VocaloidTTS_src

用户提供于 `ThirdParty/VocaloidTTS_src`，MIT License，Copyright (c) 2026 VocaloidTTS contributors。

本项目的 `src/mandarin_phonemes.py` 适配 `vocaloidtts/pinyin.py` 的普通话音素映射，加入严格失败处理。原始 MIT 许可证保留在 [licenses/VocaloidTTS-MIT.txt](licenses/VocaloidTTS-MIT.txt) 和 [ThirdParty/VocaloidTTS_src/LICENSE](ThirdParty/VocaloidTTS_src/LICENSE)。未导入或执行其编辑器自动化实现。

`src/reference_rules/pinyin.py`、`prosody.py`、`vsqx.py` 原样保留该工程的纯文本、韵律与序列化模块。用户后续明确要求以此算法为新版默认，接入本项目原生音频后端并保留参数。`voicebank.py` 仅保留数据对象，不导入原项目的编辑器扫描、GUI 或桥接流程；原始版权与上述 MIT 许可适用。VSQX 仅用于无界面工作进程内的原生参数传输，最终以真实 WAV/PCM 为成功标准。

## VvTalk

[GalaxieT/VvTalk](https://github.com/GalaxieT/VvTalk) 的 TyTalk 专家规则和模仿流程已作设计研究。该仓库标注 CC BY-NC-SA 4.0。后续在 `.research/vvtalk-review` 保存了提交 `4c8f7c047a9dd864750f636f4010a8a7b0ee8619` 的研究副本及原许可，并由 `scripts/render_vvtalk_research.py` 在本地执行纯文本专家 API、生成原生 V4 萌试听。研究副本、对应新增依赖均未并入或打包到绿色 APP，未采用录音/TTS 模仿路线。来源、适配差异和试听范围见 [质量修正报告](Docs/QualityFix-20261105.md)。

## 词典工具

第二阶段使用 [pypinyin](https://github.com/mozillazg/python-pinyin) 0.55.0 和 [jieba](https://github.com/fxsjy/jieba) 0.42.1；通过 requirements.txt 安装，依赖包保留各自的许可证。它们只提供读音词典和词典分词，不提供音频模型。jieba 采用 HMM=False。

## UtauTTS

[yh2237/UtauTTS](https://github.com/yh2237/UtauTTS)，参考提交 `677b0b3bd2facba4361d55ade7a0595be369aca8`，MIT License，Copyright (c) 2026 yh。

本轮仅研究其架构、HTTP 接口和声库发现流程，未复制代码或引入模型、声库与第三方运行时。调查结论与源文件链接见 [Phase1Findings](Docs/Phase1Findings.md)。

## 本机 VOCALOID 组件与声库

命令行原型动态调用用户本机已有组件。桌面绿色包按用户要求，另外复制本机已有的原生运行组件与 V4 萌数据，原文件保持不变；未包含编辑器 EXE。组件版本及完整性状态记录在 `outputs/installation.json`，绿色包的资源清单在 `runtime/files.json`。本项目代码和第三方开源许可证不授予 VOCALOID 组件、角色、声库或登记参数的再分发权。打包与独立运行验证范围见 [桌面运行资源说明](Docs/DesktopDependencies.md)。

## 桌面运行环境

桌面程序使用 Python 3.13.3、Tcl/Tk 8.6 和 PyInstaller 6.22.3 构建，并保留随包运行库的许可证。PyInstaller 的 bootloader exception 允许其打包应用的相应分发，不将该例外扩大到商业声库及引擎。
