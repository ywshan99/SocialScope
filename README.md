# SocialScope

本地单用户中文工作台。支持对象与账号管理、授权文件导入、版本追溯与内容检索，支持本地 OCR 和语音转写，不接入真实平台采集。新数据库为空。

## 第十二阶段 · 授权文件接入与预检（0.12.0 / 数据库 009）

打开「内容库 → 导入内容」，选择手动关联的账号与本机 JSON、JSONL 或 CSV。可核对中文列名与字段对应关系。默认仅新增，允许更新前请检查将被清空的字段和受影响的分析与归并规则。预检只读，确认才写入数据库。仅注册离线文件适配器，不访问真实平台。见[授权内容导入](docs/import.md)。

升级前停止旧后端并备份数据库。在 backend 目录执行 `python -m alembic upgrade head`、`python -m alembic check`，仅允许在临时库验证回退。新增字段映射元数据，旧版本记录保持原样。未增加运行时依赖。

## 第十一阶段 · 低频主题与独立盲评（0.11.0 / 数据库 008）

在「趋势分析 → 主题归并」指定原词，可分批查找相似主题并核对证据。支持的浏览器可直接把报告流写入所选文件。离线盲评工具可在仓库外生成两份互相独立的本地 HTML 答卷，并汇总一致率、分歧和频率分层指标。参见[盲评及压测说明](docs/quality.md)与[趋势说明](docs/trends.md)。

## 第十阶段 · 本地主题推荐与规模验证（0.10.0 / 数据库 008）

在「趋势分析 → 主题归并」点击「推荐归并候选」。本地 BGE 对已审核原词排序，点击词名检查代表发布，点击「填入」后仍需人工保存并确认。候选不写入数据库。工作台按页复核证据，完整 TXT 和 JSON 报告支持后端流式输出。沿用现有本地模型与数据库，无新增依赖。

参见[操作说明](docs/trends.md)及[离线质量评估与万条压测](docs/quality.md)。未使用真实平台或云端推理。

## 第九阶段 · 主题归并与跨周期对比（0.9.0 / 数据库 008）

从旧版升级前先停止后端并备份 SQLite 数据库，在 backend 目录运行 `python -m alembic upgrade head` 和 `python -m alembic check`。不要在用户库回退。现有本地模型可继续使用。

在「趋势分析」选择对象和日期。打开「等长周期对比」可比较基期与本期的发布量、主题及平台占比，点击条数查看两期证据。「主题归并」可把已审核原词归入另一个主题，随时查看原词或撤销。正文与标题特征按平台、周期展示，TXT 与 JSON 保留证据目录。

详见[统计口径与操作](docs/trends.md)。

## 第八阶段 · 趋势分析（0.8.0 / 数据库 007）

在「语义分析」核对并通过带发布时间的授权内容。进入「趋势分析」，按对象、平台、日期、周期和时区比较发布量、主题变化、活跃时段和创作特征。点击柱段、热力格、主题或报告观察回查发布证据。页面底部可导出 UTF-8 文本或 JSON 报告。仅在本机计算，无需新模型或数据库迁移。

详见[趋势分析与报告](docs/trends.md)。

## 第七阶段 · 检索质量与审核（0.7.0 / 007）

在「语义分析」选择对象，点击「增量分析」为旧结果补建分块。点击「命中段」定位长文原文。打开「结论纠错」选择结论和证据，提交原文摘录后重新审核，「审核历史」可查修改前后内容。页面显示当前筛选范围的审核覆盖率、通过、驳回和曾纠错的内容数。

本阶段沿用本地 BGE 和 Qwen。安装方式见下文。根目录执行 `python backend/evaluate_semantic.py` 运行离线质量评估，`python backend/benchmark_semantic.py` 在临时库运行压测。两者使用合成样本，均不需要平台账号或云端服务。

详见[操作指南](docs/semantic.md)、[质量评估与性能](docs/quality.md)。

## 第六阶段 · 本地语义分析（0.6.0 / 006）

本机已安装中文向量模型 BGE-small-zh-v1.5 和 Qwen2.5-0.5B-Instruct。新机器安装后端依赖后，在根目录运行 `python backend/install_semantic.py` 下载并核验约 1.02 GiB 模型文件。安装器需要联网，推理在本机完成。升级前请先停服并备份数据库。

1. 在内容库导入授权正文。图片、视频或音频须关联具体内容，在媒体库完成需要的 OCR 与语音转写。
2. 进入「语义分析」，选中手动关联的对象，点击「增量分析」。每次最多提交 200 条，可在任务中心查看进度。新增识别结果或更新正文后再次提交。
3. 按平台、发布日期或语义查询查看结果。点击摘要来源或关键词定位原文、图片区域、视频帧或转写片段，核实后标为已通过或已驳回。相似分组仅提示线索。

详见[语义分析操作与限制](docs/semantic.md)。

## 第五阶段使用入口

进入「本地分析 → 模型配置」管理 RapidOCR 与 Whisper。在媒体库勾选图片可直接识别，视频与音频请先预处理。新主机安装语音权重需运行一次 `python backend/install_voice.py`。详见[本地分析与证据管理](docs/local-ai.md)。本机权重已安装。第五阶段对应迁移 005。

## 第四阶段使用入口

在「媒体库」勾选文件并提交预处理，通过「任务中心」管理后台队列、检查数据完整性、查看空间占用和清理结果。启动脚本自动升级至最新迁移，并在 FastAPI 进程内启动单个工作线程。请勿让多个服务进程共用同一数据库。详见[后台处理指南](docs/processing.md)。

## 第三阶段使用入口

「媒体库」支持本地图片、音频与视频的多文件导入、预览播放、去重、进度与任务记录。也可以从「内容库 → 媒体」直接关联原始内容。两处都可以批量授权、到期和删除。请参阅[媒体与授权管理](docs/media.md)。

迁移 003 会保留已有内容并将其设为长期有效。媒体存储在 SQLite 中，备份时请留出足够磁盘空间。系统 Python 需要支持 sqlite3.blobopen（Python 3.11 或更高），启动脚本会安装 Pillow 和 PyAV。

## 第二阶段使用入口

打开「内容库」选择已登记账号，导入 JSON 或 CSV。请先阅读[文件格式、字段示例和增量规则](docs/import.md)。升级至迁移 002 将新增两张表，保留既有对象和账号。建议升级前停止服务并备份数据库。

## Windows 启动

已验证 Windows、Python 3.13.3、Node.js 24.16.0、npm 11.13.0。请确保 python、node 和 npm.cmd 在 PATH 中。双击 [start.bat](start.bat) 或在项目目录运行 `.\start.bat`。首次启动需要联网，pip 将依赖安装到系统默认 Python，npm ci 使用锁文件安装到 frontend。脚本自动迁移并在健康检查通过后打开浏览器。保持终端运行，按 Ctrl+C 停止。

- [工作台](http://127.0.0.1:5173/) · [API 文档](http://127.0.0.1:8000/docs) · [健康检查](http://127.0.0.1:8000/api/health)
- 端口 8000、5173 应空闲。仅监听回环地址，未实现登录与多用户隔离，请勿对外开放。
- 默认库在 backend/data/socialscope.db。可在启动前设置 `$env:SOCIALSCOPE_DB='F:\指定目录\独立库.db'` 切换到独立文件。设置 `$env:SOCIALSCOPE_NO_BROWSER='1'` 跳过打开浏览器。备份时先停止服务，复制数据库文件。
- 新建分析对象后点击“关联”，选择或输入平台，填写账号 ID。点击账号数量查看明细。账号列表的“编辑”可以改绑。删除对象将同时删除其关联账号、原始内容及所有历史版本。
- 若依赖变化，在 frontend 手动重新执行 npm.cmd ci。若服务连接失败，检查控制台日志和端口占用。启动脚本不会主动结束其他程序。

## 分开运行

在两个 PowerShell 终端从仓库根目录分别执行以下命令。

```powershell
Set-Location backend
python -m pip install -r requirements.txt
python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

## 验证和迁移

根目录运行 `python -m pytest -q`。frontend 下执行 `npm.cmd run build` 做类型检查与构建。backend 下执行 `python -m alembic current` 查看版本，`python -m alembic check` 比较模型。变更模型后运行 `python -m alembic revision --autogenerate -m "change description"`，审查生成的脚本再升级。降级会丢失数据，只在独立测试库验证。

## 代码与文档

- backend/app 包含 API、SQLAlchemy 模型、Pydantic 校验、日志和扩展接口。backend/migrations 保存版本，backend/tests 包含单元、接口与迁移测试。
- frontend/src 包含工作台、编辑对话框、平台分布图、HTTP 客户端与主题样式。
- [需求](docs/requirements.md) · [架构](docs/architecture.md) · [数据库](docs/database.md) · [路线图](docs/roadmap.md) · [开发约定](AGENTS.md)





