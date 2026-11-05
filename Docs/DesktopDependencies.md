# 桌面绿色包的原生资源与验证范围

后续参考源码版以用户提供的 VocaloidTTS_src 为默认调声算法，详见 `ReferenceNative.md`。使用同样的原生资源与进程私有登记，另增加 VSQX3/4 schema 作为原生解析所需资源；不启动编辑器。下面的安装隔离说明仍适用，旧 A 算法保留兼容入口。

绿色包由自有桌面界面、Python/Tk、jieba/pypinyin、VC++ 运行库及本机已有的 VOCALOID 原生组件与 V4 萌数据组成。未复制编辑器 EXE 或完整编辑器界面，合成仍直接调用原生 ABI。

资源清单与文件 SHA-256 位于 `runtime/files.json`。`runtime/bank.json` 包含当前声库所需的安装登记参数，仅用于工作进程的私有配置单元。没有向真实 HKLM/HKCU 安装声库，没有修改引擎二进制或授权代码。

独立加载最初返回 `VoiceBankNotFound (12)`。透明的诊断记录定位到默认声库登记参数缺失；补齐现有安装的默认参数后，已从复制后的 DDB 与 DLL 得到实际 PCM。未复制系统全局授权存储，也未枚举或导出命名的用户产品密钥。私有配置单元可能被原生 DLL 缓存句柄持有直到工作进程退出，因此由父进程在退出后清理。

这验证了本机上的目录与登记隔离，不等于全新 Windows 环境、任意其他发行版本或其他电脑授权状态已通过。当前系统没有 Windows Sandbox，未通过修改系统组件或重启来补测。当前仍沿用第一阶段记录的本机组件状态，不能声明已验证“未经修改的官方零售环境”。

原生音色、核心合成、编辑器最终效果分开描述：已使用完整复制的 V4 萌数据和原生 DSE；`Commit(false)` 的布尔参数为 `updateHistory`，不是音质档位；未主动设置快速/草稿模式。此应用未配置编辑器风格预设、效果器和总线混音，未声称与同工程编辑器导出逐采样一致。

微软说明：[RegLoadAppKey](https://learn.microsoft.com/en-us/windows/win32/api/winreg/nf-winreg-regloadappkeyw) 可以加载进程使用的私有配置单元；[RegOverridePredefKey](https://learn.microsoft.com/en-us/windows/win32/api/winreg/nf-winreg-regoverridepredefkey) 的映射仅影响调用进程。[PyInstaller 运行时路径](https://pyinstaller.org/en/stable/runtime-information.html) 用于区分打包资源与程序旁的可写数据。

VOCALOID 官方说明了[电脑授权管理](https://www.vocaloid.com/en/learn/ln6110/)及[效果器与音频导出](https://d2d1pbdkm53nop.cloudfront.net/en/creator/tryvocaloid_006/)。本地打包不授予商业声库、原生引擎或其登记参数的对外再分发权；对外发行需确认发行方许可。
