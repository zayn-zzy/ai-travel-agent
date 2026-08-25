# AI Travel Planner 开发计划

> 原则：纵向切片、小步提交、每项可独立验收。勾选状态以全部验收条件实际完成为准。

## 1. 交付策略

以“能创建需求并得到可验证的单城市行程”为第一条端到端主线。先建立确定性领域能力与 provider 接口，再接入 Agent；避免让 prompt 承担金额、权限、时区、冲突检查等应用职责。

每个任务完成标准：代码经 review；相关测试通过；配置与文档同步；不提交密钥；新增外部调用具备 timeout、错误映射和 mock；涉及 AI 的任务包含最小 eval case。

## 2. 里程碑

| 里程碑 | 结果 | 建议周期 |
|---|---|---|
| M0 基础骨架 | 本地可启动 Web/API/DB/Redis，CI 可验证 | 2–3 天 |
| M1 需求管理 | 用户可创建、读取、修改旅行需求 | 3–5 天 |
| M2 数据工具 | 可标准化获取地点、天气和路线矩阵 | 5–8 天 |
| M3 首次规划 | 异步生成带日程、预算、来源的有效计划 | 7–12 天 |
| M4 反馈重规划 | 可局部修改、保留锁定项并比较版本 | 4–7 天 |
| M5 产品化 | 地图体验、可靠性、安全、评测与部署 | 5–10 天 |

周期仅用于排序参考，应在供应商和团队规模确定后重新估算。

## 3. 可逐项完成的任务清单

### M0：工程基础

- [x] **T001 决策确认**：确定项目根目录、首发地区/语言、认证方式、云环境、地点/天气/路线供应商。验收：已形成 [ADR-0001](adr/0001-mvp-platform-and-providers.md)，列明成本、配额、许可、替代方案与复审条件。（2026-08-19）
- [x] **T002 创建 monorepo 骨架**：已建立 pnpm workspace、根级构建命令、可构建的 Next.js/FastAPI 最小壳、共享包边界和结构校验。验收：前端 lint/typecheck/test/build、后端 pytest/mypy/Ruff 与零依赖结构检查通过，且无旅行领域或 Agent 业务实现。（2026-08-19）
- [x] **T003 初始化前端**：已配置 Next.js App Router、TypeScript strict、Tailwind CSS、ESLint、Vitest/Testing Library、首页 smoke test 与 Frontend CI workflow。验收：首页 HTTP 200、冻结锁文件安装、本地 CI 等价门禁（lint/typecheck/test）及 [GitHub-hosted Frontend CI](https://github.com/zayn-zzy/ai-travel-agent/actions/runs/32254008073) 均通过。（2026-08-19）
- [x] **T004 初始化后端**：已配置 FastAPI application factory、Hatchling Python 包、环境 Settings、Ruff/mypy/pytest、源码与 unit/integration 测试分层，以及可扩展的 health/readiness dependencies。验收：`make check-api` 全部通过（10 tests），真实 Uvicorn 请求下 `/health/live` 与 `/health/ready` 均返回 HTTP 200，依赖不可用时 readiness 返回 HTTP 503。（2026-08-19）
- [x] **T005 本地基础设施**：已实现 PostgreSQL 17 + PostGIS 3.5、带认证 Redis 7.2、非 root API 镜像、安全本地变量模板、Compose 健康依赖、真实并发 readiness 探针、Docker-independent 测试及 [AWS 东京区成本基线](costs/aws-tokyo-mvp-estimate.md)。验收：`make check-api` 通过（30 tests），Compose 契约与结构检查通过；[GitHub-hosted Local Infrastructure CI](https://github.com/zayn-zzy/ai-travel-agent/actions/runs/32339408219) 已成功构建并启动完整栈，API readiness、PostGIS 查询、认证 Redis PING 和资源清理均通过。（2026-08-20）
- [x] **T006 CI 基线**：已建立无路径过滤的统一 CI，执行前后端 lint、类型检查、测试、锁文件安装与依赖缓存，并扫描完整 Git 历史中的 secrets；`Required checks` 以 fail-closed 方式聚合所有门禁。验收：[失败演练](https://github.com/zayn-zzy/ai-travel-agent/actions/runs/32347857383)使 PR 合并状态变为 `unstable`，回滚后的[恢复运行](https://github.com/zayn-zzy/ai-travel-agent/actions/runs/32348000394)全部通过并恢复为 `clean`；默认分支的 active ruleset 严格要求该聚合检查。（2026-08-20）
- [x] **T007 可观测性基线**：已实现单行 JSON 日志、W3C `traceparent` 与安全 request ID、API/Next.js 错误边界、按应用隔离的低基数 Prometheus 指标，以及可供 T301 复用的严格 correlation carrier/worker wrapper。API span 只保留方法、路由模板和状态白名单，校验/异常内容不会进入响应、日志或 span；部署环境默认不注册 metrics endpoint。验收：确定性集成测试将 HTTP 上下文经 JSON 序列化后在已清空的执行上下文中恢复，验证独立 API/worker provider 的 request/trace ID 相同、span ID 不同且 worker parent 指向 API span；前端 lint/typecheck/test 与后端 Ruff/strict mypy/67 tests 均通过。（2026-08-20）

### M1：需求与持久化

- [x] **T101 数据库基础**：已接入 SQLAlchemy 2 异步引擎与 psycopg3 有界连接池、响应发送前完成的 session 事务边界、独立 `NullPool` Alembic 环境及无领域表的可逆 baseline revision；readiness 复用应用池，镜像与 Makefile 提供显式迁移入口。验收：确定性测试在全新 SQLite 库执行 `upgrade head → downgrade base → upgrade head`，Required Backend CI 在唯一临时 PostgreSQL + PostGIS 库执行相同往返，并验证真实事务提交/回滚。（2026-08-24）
- [x] **T102 核心旅行模型**：已实现 `User`、`Trip`、`TripParticipant`、`TripPreference` SQLAlchemy 映射和可逆 `0002_core_travel_models` 迁移；数据库与 API 双层约束覆盖 31 个自然日、20 人、整数最小货币单位、币种格式、分组/偏好唯一性、生命周期与 revision。验收：模型/Schema 金额、日期、人数和唯一性单测及空 SQLite `upgrade → downgrade → upgrade` 通过；PostgreSQL 往返继续由 Required Backend CI 在唯一空库执行。（2026-08-24）
- [x] **T103 认证与授权**：已接入 Amazon Cognito User Pools；Next.js 使用 state + S256 PKCE 建立一小时内的 HttpOnly/SameSite 会话，FastAPI 本地验证 Cognito access-token 的 RS256 签名、issuer、`client_id`、`token_use` 和时间声明，并按不可变 `sub` 建立当前用户。所有 Trip 查询均带内部 owner ID，跨用户读写/归档统一隐藏为 404。验收：JWT/JWKS 失败关闭、PKCE/cookie、401、当前用户与跨用户隔离安全测试通过。（2026-08-24）
- [x] **T104 Trip API**：已实现创建、游标列表、详情、带 revision 的修改和幂等归档；嵌套人员/偏好在同一请求事务中替换，归档后禁止修改。错误统一为安全化 RFC 9457 `application/problem+json`。验收：完整生命周期、陈旧 revision 不落库、跨用户隔离、归档和 OpenAPI 集成测试通过。（2026-08-24）
- [x] **T105 API 类型生成**：已从离线、确定性的 FastAPI OpenAPI 快照生成 `openapi-typescript` schema 和 `openapi-fetch` client；后端源代码→`openapi.json` 与 `openapi.json`→TypeScript 两段漂移检查均进入 Make、CI 和类型检查。验收：Web 的 `TripCreate`、`TripResponse`、Problem Details 和提交 client 全部源于生成包，无手写核心 DTO。（2026-08-24）
- [x] **T106 旅行需求表单**：已实现目的地/日期/时区、预算/币种/人数、节奏/偏好/特殊要求三步表单；语义化 fieldset/label、错误摘要、焦点恢复、44px 级触控目标和单列移动布局支持键盘与小屏。客户端镜像 API 的日期、金额、人数、唯一性和长度边界；服务端 422 遵守 T007，仅映射为安全表单级错误。验收：焦点稳定、原生表单提交、响应式类、边界校验和真实安全化错误测试通过。（2026-08-24）
- [x] **T107 需求确认页**：已展示结构化日期、人员、偏好/硬约束、特殊要求、整数最小单位预算口径及地点消歧等待确认信息；草稿以版本化 `sessionStorage` 保留，真实编辑链接恢复相应步骤，清空会替换回新表单，成功后阻止重复创建。验收：返回修改保留、清空、成功/401/422/网络状态和移动确认布局测试通过。（2026-08-24）

### M2：外部数据与确定性能力

- [x] **T201 Provider 协议**：已定义严格、冻结且供应商无关的 Places、Weather、Geocoding、Routing、Currency Pydantic DTO 与异步结构化 Protocol；Places 覆盖 autocomplete 会话、文本/Nearby 搜索和显式详情结果，供应商调用及空结果统一携带 opaque reference、UTC 获取/过期时间和纯文本署名，预期的无结果/歧义/无路线/天气不可用使用显式状态，技术故障使用稳定错误分类及集中 retryability。验收：typed fake 覆盖五类协议，DTO 不变量测试和 AST 架构门禁阻止领域层导入 adapter、HTTP SDK 或供应商特有类型。（2026-08-24）
- [x] **T202 地理编码适配器**：已实现 Google Geocoding API v3 目的地解析与严格响应归一化；去重后显式区分 matched、no_result 和 ambiguous，不默认选择歧义候选。共享 Redis 仅缓存 HMAC 键下唯一、非 partial match 的坐标/引用，不缓存无结果、原始响应、明文查询或格式化地址；缓存命中以 `coordinates_only`/`user_input` 显式降级。真实调用前使用 Redis 时钟、独立 burst 上限和原子 token bucket 限流。HTTP/总时限、响应大小、坐标 TTL 和配额均有配置上界，技术故障映射为不泄露 URL、密钥或 provider body 的 `ProviderError`。验收：成功、无结果、歧义、超时、缓存、限流及安全错误测试通过。（2026-08-24）
- [x] **T203 地点搜索适配器**：已实现 Google Places API (New) autocomplete、Text Search、分类 Nearby Search 和完整详情归一化；固定 HTTPS endpoint/FieldMask，API key 仅放 header，三种操作使用独立 Redis token bucket。候选按 opaque place ID 稳定去重并保留供应商顺序，query 加多分类采用一次 Text Search 后的标准分类 OR 过滤，未知类型归入 other。每个地点事实携带同次 UTC 新鲜度、Google Maps/第三方署名及可用 source URL；开放时间明确区分未知、已知关闭、常规跨夜和 24×7。遵守 Places 条款不缓存名称、地址、分类、评分、开放时间或负结果，完整详情字段的 Enterprise SKU 成本已写入 ADR。验收：搜索/详情、来源追踪、去重、营业时间、超时、限流、错误安全和三个独立配额桶测试通过。（2026-08-24）
- [x] **T204 天气适配器**：已接入 Open-Meteo Commercial Professional；整段日期窗口只返回 forecast 或明确标注的 CMIP6 远期气候估计，过去/超覆盖范围与供应商无覆盖分别返回可识别 unavailable。归一化缓存使用不暴露坐标的 HMAC key，forecast/climate 独立按每 14 日商业调用块加权限流，并保留 Open-Meteo、CC BY 4.0 许可链接和 CMIP6 署名。验收：forecast、climate normal、no coverage、outside window、缓存、加权限流、超时、错误安全和响应校验测试通过。（2026-08-25）
- [x] **T205 路线矩阵适配器**：已实现 Google Routes Compute Route Matrix 的步行、驾车和公共交通能力检测、按元素上限确定性拆批及完整矩阵归一化；同一调用只对完全相同坐标做请求内去重，结果不会跨请求缓存。去重后的完整元素成本在任何网络调用前通过一次 Redis 原子加权 token bucket 预留，所有 tile 共用总 deadline；无路线与单元失败分别返回 `no_route`/`unavailable`，步行结果携带安全提示。验收：超限拆批、请求内去重、无部分外呼准入、逐元素计量、无路线/降级、总超时及安全错误测试通过。（2026-08-25）
- [x] **T206 Place 与 Source 模型**：已实现标准 `Place`、可长期保存的 opaque provider reference、带存储许可声明/新鲜度/署名/完整性元数据的 `Source` 和逐事实 citation；坐标使用 PostGIS `geography(Point,4326)` 与 GiST 索引，数据库约束阻止经纬度与 geography 分叉。附近查询用 `ST_DWithin`，并要求 name/location 来源允许持久化、已获取且未过期。`0003_place_source_models` 可逆迁移不授予任何供应商内容持久化权。验收：模型约束与 SQLite 迁移往返/metadata 漂移已通过；真实 PostGIS 附近、未来/过期/reference-only 来源和 bulk-update 一致性测试已实现，由配置一次性 PostgreSQL 库的 Required Backend CI 执行。（2026-08-25）
- [x] **T207 时间与开放冲突验证器**：已实现纯领域、确定性的日期/时区、重叠、跨日、营业时段、活动缓冲和交通衔接校验；未知、过期、明确关闭和无效营业时间使用不同结构化问题，跨夜/跨周营业时段及 DST gap/fold 均按 IANA 时区解析。验收：边界日期、夏令时、开放边界、跨日、重叠及缓冲测试通过。（2026-08-25）
- [x] **T208 路线优化器 v1**：已实现最多 10 个日内停靠点的约束优先最便宜插入与有界 swap/2-opt 局部搜索；使用有向旅行时间，锁定开始时间和预约窗口是不可破坏的硬约束，缺失弧或不可达时间窗返回结构化不可行结果。验收：输入顺序无关的确定输出、定向矩阵、锁定/预约、返回段及不可行测试通过。（2026-08-25）
- [x] **T209 预算引擎 v1**：已实现固定、每次、每人、每晚和每人每晚计价，六类费用、上下界、应急缓冲及定向汇率快照；所有金额使用有界整数最小单位，汇率使用 `Decimal` 并在项目级换算后 `ROUND_HALF_UP`。缺失/过期汇率和溢出返回稳定的不完整结果，预算状态明确区分 within/at-risk/over。验收：人数、晚数、币种指数、取整、区间、缓冲、溢出和确定性测试通过。（2026-08-25）

### M3：异步 Agent 规划

- [x] **T301 Job 基础设施**：已实现 PostgreSQL 权威队列、PlanningJob 状态机、`SKIP LOCKED` lease、attempt fencing、幂等键、协作取消和有界安全重试；外部调用期间不持有事务，stale worker 无法 checkpoint 或发布。验收：重复启动、运行中取消、lease reclaim、重试耗尽、旧 attempt 防覆盖及 worker 组合测试通过。（2026-08-25）
- [x] **T302 SSE 进度 API**：已实现持久化单调事件、`Last-Event-ID` 有界续传、heartbeat/连接时限及 owner-scoped 状态轮询补偿；事件只保存稳定 code，不含用户、模型或供应商文本。验收：刷新恢复、游标拒绝、SSE 终态排空、断流轮询和乱序响应防回退测试通过。（2026-08-25）
- [x] **T303 Plan 数据模型**：已实现 Plan、PlanVersion、PlanVersionSource、Day、Item、CostItem、Citation、AgentRun 与可逆 `0004_async_planning` 迁移；复合外键约束同 Plan/version/day/source，目的地时区随版本快照保存。ORM 与 PostgreSQL/SQLite 禁止更新/删除，且仅 running Job 可插入版本图，终态后不可追加。验收：迁移往返、metadata、不可变、来源隔离及跨版本/跨日关系测试通过。（2026-08-25）
- [x] **T304 Agents SDK 基础**：已集成并锁定 OpenAI Agents SDK 0.12.x 与模型 snapshot，使用 strict structured output/tool schema、敏感 tracing 关闭、输入 hash、token/微美元/tool/wall-clock 上限和安全异常分类；31 日最坏有界重试仍低于 80 次工具调用硬上限。验收：FakeModelRunner 重复运行、预算、工具、取消和真实 SDK 异常类测试通过。（2026-08-25）
- [x] **T305 Requirement Analyst**：已将 detached Trip 转换为冻结且禁止额外字段的 `TravelBrief`，权威字段不交给模型改写，并识别目的地阻断歧义、清理控制字符和 prompt injection。验收：黄金用例、恶意文本、权威字段防篡改与 needs-input eval 通过。（2026-08-25）
- [x] **T306 Research workflow**：已在 geocode 后并行调用地点与天气工具，执行有界 timeout/retry，生成逐事实 citation 和来源新鲜度；地点/天气可识别降级，目的地歧义不擅自选取，模型/供应商展示文本不进入持久事件。验收：超时、部分降级、无候选、歧义、引用覆盖和来源 allowlist eval 通过。（2026-08-25）
- [x] **T307 Composer**：已基于候选集输出严格的每日结构化草案，验证日期、项目和成本图，只接受 research allowlist 内的 place/citation IDs。验收：schema、伪造 place ID、缺失成本与有界修复测试通过。（2026-08-25）
- [x] **T308 优化与预算流水线**：已把草案交给既有有向路线优化器与整数最小单位预算引擎，以供应商矩阵覆盖模型交通时间并重算费用区间；不完整预算不能发布，路线与费用均保留解释依据。验收：成功、不可达、route/provider 降级、预算重算及 31 日调用边界测试通过。（2026-08-25）
- [x] **T309 Critic 与发布门禁**：已组合确定性日期/营业/路线/预算验证与模型 Critic，修复循环受配置硬限制；发布事务重新锁定并核验 Trip status/revision、worker/attempt 和取消状态，全图写入后才切换 current。验收：非法输出、归档中的 stale 结果、修复耗尽和原子回滚均不能成为 current version。（2026-08-25）
- [x] **T310 首次规划 API**：已实现首次 Plan/Job 创建、Job 轮询/取消/SSE、Plan 与版本列表/详情 API，所有读取 owner-scoped，错误使用稳定 RFC 9457 code；OpenAPI 与 TypeScript client 已同步。验收：真实 composition root + Orchestrator + Worker + publication + HTTP 组合测试覆盖成功、天气降级、非法输出失败与 needs-input 隐私隔离。（2026-08-25）
- [x] **T311 行程结果 UI**：已实现 loading、empty、queued/running、needs-input、failed、cancelled、error、ready 状态，每日时间线、目的地本地时间、预算、天气、来源有效期和中文警告；SSE 可续传并以单飞轮询补偿，authoritative Job 与终态 latch 防旧响应倒退。验收：移动端布局、重连、取消、状态、来源与可读文案测试通过。（2026-08-25）
- [x] **T312 地图视图**：已使用独立浏览器 key、map ID 和 Google Maps AdvancedMarker 显示每日地点、顺序与 previous→current 交通段；脚本、key、map ID、坐标或地图加载失败时保留完整可访问列表。验收：marker、时区/交通语义及无地图 fallback 测试通过。（2026-08-25）

### M4：反馈、版本与编辑

- [ ] **T401 Feedback 模型/API**：保存原文、基础版本和结构化变更，启动重规划任务。验收：过期版本冲突被明确返回。
- [ ] **T402 Feedback Interpreter**：输出限定 patch 与影响范围。验收：无法确定的反馈进入 `needs_input`，不擅自修改。
- [ ] **T403 Replanner**：冻结锁定项和未影响日期，重跑必要阶段。验收：保持率、硬约束和预算 eval 达标。
- [ ] **T404 版本 diff/激活**：计算增删移动和预算/警告变化，支持激活历史版本。验收：激活不修改历史快照。
- [ ] **T405 反馈 UI**：自然语言输入、影响预览、进度、diff 和确认体验。验收：用户可辨别修改内容并可回退。
- [ ] **T406 手工锁定与微调**：锁定活动并通过版本化操作调整。验收：并发冲突不覆盖他人/旧标签页修改。

### M5：质量、安全与上线

- [ ] **T501 Agent eval 数据集**：覆盖不同地区、预算、天气、儿童/老人、无障碍、饮食、注入和供应商失败。验收：版本化数据集和可重复 runner。
- [ ] **T502 质量门槛**：定义约束满足率、引用覆盖率、路线合理性、预算误差和重规划保持率阈值。验收：CI/staging 报告可比较基线。
- [ ] **T503 性能与成本测试**：测 API、队列并发、第三方限额、token 与单计划成本。验收：达到确定的 SLO 和预算上限。
- [ ] **T504 安全加固**：威胁建模、速率限制、CSRF/CORS、Trip 创建 `Idempotency-Key`、日志脱敏、依赖/镜像扫描。验收：高危问题关闭并记录残余风险，网络重试不会重复创建 Trip。
- [ ] **T505 隐私与数据生命周期**：实现导出、删除、匿名化、备份和留存任务。验收：staging 完成恢复及删除演练。
- [ ] **T506 故障与降级测试**：注入 provider、Redis、模型和数据库故障。验收：错误可恢复，不发布半成品版本。
- [ ] **T507 部署流水线**：staging/production、迁移、回滚、健康检查和 secret manager。验收：从主干可审计部署并完成回滚演练。
- [ ] **T508 上线观测**：接入受控 collector/exporter、采样，落实 T505 定义的观测数据留存策略，并建立仪表盘、告警、runbook 与成本告警。验收：隐私 attribute 白名单回归测试保持通过，核心 SLO/错误/成本均有负责人和处理步骤。
- [ ] **T509 无障碍与浏览器验收**：键盘、读屏、对比度、主流移动/桌面浏览器。验收：关键流程满足约定的 WCAG 等级。

## 4. 依赖关系与推荐执行顺序

```text
T001
 └─ T002 ─┬─ T003
          ├─ T004 ─ T101 ─ T102 ─ T104
          ├─ T005 ─────────┘
          └─ T006/T007

T104 ─ T105 ─ T106/T107
T201 ─ T202/T203/T204/T205 ─ T206/T207/T208/T209
T102 + T201 ─ T301/T303/T304 ─ T305 ─ T306 ─ T307 ─ T308 ─ T309 ─ T310
T302 + T310 ─ T311/T312
T310 ─ T401 ─ T402 ─ T403 ─ T404 ─ T405/T406
M3/M4 ─ M5 上线项
```

可安全并行的工作包括：T003 与 T004；各 provider adapter；T208 与 T209；结果 UI 与后端 Agent 工作流（契约冻结后）；M5 中 eval、安全和部署准备。

## 5. 首个纵向切片建议

完成 T001 后，从 **T002：创建 monorepo 骨架** 开始。随后以最短路径完成：

`T003/T004/T005 → T101/T102/T104 → T201/T202/T203 → T301/T303/T304 → T305–T310 → T311`

首个演示场景固定为一个城市、两天、两位成人、单一币种；供应商先使用 adapter mock。这样可尽早验证系统边界、异步状态、数据版本和 Agent 结构，再替换真实 API，而不会把架构绑定到某个供应商。

## 6. 每个 PR 的检查清单

- [ ] 任务范围单一，包含对应任务编号与验收结果。
- [ ] 类型、lint、单元/集成测试通过；随机行为固定 seed。
- [ ] 数据库变更有可回滚迁移和兼容性说明。
- [ ] API 变更更新 OpenAPI client，并检查破坏性变化。
- [ ] 外部调用有 timeout、配额、重试边界、mock 和来源记录。
- [ ] AI 输出有 schema、guardrail、成本上限和 eval。
- [ ] 日志不包含密钥、token 或不必要的个人数据。
- [ ] 用户可见失败提供 trace ID 和可执行的恢复方式。
