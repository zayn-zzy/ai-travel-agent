# ADR-0002：异步规划作业、Agent 运行时与版本发布

- 状态：Accepted
- 决策日期：2026-08-25
- 适用阶段：M3 首次规划及后续重规划

## 1. 背景

首次规划会同时访问模型、地点、天气、地理编码和路线供应商，无法放在普通 HTTP
请求或数据库事务内完成。M3 还要求刷新后恢复进度、重复提交幂等、失败可重试、用户
可以取消，并且只有通过确定性门禁的完整结果才能成为当前版本。

外部供应商响应还受新鲜度、署名和持久化许可约束。规划运行时不得把 Google Places
展示字段误写为永久自有地点数据，也不得在日志、trace 或审计记录中保存用户原始提示、
供应商响应正文、密钥或模型思维过程。

## 2. 决策

### 2.1 PostgreSQL 作业表是首版队列

`planning_jobs` 是 M3 唯一权威的任务状态和领取来源。API 在同一短事务中创建或复用
`Plan`、写入带请求摘要和 correlation carrier 的作业，并追加首个持久化事件，然后返回
`202 Accepted`。worker 使用 `FOR UPDATE SKIP LOCKED` 和有界租约领取任务；外部工具和
模型调用发生在事务之外。租约过期、可重试失败和进程退出后，任务可以按固定上限重新
入队。

选择 PostgreSQL 而不是同时写 Redis 队列，是为了避免数据库与队列的双写窗口。Redis
仍用于供应商缓存和跨进程限流。若后续吞吐量证明需要独立消息系统，保留现有 worker
handler 和状态机，在新的 ADR 中引入 outbox，而不改变公开 API。

稳定状态为 `queued`、`running`、`needs_input`、`succeeded`、`failed` 和 `cancelled`。
`needs_input` 是可识别的终态，不冒充技术失败。取消是协作式的：API 记录取消请求，worker
在阶段边界检查；已发布成功的版本不会因迟到的取消请求而回滚。

幂等范围是当前用户、作业类型和 `Idempotency-Key`。相同 key 与相同请求摘要复用原作业；
相同 key 搭配不同请求返回冲突。失败重试创建新的有界 attempt，不重复发布同一版本号。

### 2.2 进度事件可持久恢复

每个作业的事件序号严格递增并存入 `planning_job_events`。SSE 的 `id` 就是该序号；客户端
通过 `Last-Event-ID` 续传，状态轮询接口作为浏览器断线和代理不支持流式传输时的补偿。
事件类型、阶段、进度和错误码均来自代码所有的有限枚举，不包含目的地、用户文本、模型
输出或异常消息。

SSE 每次查询只打开短事务，空闲时发送心跳，并设置有界连接时长。连接断开不会占用
SQLAlchemy session；当前用户的所有权过滤同时适用于状态、事件、取消和结果读取。

### 2.3 PlanVersion 是不可变发布快照

`Plan` 只保存生命周期和 `current_version_id` 指针。每次成功生成写入新的
`PlanVersion`，连同 Day、Item、CostItem、`PlanVersionSource`、天气、警告和 AgentRun 审计
数据构成完整快照。ORM 与数据库都禁止更新和删除；数据库还只允许 `running` Job 插入
版本图，Job 一旦进入终态便封印该版本，不能再追加 child 或审计行。数据库使用同一 Plan 的复合外键约束
`current_version_id` 与 `based_on_version_id`，并以 `(plan_id, version_no)` 唯一约束保证
单调版本号。

发布在一个短事务中执行：重新验证 Trip revision、写入全部快照、切换 current 指针，
最后将作业标记成功并追加完成事件。任何校验或写入失败都会整体回滚，因此部分行程永远
不会成为 current version。

供应商展示事实以版本专属、不可变的来源快照和 citation 保存，包含 provider、获取/过期时间、URL 和署名；
opaque place ID 可按既有许可保存。该快照不改变 ADR-0001 的缓存和再分发许可：Google
名称、地址、评分、营业时间等不会因此进入永久 canonical Place 字段。

### 2.4 模型只负责受控推理，应用负责事实与约束

Agent 流水线顺序为：Requirement Analyst → 并行 Research → Composer → 确定性路线/预算
→ Critic → 发布门禁。所有模型输入和输出使用严格 Pydantic schema；模型不能覆盖 Trip
中的目的地、日期、人数、预算、时区或硬约束。Composer 只能引用 research allowlist 中的
place ID，不能自行产生地点、营业时间、路线、价格或天气事实。

地理编码歧义会结束为 `needs_input`。地点或天气工具超时可以产生带明确警告的降级结果，
但任何展示的外部事实必须引用来源。路线时间与费用由 T208/T209 的确定性组件和供应商
DTO 计算，可由相同输入重算；不把模型文本当作金额或交通事实。

Critic 先运行确定性校验，再执行至多配置上限的结构化修复。修复仍受原候选 allowlist 和
预算约束；达到上限后失败，不发布非法版本。

### 2.5 预算、超时和敏感信息策略

模型、工具次数、单次输出 token、累计 token、估算成本、总 wall-clock、provider 重试和
critic 修复次数均由服务端配置设置硬上限。每个工具有严格输入/输出 schema、独立 timeout、
稳定错误分类和 fake provider 测试。

OpenAI Agents SDK 的外部 trace 导出默认关闭。显式启用前必须通过隐私复审，并始终关闭
敏感输入/输出采集。应用自己的 T007 OpenTelemetry worker span 继续启用：API 将序列化后的
`CorrelationCarrier` 写入作业，worker 通过 `run_observed_worker` 建立子 span；日志和 AgentRun
只记录有限阶段、token、估算成本、工具计数、耗时和稳定错误码，不保存原始 prompt、chain of
thought 或供应商 payload。

生产模型使用显式 snapshot 名称，升级时必须重新运行黄金用例、恶意文本 eval 和完整质量
门禁，不能依赖浮动 alias 静默改变行为。

### 2.6 Web 恢复和地图降级

计划页面先读取作业状态，再连接 SSE；流中断时以有界退避轮询，刷新后从最近事件序号恢复。
页面必须分别呈现 loading、empty、needs-input、failed、cancelled 和 ready，且即使地图脚本
加载失败，每日时间线、交通段、预算、天气、来源与警告仍可完整阅读。

Google Maps JavaScript API key 只作为受域名限制的浏览器 key 注入，不复用服务端 key。
地图展示每日地点、顺序和交通方式。M3 没有可持久导航 polyline 时，只画地点间直线并明确
标注“顺序示意，非导航路线”，不把直线伪装为供应商路线。

## 3. 后果

- API 可以快速返回，进度和结果在进程重启、浏览器刷新后仍可恢复。
- 单数据库队列降低 M3 运维和一致性复杂度，但高吞吐扩展需要 outbox/独立消息系统。
- 全快照版本和 citation 增加存储量，换来可审计、可回放和不可变发布语义。
- 模型能力受严格 allowlist 和确定性门禁约束，可能拒绝生成部分“看起来合理”的结果；这是
  防止虚构事实和非法计划的预期行为。
- SDK trace 默认关闭会减少第三方模型调试细节；应用级相关性、有限审计字段和测试作为安全
  的诊断基线。

## 4. 复审触发条件

- PostgreSQL 领取延迟或锁竞争超过已定义 SLO；
- 需要跨区域 worker、优先级队列或大规模 fan-out；
- 更换模型 snapshot、启用 SDK trace 导出或扩大审计字段；
- 获取允许持久化供应商展示内容或路线 polyline 的新许可；
- 首次实现反馈重规划、版本比较或回滚。
