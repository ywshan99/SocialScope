# 本地分析与证据管理

## 安装与运行

本机已经安装 RapidOCR 3.10.1、ONNX Runtime、OpenAI Whisper 20250625 和多语言 tiny 权重。首次在其他 Windows 主机部署时，启动脚本使用系统 Python 安装 backend/requirements.txt。OCR 的三个 ONNX 文件来自 RapidOCR 安装包。语音权重不进 Git，需在项目根目录运行一次以下命令。

```powershell
python backend/install_voice.py
```

安装器从 Whisper 包指定的官方模型存储获取 tiny.pt，校验 SHA-256 后保存到 backend/data/models。已有文件摘要异常时停止，不覆盖。离线部署可手动放入校验一致的文件。推理使用本地权重与内存输入，无需 API 密钥。系统 PyTorch 的构建决定 CUDA 是否可用。

## 使用

1. 在「本地分析 → 模型配置」检查权重状态，启用所需的 Provider。RapidOCR 使用 CPU，可调整线程和置信度阈值。Whisper 可选择自动、CPU 或 CUDA，并设置语言和可用显存下限。
2. 在「媒体库」勾选图片，点击「文字识别」。视频和音频先提交预处理。完成后勾选视频进行关键帧文字识别，或对有音轨的视频和音频点击「语音转写」。每批选择可用于同一分析类型的文件。同一媒体有活动任务时需先结束该任务。
3. 在任务中心管理进度、暂停、恢复、取消和失败重试。任务使用提交时的配置快照。停用模型会阻止新分析及在途结果发布。模型版本变化时需重新提交。识别结果为空也会记录已完成的任务。
4. 在「本地分析 → 分析记录」点击「定位证据」。选择识别条目高亮图像区域，视频帧可展开原视频并定位时间。语音可按片段试听。展开「模型参数与来源」检查任务、输入摘要与原件摘要。
5. 选择「保存引用」并添加可选备注。「我的引用」按分析任务展示已保存片段，可更新或取消。取消引用保留识别结果。删除分析会删除对应证据和引用。清理媒体处理结果会删除该媒体的全部 AI 任务、证据和引用。删除媒体及其父记录会联动清理。
6. 媒体或上级内容到期会锁定证据，账号改绑到其他对象后旧分析禁止查看和引用。可删除旧分析，再以当前归属重新提交。

## 资源策略与识别限制

单工作线程串行处理。自动模式默认在 CUDA 可用且空闲显存至少 1536 MiB 时使用 GPU，否则选择 CPU。自动模式捕获 CUDA 显存不足后尝试 CPU，强制 CUDA 时资源不足会报告失败。OCR 使用 ONNX Runtime CPU。CPU 线程范围 1 至 8。运行次数、配置、模型版本及成功执行使用的设备写入任务或分析表。

视频仅识别预处理保存的前 12 个编码关键帧，坐标对应保存的关键帧尺寸。图片坐标依据 EXIF 旋转后的像素。语音以预处理生成的 16 kHz 单声道 WAV 为时间轴，30 秒分块并加回块起点，时间戳精度为语音段级。分块边界、静音、多人重叠、语言切换和容器音画偏移均可能影响结果。tiny 是轻量模型，请在引用前对照原始资料。没有接入平台采集、云端推理或生成式画像。

## 信任边界与开发接口

- 媒体 Provider 在 backend/app/ai/providers.py 显式注册，语义 Provider 在 backend/app/semantic/runtime.py 使用同一注册类独立登记。详见[第六阶段语义分析](semantic.md)。设置只接受固定字段，不能上传插件、传入模型路径、脚本或自定义提示词。
- 模型输入是宿主校验后的像素或 PCM 数据。OCR 和转写文本始终作为不可信数据，不传给执行器或工具，不渲染 HTML。疑似指令提示只是辅助标注，安全边界不依赖关键词命中。
- Pydantic 拒绝未知字段、非有限置信度、无效文本和非法区间。宿主对照图像或音轨校验边界，生成来源 ID 与坐标，不接受模型指定的来源。执行前及发布时复核授权和归属。
- GET /api/ai/providers 和 PUT /api/ai/providers/{kind} 管理配置。POST /api/ai/jobs/{kind} 接收 ids 数组，kind 为 ocr 或 transcription。
- GET /api/ai/runs 支持 page 与 cited，GET /api/ai/runs/{key} 读取证据，DELETE 同路径清理分析。PUT /api/ai/evidence/{key}/citation 接收 note，DELETE 同路径取消引用。
- 在临时库测试。根目录执行 python -m pytest -q。两项语音集成测试需设置 SOCIALSCOPE_TEST_VOICE 指向本地 16 kHz、16 位单声道测试 WAV，测试句为 “Welcome to the local media test. The quick brown fox jumps over the lazy dog.”，本机用 Microsoft Zira Desktop 合成，时长 5.895 秒。不提供时这两项跳过。

