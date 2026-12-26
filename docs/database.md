# SQLite 数据设计

首版迁移 001。每次连接开启 foreign_keys。两表均使用整数主键 id 和 UTC ISO 8601 字符串 created_at、updated_at。时间由 ORM 写入，更新时间只反映本行修改。

| 表 | 字段 | 约束 |
| --- | --- | --- |
| subjects | name、note | 名称 1–80 字符，备注最多 500 字符，默认空串 |
| accounts | subject_id | 必填，索引，引用 subjects.id，ON DELETE CASCADE |
| accounts | platform、handle | 分别 1–40、1–120 字符，联合唯一 |
| accounts | nickname | 最多 80 字符，默认空串 |

长度由 Pydantic 校验，字符串去除首尾空白。联合唯一按 SQLite 默认精确比较，大小写和不同平台别名可能形成不同记录。对象与账号为一对多，改绑通过更新 subject_id 完成。alembic_version 维护当前迁移版本。

## 第二阶段迁移 002

raw_items 通过 account_id 归属账号，(account_id, external_id) 联合唯一。version 指向当前版本。raw_revisions 以 (item_id, version) 为复合主键，保存正文、标题、来源地址、发布时间、修改时间、文件名与摘要、记录序号、授权声明、导入时间及当时的账号与对象快照。账号到内容、内容到版本均配置 ON DELETE CASCADE。导入原文件不落盘，来源信息随版本一并删除。

## 早期设计设想（第六阶段实际结构见下文）

analysis_runs 保存模型及版本，claims 保存结论，claim_evidence 连接结论和原始记录并记录片段位置。写入同一事务时检查证据非空且归属一致。删除原始内容或改绑时使受影响的跨平台结论失效，清理相关证据和衍生文件，记录向量与图谱删除任务，失败可重试。



## 第三阶段迁移 003

- raw_items.expires_at 为可空的 UTC 时间，作用于全部正文版本与关联媒体。未设置时不额外限制读取。
- media_blobs 用唯一 SHA-256 索引去重，保存 MIME、字节数和二进制数据。media 的账号外键必填，内容外键可选，文件外键必填。每条关联保存导入时的平台与账号、文件名、授权来源及期限。
- media_tasks 保存文件级处理结果。账号或内容删除级联删除相应记录，成功任务随媒体关联一起删除。release_media 触发器只在最后一条引用消失时删除文件。
- 新增关联通过 BEGIN IMMEDIATE 串行化重复检查与写入。单文件提交，在同一事务中分块填充 zeroblob。回退 003 会移除全部媒体和授权期限，仅在临时库操作。

## 第四阶段迁移 004

work_queue 存储任务类型、可选媒体关联、状态、执行次数、进度、结果消息及时间。全库完整性检查没有媒体外键。media_outputs 存储原件元数据 JSON、JPEG 封面、缩略图、关键帧与 WAV 音轨。每项包含字节数、MIME、摘要和可选时间戳。联合唯一键为媒体关联、产物种类与序号。两表通过 ON DELETE CASCADE 跟随媒体关联清理，原件表不变。回退会删除队列和处理结果，仅供临时库测试。

## 第五阶段迁移 005

model_settings 按类型保存配置。analyses 以 work_queue.id 为主键和外键，保存模型名称、版本、参数快照、归属、输入原件摘要、设备及完成时间。analysis_evidence 独立保存文本、位置、输入摘要和风险标志，可关联 media_outputs 中的帧或音轨。citations 按证据唯一保存用户备注。任务、证据和引用逐层级联删除。重复预处理复用一致的产物，对已有证据依赖的不同产物拒绝替换。回退只在临时库测试。
## 第六阶段迁移 006

semantic_index 每条内容最多一行。item_id 为 raw_items 的级联主键，job_id 唯一且级联引用 work_queue。任务刚创建时 vector、claims、device 为空。完成时在同一事务写入以下数据。

| 字段 | 用途 |
| --- | --- |
| fingerprint、expires_at | 当前版本、归属、平台、正文摘要、选入证据及位置等生成的 SHA-256，及来源中最早到期时刻 |
| models、config、device | 融合算法版本、两个 Provider 的模型与权重标识、Transformers 版本、提交时设置和语言模型实际设备 |
| vector | 512 维归一化小端 float32 BLOB，每条 2,048 字节 |
| claims | JSON 数组。每项为 kind、part、start、text。part 指向按固定顺序从来源重建的片段，start 是片段内字符偏移。指纹不一致时不再使用这些下标 |
| review、reviewed_at | pending、approved、rejected 三态及最后审核时间，重建后重新审核 |

model_settings 新增逻辑键 llm。触发器监听正文版本、期限、账号归属和标识、媒体删除及授权变化、识别任务删除和新增证据。删除索引时同步删除对应语义任务。自然到期时读取立即拒绝，单工作线程约每 30 秒检查到期行，长任务或停服期间物理清理可能延后。SQLite 空闲页和历史备份不等同于安全擦除。向量、摘要及备份均按敏感数据保护。

升级 006 不自动推理。回退移除触发器、索引和语义任务，保留旧表数据。只可在独立临时库测试回退。

## 第七阶段迁移 007

两张新表通过 semantic_index.job_id 的唯一键级联删除。升级时不改写旧记录。清理索引、来源变化和授权失效会连带清除分块和历史。审核历史按当前分析代次保留，不作为跨删除操作的永久审计档案。

| 表 | 数据与约束 |
| --- | --- |
| semantic_chunks | job_id 主键。body_hash 为去除空白后完整正文的摘要。vectors 按窗口顺序保存 512 维小端 float16，单窗口 1,024 字节。窗口偏移由当前版本原文和固定算法重建 |
| semantic_reviews | id 自增主键，job_id 索引。created_at 为 UTC。claim_index 为空表示整条审核，否则为从 0 起的结论序号。previous、replacement 保存纠错前后的结论 JSON，old_status、new_status 记录状态变化 |

读取当前 revision 取该任务最近事件 ID，无事件时为 0。旧库只有最后一次审核状态，升级不编造历史事件。旧版本任务首次补建分块时沿用原 job_id 和审核结果。semantic_completion 触发器在 OCR 或转写任务成功时失效关联索引，覆盖新一轮识别结果为空的情况。

在独立临时库执行 006 → 007 → 006 → 007，并检查 Alembic 一致性。回退移除两表和新增触发器，会丢失分块及审核日志。若已有新分块引用的纠错，旧程序无法解释新增片段序号。用户库只执行正向升级。

## 第八阶段 0.8.0 沿用迁移 007

本阶段没有修改 ORM 表结构。以 accounts.subject_id 和当前 raw_items.version 选择 raw_revisions，确认原对象归属，再读取 semantic_index 中通过审核的记录。复核证据时读取媒体、识别任务及其证据，并关联 semantic_reviews 最新事件 ID。统计只读，不创建历史快照表、聚合缓存或导出目录。

报告按需重新计算。快照标识覆盖筛选范围、统计、记录及证据指纹，不含生成时间。来源变化会导致新报告不同或记录被排除。应用内无额外的持久副本需要级联清理。用户主动下载的副本独立于数据库。

## 第九阶段 · 迁移 008

[008_topic_aliases.py](../backend/migrations/versions/008_topic_aliases.py) 新建 topic_aliases。id 为自增主键，created_at 为 UTC 时间，subject_id 引用 subjects.id，source_job 和 target_job 均引用 semantic_index.job_id。三个外键均级联删除。来源任务唯一，对象和目标任务有索引。只存任务引用，不额外复制原词、正文或向量。

alias_review 触发器在任一端退出 approved 或 claims 发生变动时删除规则。原始内容被更新或删除、账号改绑等造成语义索引清理时外键同步移除规则。仅时间流逝导致到期时读取端立即排除，外键记录随索引清理而删除。等长比较、书写形式、统计结果均不持久化。

临时库已验证 008 → 007 → 008 与 Alembic 一致性。回退会移除规则和触发器，仅允许在临时测试库执行。用户库升级前保留本地备份，执行正向升级后检查旧表行数、外键和完整性。

## 第十阶段 0.10.0 沿用迁移 008

不新增表、触发器或持久化结果。候选、批读缓存、分页定位和报告均按请求生成。只有用户确认归并才写入既有 topic_aliases。离线质量评估只读取显式指定的本地标注文件或内置合成样本。规模测试使用临时 SQLite 数据库。

## 第十一、十二阶段 · 008 至 009

第十一阶段不更改数据库，独立盲评文件不进入项目库。第十二阶段迁移 009_revision_fields.py 为 raw_revisions 增加可空 JSON 列 field_map，按版本保存标准字段到原始列名的显式映射。旧记录及未指定映射的导入保持 NULL。文件摘要仍取原始字节，序号指向对应数据记录。原始文件和忽略列的值不落库。删除内容、账号或对象时映射随所属版本一起清理。

变更预检不保存临时数据。确认更新时沿用 raw_items.version 触发器和外键清理语义索引、审核记录及主题规则。只在临时库执行 008 → 009 → 008 → 009，验证旧版正文保留、列可回退、外键及 Alembic 一致性。回退会移除来源映射，禁止在用户库执行。默认库仅正向升级。
