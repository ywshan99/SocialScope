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
