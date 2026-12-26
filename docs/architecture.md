# 架构与边界

浏览器中的 Vue 3 与 Element Plus 负责交互，ECharts 渲染分布。Vite 将同源 /api 转发给本机 FastAPI。前端每分钟刷新列表，保存后立即刷新。当前以小规模本机数据为目标，列表全量读取、客户端过滤。

FastAPI 路由使用 Pydantic 校验，依赖注入为每次请求提供独立 SQLAlchemy Session。写入成功后提交，失败时关闭会话回滚。SQLite 约束负责最终一致性。日志写控制台，记录请求编号、方法、路由模板、状态和耗时，异常只记录类型。客户端用 X-Request-ID 定位请求。

## 资源接口

/api/subjects 与 /api/accounts 支持 GET 列表、POST 创建。路径追加 /{key} 支持 GET 详情、PUT 全量替换、DELETE 删除。账号列表支持 subject_id 筛选。创建返回 201，删除返回 204。/api/health 查询两张表检查可读性。

## 扩展接口

app/extensions.py 中 Registry 仅显式注册 Collector 子类。未来由任务层提供授权引用和游标，采集器逐页检查平台许可、频率和授权范围，返回 Page。原始记录先独立落库，事务提交后推进游标，按外部标识去重。队列重试复用同一幂等键。

本地和云端模型实现 Provider。传入按原始记录编号索引的不可信数据，输出结构化 Claim。未来调用层必须隔离系统指令与输入，禁用工具执行，限制大小和类型，拒绝越权证据、未知编号及无证据结论。云端传输前核对授权并最小化字段。任何密钥仅由后端从环境或安全配置读取。

语义索引与源记录存于同一 SQLite 库，使用事务和触发器保持一致。知识图谱和平台采集尚未启用。


## 授权文件

content.py 接收有限大小的二进制请求流，在工作线程内调用 importer.py。解析和校验完成后使用 SQLite BEGIN IMMEDIATE 串行化写入，再读取当前版本并一次性提交。失败时会话回滚。列表使用数据库分页和正文摘要，详情按需读取单个版本。来源链接和正文只以文本展示。详见[文件接口](import.md)。

## 本地媒体

浏览器通过 XHR 提交单文件请求并报告上传进度。media.py 负责上传、历史记录、分段读取和列表。media_store.py 在临时文件上使用 Pillow 与 PyAV 核验格式，存储层按摘要复用相同字节。permissions.py 统一处理内容和媒体的批量授权及删除。分段响应按 512 KiB 分块，每次读取都核对关联与到期状态。OCR、转写和多模态接口位于 extensions.py，详见[媒体与授权管理](media.md)。

## 后台任务与处理流水线

FastAPI lifespan 启停 worker.py 的单工作线程。jobs.py 负责队列提交、状态转换、存储与产物索引。领取任务时开启短写事务，计算在事务外进行。每次执行都有独立的 attempt 计数，发布时验证状态及执行次数。pipeline.py 使用本地 Pillow、PyAV 处理文件。stages.py 为后续三条流水线按媒体类型选择证据并列出缺失输入。处理文件与原件复用支持分段读取的授权检查。详见[后台处理指南](processing.md)。

## 第五阶段本地推理

app/ai 下 providers 负责显式注册和设备调度，contracts 约束参数及输出，execution 负责校验、定位与证据封装，routes 负责配置、提交、查阅与引用。复用 work_queue 的状态控制和执行代次检查，识别任务不改动原始内容。规则和操作详见[本地分析说明](local-ai.md)。
## 第六阶段语义分析

在 [app/semantic](../backend/app/semantic/) 中，routes 处理模型配置、增量提交、筛选排序、相似分组与审核，sources 重建授权证据，engine 负责向量融合、关键词排序及结论校验，runtime 复用 LocalProvider、ProviderRegistry、schedule 和摘要缓存。媒体和内容采用两个注册表，避免把内容任务误交给按媒体读取字节的执行器。

单个 worker 根据 semantic 类型分派任务。领取后、写回前均检查来源指纹、快照版本及启用状态，写回沿用 attempt 校验。检索请求独立在 CPU 编码查询，使用锁串行访问编码器。搜索前端通过 POST 发送查询，日志只记路由模板。相似分组及图表根据本次范围重新计算，避免留下无法同步删除的外部副本。

模型安装与推理分离。安装器只下载清单列出的公开模型文件并校验 SHA-256。推理通过固定的 BertModel、Qwen2ForCausalLM 和对应 tokenizer 读取本地文件，不加载远程代码。输入序列化并转义聊天分隔符，模型没有工具调用入口。只保留能在证据中逐字找到的候选词。结论格式及来源由宿主生成，展示时再次检查。原文包含某词并不保证该词代表主题，人工审核仍是必要环节。参阅[语义分析](semantic.md)。

## 第七阶段检索与审核

- [ranking.py](../backend/app/semantic/ranking.py) 定义正文窗口、融合评分与校准指标。每个任务内相同窗口只编码一次，按 16 个窗口一批执行，检查点沿用队列状态机。原有的媒体输入顺序保持不变。长文窗口追加在旧片段后，原文偏移使用 Unicode 码点，界面在高亮时转换为 JavaScript 字符串下标。
- [engine.py](../backend/app/semantic/engine.py) 为新任务记录 fusion-3 版本。兼容相同 Provider 版本下的 fusion-2，补建只写分块，不替换已有结论与审核。标题、正文、图片、关键帧与语音仍按类型等权。正文向量取所有窗口的归一化均值。重复句降权只影响抽取，检索保留所有窗口。
- [retrieval.py](../backend/app/semantic/retrieval.py) 在同一个 SQLite 读事务中按对象、当前版本、归属、授权和模型版本筛选。每批读取 64 行，只有语句检索才读取分块矩阵。统计和相似度排序依赖已校验入库的索引以及数据库触发器失效规则，当前页再逐条重建证据、复核指纹和结论。未补建的 006 结果逐条回查。不可在外部绕过应用直接改写证据或版本内容。
- [reviews.py](../backend/app/semantic/reviews.py) 在短写事务内核验来源、任务版本和最近事件 ID。只接受当前片段的连续原文，结论类型保持不变。保存纠错和写审核日志在同一事务。接口不允许给其他内容指定证据，也不接受工具或链接执行请求。
- [ReviewPanel.vue](../frontend/src/ReviewPanel.vue) 提供逐条修改与历史翻页。页面的审核覆盖率只描述操作进度。[离线评估和压测](quality.md) 独立运行，不读取用户库。

## 第八阶段趋势分析

[app/trends/routes.py](../backend/app/trends/routes.py) 在单次 SQLite 读事务内按对象和平台选择当前版本，复用 semantic.engine.current 校验审核结果、来源指纹和证据。只有通过审核的发布进入分析。[analysis.py](../backend/app/trends/analysis.py) 是日历分桶、描述统计、平台对比和证据映射的计算模块。[report.py](../backend/app/trends/report.py) 将同一份结构序列化为纯文本或 JSON。模型输出不参与计算公式、动态查询或代码执行。导出时重新生成并比对快照，校验到期时间。详见[指标与接口](trends.md)。

前端 [Trends.vue](../frontend/src/Trends.vue) 按需加载，用主题变量和原生交互图表展示统计。[TrendSources.vue](../frontend/src/TrendSources.vue) 以记录编号打开复核抽屉，复用 EvidenceViewer 定位媒体。[trends.ts](../frontend/src/trends.ts) 定义报告类型和本地下载。页面按代次丢弃旧响应。时间、主题和平台名称始终作为纯文本展示。

## 第九阶段 · 周期对比与归并

[aliases.py](../backend/app/trends/aliases.py) 在 SQLite 即时写事务中检查两个语义任务的对象归属、当前审核版本与证据，再以代表任务建立单层映射。读取时重新验证规则，按任务编号在一次请求中复用核验结果。原词与统计词分列，媒体和正文偏移始终指向原词。报告与导出包含规则和两期证据，最早到期时间也考虑代表任务。

[comparison.py](../backend/app/trends/comparison.py) 计算等长日期区间、书写形式和主题及平台分布变化。routes.build 在同一读事务里按时区将发布分入两期，分别调用 aggregate。带索引的 EXISTS 和 MAX 在主查询中提供媒体存在性及审核版本。仅在确认无媒体时跳过相关查询，有媒体的记录仍走完整取证路径。每批读取 64 行，统计与证据仍驻留内存，不建立跨请求内容缓存。

[TopicAliases.vue](../frontend/src/TopicAliases.vue) 以虚拟列表选择原词，[TrendCompare.vue](../frontend/src/TrendCompare.vue) 分页显示差异并将对应发布交给证据抽屉。报告和抽屉列表使用 shallowRef 以减少深层响应式代理。

## 第十阶段 · 本地推荐和批量取证

trends/suggestions.py 从已核验报告选择原词，复用 embedding Provider，以 16 个词为一批在 CPU 上推理。每进程最多一个推荐请求，推理前释放读事务，结束后重新构建报告核对 token 和模型开关。候选以代表任务编号返回。前端 TopicAliases.vue 只能将其填入原有人工确认流程。

semantic/batch.py 按每批 64 条发布收集媒体，筛选相同账号、分析对象、媒体摘要和成功任务，每个媒体及任务类型取最新有效结果。窗口函数为每个任务取证据编号最小的 25 条，外连接输出元数据，避免载入原始二进制。semantic/sources.py 统一复核输出、片段和来源指纹。单条读取与批读在真实 OCR、关键帧和语音测试中比较一致性。

trends/routes.py 对两期记录按 128 条分块计算摘要后生成快照标识。旧版本快照须刷新。精简响应与完整导出共用标识。TrendSources.vue 按页申请定位元数据，原始内容仍按需请求。trends/report.py 按块编码 JSON 和纯文本，输出时检查授权到期时间。后端仍在内存构建完整报告，客户端以 Blob 接收下载。

## 第十一阶段 · 低频比较与内存控制

trends/suggestions.py 支持指定一条已审核原词的代表任务。指定模式每次将一个词与一批最多 512 个词比较，不构建全部词对矩阵。复用原有模型开关、互斥和前后两次快照检查。低频词按两期合计频次升序显示，比较对象按频次降序分页。候选不会改变任何审核状态。

semantic/batch.py 投影媒体证据和输出的校验列，semantic/sources.py 在取证模式仅为被引用的正文窗口生成完整片段。没有引用的窗口保持索引位置，摘要和权限检查仍执行。trends/analysis.py 的精简模式只为前 100 个主题生成稠密序列，SparseSeries 在导出时逐个展开。快照覆盖每条证据的主题和周期，由此可以重建主题序列。盲评工具独立于 Web 服务及项目数据库，详见 quality.md。

## 第十二阶段 · 离线来源适配

app/offline.py 仅在 Registry 中显式注册 FileCollector。请求中的文件经大小、格式和授权声明检查后，在内存里按 100 条分页。账号和请求内的授权引用必须匹配。适配器不接收本地路径、外部插件名或网络地址作为读取目标，不会根据昵称匹配身份。所有页面复核通过后再进入写事务，文件内的重复 ID 跨页检查。

app/content.py 提供预检与确认接口，app/importer.py 统一处理版本判断和入库。预检以读事务统计可能受影响的版本、语义任务和归并规则。确认时先取得 SQLite 即时写事务，复算预检标识并比对，随后原子写入。标识用于发现变化，不能证明用户拥有授权。原有上传接口仍接受标准文件。frontend/src/offline.ts 在浏览器本地解析列名，ImportDialog.vue 负责映射、预检和确认，Library.vue 展示每个版本的来源映射。真实平台插件及云端推理仍关闭。
