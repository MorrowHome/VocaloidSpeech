# 第一阶段调查与实测记录

调查日期：2026-11-05（Asia/Shanghai）。

## 当前结论

本机洛天依 V4「萌」、V5「凝」已经通过纯代码原生合成得到非静音 WAV/PCM。无需 VOCALOID 图形界面或编辑器进程。采用本机 6.1.0.1 原生组件的 DSE 声库路径，未创建 VOCALOID:AI 轨道，也未引入 AI 克隆、参考 TTS 或训练模型。

尚不能声明“未修改零售安装环境已通过”：`dse.dll` 的签名检查是 `HashMismatch`。`DSE_DFT.dll`、`vsm.dll`、`vdm.dll` 签名有效，最终运行的模块清单也确实包含这些文件。签名异常不能推导声库样本已修改；有效签名也不能替代声库来源核验。声库文件只有实际路径、大小和引擎组件 ID，缺少发行方的文件基准。

V3 的数据文件存在，但当前原生枚举没有 V3，常见安装登记中也未找到该组件。用户确认安装包已删除，随后明确要求不再深究 V3；因此 V3 暂缓，不作为本轮交付阻塞项，也不宣称已支持。

## 成功的原生路线

通过本机 managed interop 声明核实 C ABI，再用独立 Python 进程直接调用原生 DLL。合成时不加载或运行 managed 编辑器应用，也不使用其 App 初始化、窗口或对话框流程。

调用顺序：

1. `VDM_createDatabaseManager("VOCALOID6", expression_dir, ...)`，以类型 `0` 枚举 DSE 声库。
2. `VIS_DSE_CreateManager`、`VIS_DSE_InitializeManager`。
3. `VIS_VSM_WVSMModuleIF_createManager`，关联数据库与 DSE 管理器。
4. 创建 44.1 kHz 序列、普通 MIDI 轨道和 Part，以组件 ID 选择目标声库。
5. 插入手工提供的歌词、音素及音符；开启异步渲染并提交修改。
6. 等待 `hasValidRenderedWave`，期间处理原生 observer 队列。
7. 调用 Part 的 `render` 导出 WAV，核对声库 ID、实际 PCM 和加载模块。

`AiNoteExpression` 结构体只是该版本 `insertNote` ABI 的必填参数；传递此结构不代表使用 AI 轨道。普通轨道与 DSE 枚举类型是明确指定的。

固定句输入在 `fixtures/hello_luotianyi.json`：7 个手工音符，“你好，我是洛天依”，含明确的普通话音素，无文本转调声算法。

## 实际结果

- **V5 凝**：组件 `BD79E492NWWK3DDF`，原生合成约 **0.250 秒**，合成及 WAV 导出约 **0.359 秒**；最终工作进程内的检查、清理与文件发布结束约 **1.037 秒**。这是一次运行的内部计时，不是从客户端发起请求到首个可播放样本的计时。
- **V4 萌**：组件 `BK8H76TAEHXWSKDB`，原生合成约 **0.289 秒**，合成及 WAV 导出约 **0.397 秒**。
- 两者均为 110,592 帧、44,100 Hz、单声道 PCM16，约 2.508 秒，无削波；固定句 PCM 哈希不同。
- V5 最终工作进程以约 20 ms 间隔采样 33 次，未观察到属于该工作进程的可见顶层窗口。V4 对应运行采样 42 次，结果同样为空。该监测只描述采样范围；源码中也不存在启动编辑器或操作其 UI 的路径。
- 安装快照采集时不存在 VOCALOID4/5/6 编辑器进程。实际合成加载模块包括 `dse.dll`、`DSE_DFT.dll`、`vdm.dll`、`vsm.dll`、`S5API.dll`、`DRS.dll`。

主要音频与日志：

- `outputs/phase1-luotianyi-v5-ning-hello.wav` / `.pcm` / `.jsonl`
- `outputs/luotianyi-v4-meng-hello.wav` / `.pcm`，日志 `outputs/v4-meng-hello.jsonl`
- `outputs/installation.json`：组件版本、签名、SHA-256、声库文件路径/大小和安装登记。
- `outputs/phase1-summary.json`：汇总与文件一致性检查。

早期两“啊”对照中，V4 凝与 V5 凝输出逐样本相同，不能把它当作两个不同音色的证明。改用 V5 萌与凝后 PCM 不同；最终固定句再比较 V4 萌与 V5 凝，也得到不同 PCM。音色的主观保真度与固定句可懂度仍应通过试听判断，非静音和哈希不能替代听感验收。

## 遇到的障碍与处理

### 返回成功但 WAV 全零

最早直接调用 Part `render`，返回 `0` 并生成 177,196 字节 WAV，但全部 88,576 帧为零，`hasValidRenderedWave=false`。这是导出缓存的调用，不能单靠返回码推断已合成。

处理：先启动异步合成、提交音符并等待有效渲染缓存，再导出；最后独立检查 PCM。失败样本保留为 `outputs/luotianyi-v5-ning-fixed.wav`，日志为 `outputs/v5-ning-attempt.jsonl`，不纳入成功交付。

### managed 声明不等于当前 DLL 可用接口

interop 中仍声明废弃的 `VIS_VSM_WIVSMSequence_renderMidiPart`，但本机原生 `vsm.dll` 没有这个导出，调用绑定即失败。证据：`outputs/v5-ning-synthesis-attempt.jsonl`。最终使用实际存在的异步接口。当前程序限制三份关键 DLL 的文件版本为 6.1.0.1，升级后必须重新适配。

### V3 文件夹存在但没有进入原生枚举

目录 `E:\VocaloidLib\LuoTianYiV3` 有 `.ddb/.ddi/.vvd`，但引擎只枚举出 V4 的萌/凝和 V5 的凝/婉/萌，共 5 个条目。请求 `BETDB8W6KWZPYEB9` 时程序在枚举匹配阶段拒绝，没有替换其他声库，也没有尝试底层 V3 渲染。这不是“V3 格式不受引擎支持”的证据。

没有修改声库、激活数据或注册表来制造通过结果。按用户最新指示暂缓 V3。

### 旧版原生与 VST 后备路线

V4 的 `dbm4.dll` / `DSE4.dll` 是 32 位组件，不能由当前 64 位 Python 直接载入。导出表中确有 `DSECreate`、`DSEDoStepSynthesis`、`DSETalkDoStepSynthesis` 等符号，但本轮未获得完整调用契约或完成 32 位宿主验证；存在函数名不代表可用。已有 64 位 DSE 路线出声后，且用户暂缓 V3，停止继续展开旧 ABI。

本机 V5 VSTi 也是候选路径；本轮未实例化它或验证无界面渲染，不将其列为已成功或已不可行。

## 两份参考工程

### 本地 VocaloidTTS_src

用户提供的 `ThirdParty/VocaloidTTS_src` 使用 MIT 许可。`vocaloidtts/v4bridge.py` 的实际行为包括启动编辑器、查找文件对话框、发送窗口消息和 Ctrl+O；README 要求在编辑器试听并导出 WAV。这条后端不符合本项目的无界面约束，因此没有运行。

其 `pinyin.py` 的普通话 X-SAMPA 映射可用于后续规则前端；本轮只参考其中七个固定音节的音素写法，未导入其 GUI、VSQX 或自动调声实现。

### UtauTTS

用户提供的 [yh2237/UtauTTS](https://github.com/yh2237/UtauTTS)；调查基于提交 `677b0b3bd2facba4361d55ade7a0595be369aca8`。

- 可参考共用 Service、只读 Plan、长期保留资源、缓存及取消/限流的服务设计。[技术设计](https://github.com/yh2237/UtauTTS/blob/677b0b3bd2facba4361d55ade7a0595be369aca8/docs/technical-design.md)
- 其声库发现和渲染依赖 UTAU 原音与 `oto.ini`，不构成本项目 `.ddb/.ddi` 的 VOCALOID 后端。[声库发现代码](https://github.com/yh2237/UtauTTS/blob/677b0b3bd2facba4361d55ade7a0595be369aca8/internal/voicebank/discover.go)
- 当前中文方法使用 Kokoro 参考 TTS、WavLM 特征匹配和 WORLD 重合成。日本语调也使用 TCN 预测。因此不能整体引入作为本项目的纯规则中文合成方案。[合成说明](https://github.com/yh2237/UtauTTS/blob/677b0b3bd2facba4361d55ade7a0595be369aca8/docs/how-utautts-speaks.md)
- `handleSynthesizeAudio` 先等待 `s.synthesize` 返回整句结果，再写入完整 WAV；它没有在合成进行中向客户端发布 PCM。[HTTP 实现，第 298–316 行](https://github.com/yh2237/UtauTTS/blob/677b0b3bd2facba4361d55ade7a0595be369aca8/internal/api/server.go#L298-L316)

本轮只阅读了上述文档与相关源码，未下载模型、运行服务器或替换本项目的原生后端。

## 官方路径及工程化判断

Yamaha 明确说明 V5 支持 V3/V4/V5 声库，这支持以较新 DSE 引擎承载旧声库的方向，但没有证明自建无界面宿主的兼容性。本机的 V4/V5 音频是这条宿主路线的实测证据。[V5 系统要求](https://www.vocaloid.com/en/support/faq/711)

2015 年的 Unity SDK 采用专门的运行时引擎/声库，提供 Playback 与 Realtime 两种模式；原有桌面声库的利用另需个别安排。不能据此推断洛天依零售数据库可直接放入旧 SDK 或 Unity 6。本轮没有下载或验证该旧 SDK；它是需向发行方确认的候选方案。[Yamaha 原始发布说明](https://archive.yamaha.com/ja/news_release/2015/15122101.html)

当前私有 ABI 适合证明可行性，长期产品仍有版本漂移和本机安装依赖。先在未修改的零售安装环境复验同一固定输入，再决定继续维护原生适配层，还是寻求有明确契约的集成接口。首包、常驻、多请求、PCM 分块和 Unity 6 尚未测试；本轮不把整句导出速度当作这些能力。
