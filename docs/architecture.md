# AI Travel Planner 系统架构设计

> 状态：Draft v1  
> 范围：产品与技术设计，不包含业务代码  
> 技术栈：Next.js + TypeScript + Tailwind CSS / FastAPI + Python / OpenAI Agents SDK / PostgreSQL

## 1. 产品目标与范围

AI Travel Planner 是一个 Web 智能旅行规划平台。用户提交目的地、日期、预算、人数、兴趣偏好和特殊要求后，系统检索可信的地点与天气信息，生成按天组织、路线合理、预算可解释的行程，并支持基于自然语言反馈局部或整体重规划。

### 1.1 核心用户旅程

1. 用户创建旅行需求并确认结构化约束。
2. 系统搜索候选景点、餐饮、住宿区域与必要的地点信息。
3. 系统获取旅行日期对应的天气预报；日期过远时使用气候常模并明确标注。
4. 系统生成日程、交通衔接、时间窗口和预算明细。
5. 用户查看地图、每日计划、费用与信息来源。
6. 用户提出反馈，例如“第二天少走路”“增加亲子项目”或“预算降低 20%”。
7. 系统保留未受影响且用户锁定的项目，生成新版本并说明变化。

### 1.2 MVP 范围

- 单城市或相邻城市的一次旅行，按自然日规划。
- 匿名草稿与注册用户持久化；首版可先实现注册用户。
- 兴趣、节奏、无障碍、饮食、儿童/老人等约束。
- 景点与地点检索、天气、地理编码、路线时间估算。
- 行程生成、预算估算、冲突检查和反馈重规划。
- 行程版本、来源引用、状态与错误恢复。

### 1.3 暂不纳入 MVP

- 自动购买机票、酒店、门票或代用户付款。
- 实时库存/价格保证、签证或医疗结论。
- 多人实时协同编辑、供应商结算、复杂多国税费。
- 完整离线导航。可先提供跳转第三方地图。

### 1.4 非功能需求

- **可信性**：外部事实必须记录来源、查询时间与新鲜度；不允许模型虚构营业时间或价格。
- **可解释性**：展示预算假设、路线依据、警告与版本差异。
- **性能**：普通读 API P95 < 500 ms（不含第三方）；生成任务尽早返回任务 ID，并通过 SSE 推送进度。
- **可靠性**：外部工具有超时、重试、熔断、缓存与降级；生成操作幂等。
- **安全与隐私**：最小化个人数据；密钥只在服务端；日志脱敏；行级所有权校验。
- **可观测性**：贯穿 Web、API、Agent 和外部工具的 trace ID；记录延迟、token、成本、成功率与工具错误。
- **可维护性**：领域逻辑不依赖框架；第三方供应商通过 adapter 替换。
- **国际化**：内部使用 UTC，地点保存 IANA 时区；金额保存币种与最小货币单位；文本支持 locale。

## 2. 关键设计决策

### 2.1 架构形态：模块化单体优先

初期采用一个 FastAPI 部署单元，内部按领域模块隔离；异步 worker 与 API 可使用同一代码库、不同进程。这样减少分布式系统成本，同时让 Agent 编排、地点、预算、路线和行程模块具有明确接口。负载或团队规模增长后，可沿任务队列和 provider 接口拆分独立服务。

### 2.2 AI 与确定性逻辑分工

- LLM 负责需求理解、候选方案权衡、自然语言说明和反馈意图识别。
- 应用代码负责日期计算、权限、金额运算、路线矩阵、开放时间冲突、配额和 schema 校验。
- Agent 只能通过受控工具访问外部数据，输出必须通过 Pydantic schema 验证。
- 最终发布前执行确定性校验；失败时允许限定次数的修复循环，不能静默发布不合法行程。

### 2.3 异步生成与版本化

规划可能包含多个慢速外部调用，因此 `POST /plans` 只创建资源和生成任务，返回 `202 Accepted`。客户端通过 SSE 获取阶段进度。每次生成或重规划产生不可变 `plan_version`；当前版本由计划记录指向，便于比较、回滚和审计。

## 3. 系统上下文与组件

```mermaid
flowchart LR
    U[用户浏览器] --> W[Next.js Web]
    W -->|REST / SSE| A[FastAPI API]
    A --> DB[(PostgreSQL + PostGIS + Job table)]
    DB --> WK[Planning Worker]
    A --> Q[(Redis: Cache/Rate limit)]
    WK --> Q
    WK --> AG[OpenAI Agents SDK]
    AG --> POI[Places Provider]
    AG --> WX[Weather Provider]
    AG --> GEO[Geocoding/Routes Provider]
    AG --> DB
    A --> OBS[Logs / Metrics / Traces]
    WK --> OBS
```

Redis 是建议的基础设施补充，用于任务队列、短期缓存和限流，不作为事实数据源。若首个原型必须极简，可用 PostgreSQL job table 替代队列，但 worker 接口保持不变。

M3 按该极简路径使用 PostgreSQL job table 作为唯一权威队列，避免 API 同时写数据库和
Redis 的一致性窗口。worker 以短事务和租约领取任务，模型及供应商调用期间不持有事务；
Redis 继续承担供应商缓存与限流。切换独立队列前须先引入 transactional outbox。完整决策见
ADR-0002。

### 3.1 前端

- App Router 页面、Server Components 与 Client Components 按交互边界拆分。
- 表单负责即时校验与需求确认；行程编辑器展示天/时间段、地图、预算和警告。
- API client 由 OpenAPI 生成类型，避免手写契约漂移。
- SSE 消费生成进度；网络恢复后使用任务状态 API 补偿。

### 3.2 API 应用

- `auth`：身份和授权边界。
- `trips`：原始需求、参与者与约束。
- `plans`：计划生命周期、版本、日程与反馈。
- `catalog`：标准化地点、来源与缓存。
- `routing`：地理编码、距离矩阵与路线优化接口。
- `budgeting`：费用估算、币种和预算规则。
- `agent`：工作流编排、工具注册、guardrail 与结构化输出。
- `jobs`：异步状态、重试与事件发布。

### 3.3 外部供应商适配层

定义 `PlacesProvider`、`WeatherProvider`、`GeocodingProvider`、`RoutingProvider` 和 `CurrencyProvider` 协议。边界调用者只接触标准 DTO，领域实体不依赖 provider contract 或 adapter。外部事实携带 provider、外部 ID、获取时间和许可要求；是否缓存、缓存哪些字段以及保留多久由对应供应商许可决定，不能从 DTO 的 freshness 推导存储权。具体供应商在实现阶段按覆盖地区、成本、限额和许可选择。

T201 将上述端口冻结在 `travel_planner.providers.contracts`：请求与结果是严格、不可变、
`extra=forbid` 的 Pydantic DTO，协议只接收单一标准请求并异步返回标准结果。坐标统一为 WGS84，
时间统一为 UTC aware datetime 或明确的目的地本地日期/时区，汇率使用正的 `Decimal`，路线矩阵
使用调用方 waypoint ID 和完整笛卡尔结果。任何外部事实都携带 provider ID、获取/过期时间与
安全纯文本署名，不保存 raw provider payload。

Places 端口同时表达带逻辑 UUID 会话的 autocomplete、文本搜索、位置加分类的 nearby 搜索和
详情查询；会话 ID 由应用生成，adapter 负责转换为供应商 token。搜索、联想、地理编码和详情的
空/不存在结果也携带结果级来源与过期时间，以支持可审计的新鲜度策略；具体 adapter 是否可做
负缓存必须服从供应商条款（T202 Google adapter 明确不缓存无结果）。天气的 `no_coverage` 携带来源，
而请求日期本地判定为 `outside_supported_window` 时不伪造 provider 来源。

无地点、目的地歧义、无路线以及 forecast/climate normal/unavailable 是可枚举的正常结果；
认证、权限、限流、配额、超时、服务不可用、不支持和无效响应使用 `ProviderErrorKind`。只有
`rate_limited`、`timeout`、`unavailable` 默认可重试，具体 adapter 不得自行改变分类。真实 SDK、
HTTP client、timeout、缓存、限流和 telemetry 实现在 T202–T205 的 adapter 中；`domains/` 不得
导入 adapter、HTTP SDK 或供应商命名类型。

T202 在 `travel_planner.providers.geocoding` 实现 Google Geocoding API v3 adapter，但对边界
调用者仍只暴露 T201 `GeocodingProvider`。查询的 locale、region 和可选圆形位置偏置在
adapter 内转为供应商参数；供应商响应先经过有字段/数量/长度上界的私有 schema，再归一化
为 WGS84 坐标、opaque reference、地址层级、UTC 新鲜度和纯文本署名。去重后仅有一个
候选才是 `matched`，两个及以上返回 `ambiguous`，不将供应商排名误当成用户选择。

地理编码共享缓存使用 API key 加键的 SHA-256 请求摘要，Redis key 不包含明文目的地。
只缓存唯一且非 partial match 的 provider reference 和坐标；不缓存无结果、原始
provider payload、格式化地址或歧义候选文本。调用方只有显式设置
`accept_coordinates_only=true` 才会读取缓存；命中标记为 `coordinates_only`，用户原查询标记为
`user_input`，格式化地址为空且粒度为 unknown。默认 false 会跳过缓存读取并获取完整内容。
缓存不可用时 fail open 到受限的实时调用；限流则使用 Redis server time、独立
burst 上限和单个 Lua 操作的跨进程 token bucket，无法建立配额决策时
fail closed。每次网络调用同时受 HTTP timeout、总 wall-clock deadline 和 512 KiB 响应上限
约束；endpoint 是代码固定的 HTTPS 地址，async 资源工厂禁用 HTTP redirect/environment proxy、
限制 HTTP/Redis 连接池并在退出时关闭两者。HTTP/provider 状态、超时、网络与校验故障只映射为
稳定 `ProviderErrorKind`，日志不包含 API key、请求 URL、目的地文本、响应 body 或供应商
error message。Google Maps 能力共享 `google_maps` 外部 ID 命名空间，避免后续 Places adapter
把同一个 place ID 误判为不同实体。未来调用该 adapter 的 API/worker 运行时必须在完整调用期间
进入该资源工厂。

T203 在 `travel_planner.providers.places` 实现 Google Places API (New) adapter。Autocomplete、
Text Search、Nearby Search 和 Place Details 使用固定 HTTPS endpoint 与最小 FieldMask；API key
只通过请求 header 发送。带 query 的搜索只调用一次 Text Search，并在归一化后按多个标准分类做
OR 过滤；无 query 的分类搜索使用带圆形限制的 Nearby Search。所有结果按 opaque place ID
稳定去重并保留供应商相关性顺序，未知类型映射为 `other`。每个地点事实携带同次调用的 UTC
获取/过期时间、Google Maps 署名、第三方署名与可用的 Google Maps source URL。

开放时间的中立语义固定为：`None` 表示供应商未知，空 tuple 表示明确没有开放时段，普通时段
使用 Monday=0 的当地墙钟时间；供应商的 24×7 open-only 表示会展开为七个相邻的整日时段。
完整详情 FieldMask 当前触发 Place Details Enterprise。Places 名称、地址、分类、评分、开放时间、
署名和负结果不写入 Redis；DTO 的 `expires_at` 只指示重新获取时间，并不代表缓存许可。Redis
仅为 autocomplete/search/details 三个方法维护独立、代码固定的 token bucket。与 T202 相同，
总 deadline、HTTP timeout、响应大小、连接池、错误映射和 telemetry 标签都有固定上界，且不记录
query、session token、URL、key、响应 body 或供应商错误文本。

T204 在 `travel_planner.providers.weather` 实现 Open-Meteo Commercial adapter。目的地当地今天起
完整落在 16 天窗口内的请求使用 forecast；只要任一天超出该窗口，整个未来日期区间统一降级到
CMIP6 日级气候估计，避免在同一结果中混淆预报和气候语义。现有 `climate_normal` 枚举仅是 T201
兼容名称，产品文案必须写“远期气候估计”，不得宣称为正式 WMO 30 年常模。过去日期或超出
2050-01-01 的请求本地返回无来源的 `outside_supported_window`；供应商明确无覆盖则返回带来源的
`no_coverage`。

适配器只访问带商业 API key 的 `customer-api.open-meteo.com` 固定端点；Climate 能力要求
Professional/Enterprise plan。响应固定为摄氏度、毫米和 km/h，严格检查日期、并行数组、单位、时区
和数值范围。Forecast 依据 WMO code 归一化，Climate 只根据雪、降水和云量生成粗粒度 condition，
不伪造降水概率或自然语言摘要。CC BY 4.0 允许缓存归一化结果，但 UI 必须持续展示 Open-Meteo
署名，Climate 还展示 CMIP6 署名。Redis HMAC key 不含明文坐标/时区，forecast、climate 与无覆盖
使用独立 TTL；forecast/climate 也使用独立 token bucket。缓存故障 fail open，配额判定故障 fail
closed，日志不包含坐标、API key、请求 URL、响应正文或供应商 reason。

T205 在 `travel_planner.providers.routing` 实现 Google Routes Compute Route Matrix adapter。能力边界
固定为步行、驾车、公共交通和 10×10/100 elements；调用前按完全相同坐标在 origin/destination 各轴
做一次请求内去重，再按配置的单次 HTTP element 上限确定性拆批。去重后的总 element 数在任何网络
调用前通过一次 Redis 加权 token bucket 原子预留，所有 tile 共享同一个 wall-clock deadline，最终按
调用方 waypoint ID 展开为完整笛卡尔矩阵。无路线是 `no_route`，单元级供应商失败是
`unavailable`，步行结果带中立安全提示。Google 距离和时长不做跨请求缓存；请求内去重映射在返回前
丢弃，这就是 T205 的全部“缓存”语义。

T206 的 `0003_place_source_models` 将应用拥有的标准 `Place`、opaque provider reference、`Source`
和逐事实 citation 分表。PostgreSQL 坐标使用 `geography(Point,4326)` + GiST；数据库检查确保冗余
latitude/longitude 与索引 geography 不会被 bulk/native update 改成不同位置。Source 明确声明
`application_owned`、`licensed_persistent` 或 `reference_only` 存储策略；附近查询只接受前两类，且
name/location citation 必须已获取、尚未过期。迁移或 citation 本身不授予供应商内容保存权：Google
Places 详情仍不得写入长期 canonical 字段，允许长期保留的 place ID 进入独立 provider reference。

T207–T209 是不执行 I/O 的供应商无关领域能力。时间验证器按 IANA 时区检查当地日期、DST gap/fold、
重叠、跨日、开放/关闭/未知/过期营业时间、交通时间和前后缓冲；极端日期和 timedelta 采用安全边界，
只返回结构化问题。日内优化器最多处理 10 个 stop，以约束优先的最便宜插入和有界 swap/2-opt
生成确定结果，使用有向弧并把锁定开始、预约窗口、日终与返回段当作硬约束；不可行时不返回部分
日程。预算引擎使用整数最小货币单位和定向 `Decimal` 汇率快照，展开固定/每次/每人/每晚/每人每晚
计价，聚合六类区间并向上计算应急缓冲；缺失、过期或溢出时不把部分合计伪装成完整预算。

## 4. 建议目录结构

```text
ai-travel-agent/
├── README.md
├── .env.example
├── compose.yaml
├── Makefile
├── docs/
│   ├── architecture.md
│   ├── development-plan.md
│   ├── adr/
│   └── api/
├── apps/
│   └── web/
│       ├── app/
│       │   ├── (auth)/
│       │   ├── trips/
│       │   └── plans/[planId]/
│       ├── components/
│       │   ├── forms/
│       │   ├── itinerary/
│       │   ├── map/
│       │   └── ui/
│       ├── features/
│       ├── lib/
│       │   ├── api/
│       │   ├── validation/
│       │   └── telemetry/
│       ├── public/
│       └── tests/
├── services/
│   └── api/
│       ├── pyproject.toml
│       ├── alembic.ini
│       ├── migrations/
│       ├── src/travel_planner/
│       │   ├── main.py
│       │   ├── core/          # 配置、安全、异常、日志
│       │   ├── api/           # 路由、依赖、API schema
│       │   ├── domains/
│       │   │   ├── trips/
│       │   │   ├── plans/
│       │   │   ├── places/
│       │   │   ├── routing/
│       │   │   └── budgeting/
│       │   ├── agents/
│       │   │   ├── orchestrator.py
│       │   │   ├── specialists/
│       │   │   ├── tools/
│       │   │   ├── guardrails/
│       │   │   └── schemas/
│       │   ├── providers/     # 外部 API adapters
│       │   ├── persistence/   # ORM、repositories、unit of work
│       │   ├── jobs/
│       │   └── observability/
│       └── tests/
│           ├── unit/
│           ├── integration/
│           ├── contract/
│           └── evals/
├── packages/
│   ├── api-client/            # 从 OpenAPI 生成
│   ├── shared-config/
│   └── ui/                    # 可选的共享 UI
└── infra/
    ├── docker/
    └── terraform/             # 上云阶段再启用
```

该目录已经按 ADR-0001 落地为独立项目根 `ai-travel-agent/`。T002 建立了图中的应用、服务、共享包、基础设施和文档边界；尚未到达对应任务的目录继续保留为空实现或占位说明。

## 5. 核心领域模型

所有主键建议使用 UUID；所有表包含 `created_at`、`updated_at`，需要并发编辑的聚合包含 `revision`。金额使用整数最小单位（如分）与 ISO 4217 币种，禁止浮点金额。

### 5.1 实体与关系

```mermaid
erDiagram
    USER ||--o{ TRIP : owns
    TRIP ||--o{ TRIP_PARTICIPANT : has
    TRIP ||--o{ TRIP_PREFERENCE : has
    TRIP ||--o{ PLAN : produces
    PLAN ||--o{ PLAN_VERSION : versions
    PLAN_VERSION ||--o{ ITINERARY_DAY : contains
    ITINERARY_DAY ||--o{ ITINERARY_ITEM : schedules
    ITINERARY_ITEM }o--|| PLACE : references
    PLAN_VERSION ||--o{ COST_ITEM : estimates
    PLAN ||--o{ FEEDBACK : receives
    PLAN_VERSION ||--o{ SOURCE_CITATION : cites
    PLAN ||--o{ PLANNING_JOB : runs
```

### 5.2 模型定义

| 模型 | 关键字段 | 说明 |
|---|---|---|
| `User` | `id`, `identity_subject`, `email`, `display_name`, `locale`, `home_currency` | `identity_subject` 不可变且唯一；密码/token 留在 Cognito |
| `Trip` | `id`, `owner_id`, `title`, `destination_text`, `destination_place_id`, `start_date`, `end_date`, `budget_minor`, `currency`, `party_size`, `status`, `timezone`, `current_plan_id` | 用户需求聚合根；日期是目的地本地日期 |
| `TripParticipant` | `trip_id`, `age_group`, `mobility_profile`, `count` | 支持儿童、老人和行动限制，不保存不必要身份信息 |
| `TripPreference` | `trip_id`, `category`, `value`, `weight`, `hard_constraint` | 兴趣与约束；区分硬约束和软偏好 |
| `Plan` | `id`, `trip_id`, `trip_revision`, `status`, `current_version_id` | 一套可反复修订的计划；发布时重验 Trip revision |
| `PlanVersion` | `id`, `plan_id`, `job_id`, `version_no`, `based_on_version_id`, `trigger`, `summary`, `assumptions_json`, `validation_status`, `budget_status`, `total_cost_lower_minor`, `total_cost_upper_minor`, `currency`, `timezone` | 目的地本地时区的不可变快照；trigger 为 initial/feedback/manual |
| `PlanVersionSource` | `id`, `version_id`, `provider_id`, `storage_policy`, `source_url`, `retrieved_at`, `expires_at`, `attributions_json`, `snapshot_hash` | 版本专属且不可变的来源元数据；与可更新的 canonical `Source` 隔离 |
| `ItineraryDay` | `id`, `version_id`, `local_date`, `theme`, `start_place_id`, `notes`, `ordinal` | 每日容器 |
| `ItineraryItem` | `id`, `day_id`, `place_id`, `kind`, `start_at`, `end_at`, `duration_minutes`, `transport_mode`, `travel_minutes`, `sequence`, `locked`, `status`, `notes` | 活动、餐饮、交通、休息等；时间为带时区时间戳 |
| `Place` | `id`, `canonical_name`, `address`, `latitude`, `longitude`, `location`, `timezone`, `categories_json`, `last_verified_at` | 应用标准地点；`location` 使用 PostGIS geography(Point)，provider reference 与外部事实来源分表且受许可策略约束 |
| `PlaceProviderReference` | `id`, `place_id`, `provider_id`, `external_id`, `first_seen_at`, `last_verified_at` | 可长期保存的 opaque 外部标识；`provider_id + external_id` 唯一 |
| `Source` | `id`, `provider_id`, `storage_policy`, `source_url`, `retrieved_at`, `expires_at`, `attributions_json`, `snapshot_hash` | 外部/自有事实的许可声明、新鲜度、署名与完整性元数据；不保存 raw payload |
| `PlaceSourceCitation` | `id`, `place_id`, `source_id`, `fact_kind` | 将一个标准地点事实组绑定到一个来源；读取边界同时执行 storage policy 和 freshness 检查 |
| `CostItem` | `id`, `version_id`, `day_id`, `itinerary_item_id`, `category`, `lower_minor`, `upper_minor`, `currency`, `confidence`, `pricing_basis`, `source_id` | 逐项预算及估价依据；复合外键保证 item/day/version/source 同属一个版本图 |
| `Feedback` | `id`, `plan_id`, `base_version_id`, `user_id`, `message`, `structured_changes_json`, `status` | 原始反馈和解析后的变更意图 |
| `PlanSourceCitation` | `id`, `version_id`, `source_id`, `entity_type`, `entity_id`, `fact_kind` | 将版本事实绑定到同版本 `PlanVersionSource` |
| `PlanningJob` | `id`, `plan_id`, `requested_by`, `type`, `status`, `stage`, `progress`, `idempotency_key`, `error_code`, `trace_id`, `started_at`, `finished_at` | 生成/重规划任务 |
| `AgentRun` | `id`, `job_id`, `agent_name`, `model`, `prompt_version`, `input_hash`, `audit_json`, `token_usage_json`, `cost_microusd`, `status`, `trace_id` | append-only AI 审计；不保存 prompt、用户文本或 raw model output |

### 5.3 状态与约束

- `Trip.status`: `draft | ready | archived`。
- `Plan.status`: `queued | generating | needs_input | ready | failed | archived`。
- `PlanningJob.status`: `queued | running | needs_input | succeeded | failed | cancelled`。
- `start_date <= end_date`，M1 固定最多 31 个自然日、20 位同行者；API 与数据库双层约束。
- `current_version_id` 必须属于同一计划；版本号在计划内唯一。
- 同一天项目顺序唯一；确定性验证器检测时间重叠、跨日、营业时间、交通缓冲和硬约束。
- 删除用户时优先软删除与异步隐私清理；审计数据按留存策略匿名化。

## 6. API 设计

### 6.1 通用约定

- 基础路径 `/api/v1`，JSON 使用 `snake_case`；时间采用 ISO 8601，日期采用 `YYYY-MM-DD`。
- Bearer token 认证；所有资源查询必须校验所有权或共享权限。
- 启动规划/重规划接受 `Idempotency-Key`；Trip 更新使用 `revision` 防止覆盖。Trip 创建的
  重试幂等在公开测试前的 T504 加固中补齐。
- 错误遵循 RFC 9457 Problem Details，包含 `type`, `title`, `status`, `detail`, `code`, `trace_id`, `errors`。
- 列表使用 cursor pagination；OpenAPI 是前后端契约来源。

### 6.2 端点

| 方法与路径 | 用途 | 主要响应 |
|---|---|---|
| `POST /auth/session` | 建立会话（若不使用托管认证） | `200` session |
| `POST /trips` | 创建并校验旅行需求 | `201` trip |
| `GET /trips` | 获取用户旅行列表 | `200` page |
| `GET /trips/{trip_id}` | 获取需求与当前计划摘要 | `200` trip |
| `PATCH /trips/{trip_id}` | 修改尚未锁定的需求 | `200` trip |
| `DELETE /trips/{trip_id}` | 归档旅行 | `204` |
| `POST /trips/{trip_id}/plans` | 启动首次规划 | `202` plan + job |
| `GET /plans/{plan_id}` | 获取当前版本摘要 | `200` plan |
| `GET /plans/{plan_id}/versions` | 获取版本列表 | `200` page |
| `GET /plans/{plan_id}/versions/{version_no}` | 获取完整日程、预算、来源与警告 | `200` version |
| `POST /plans/{plan_id}/feedback` | 提交反馈并启动重规划 | `202` feedback + job |
| `POST /plans/{plan_id}/versions/{version_no}/activate` | 回滚/激活历史版本 | `200` plan |
| `PATCH /plans/{plan_id}/items/{item_id}` | 锁定、解锁或小范围人工调整 | `200` new version/job，具体由操作决定 |
| `GET /jobs/{job_id}` | 查询任务状态与可恢复错误 | `200` job |
| `GET /jobs/{job_id}/events` | SSE 进度流 | `200 text/event-stream` |
| `POST /jobs/{job_id}/cancel` | 尽力取消任务 | `202` job |
| `GET /places/search?q=&near=` | 前端地点联想/确认 | `200` standardized places |
| `GET /places/{place_id}` | 地点详情、来源与新鲜度 | `200` place |

### 6.3 关键请求示例

```json
{
  "destination": "京都，日本",
  "start_date": "2026-10-10",
  "end_date": "2026-10-13",
  "budget": { "amount_minor": 300000, "currency": "JPY" },
  "party": [{ "age_group": "adult", "count": 2 }],
  "preferences": [
    { "category": "culture", "value": "temples", "weight": 0.9, "hard_constraint": false },
    { "category": "diet", "value": "vegetarian", "weight": 1.0, "hard_constraint": true }
  ],
  "pace": "moderate",
  "special_requirements": "避免清晨出发"
}
```

响应不直接等待 LLM：

```json
{
  "plan_id": "uuid",
  "job_id": "uuid",
  "status": "queued",
  "events_url": "/api/v1/jobs/uuid/events"
}
```

SSE 事件使用 `job.started`、`job.stage_changed`、`job.progress`、`job.completed`、`job.failed`；事件包含单调递增 ID，客户端可使用 `Last-Event-ID` 恢复。

## 7. Agent Workflow

### 7.1 Agent 角色

- **Planner Orchestrator**：维护工作流状态、选择专业 Agent、控制重试和汇总结果；不直接编造外部事实。
- **Requirement Analyst**：把自由文本与表单归一化为 `TravelBrief`，标出歧义、硬约束、软偏好和预算假设。
- **Destination Researcher**：使用 places/geocoding 工具生成带来源的候选地点，过滤明显不适用项目。
- **Weather Analyst**：查询预报或气候常模，给出置信度和室内替代建议。
- **Itinerary Composer**：在候选集内生成每日时间块，不直接调用任意互联网内容。
- **Budget Analyst**：结合人数、费用项、交通与缓冲计算预算，识别超支。
- **Route Optimizer**：调用矩阵/路线工具，对日内顺序进行确定性优化并返回交通时间。
- **Plan Critic**：检查节奏、冲突、硬约束、预算、来源完整性与可执行性。
- **Replanner**：解析反馈、计算影响范围、保留锁定项并生成派生版本。

专业 Agent 是逻辑边界，不要求每个都成为独立部署服务；初期由同一 worker 内的 Agents SDK 编排。

### 7.2 首次规划流程

```mermaid
flowchart TD
    A[创建 Trip/Plan/Job] --> B[需求归一化]
    B --> C{缺少阻断信息?}
    C -->|是| D[标记 needs_input 并返回问题]
    C -->|否| E[并行查询地点/天气/地理信息]
    E --> F[候选去重、可信度与约束过滤]
    F --> G[生成每日草案]
    G --> H[路线矩阵与日内顺序优化]
    H --> I[预算计算]
    I --> J[确定性验证 + Critic]
    J -->|可修复| G
    J -->|通过| K[事务写入 PlanVersion]
    J -->|超过重试| L[失败并提供可恢复原因]
    K --> M[发布完成事件]
```

地点、天气和地理查询可并行，但必须设置总超时。天气不可用时仍可生成计划，同时标记降级和风险；地理编码或目的地不明确属于阻断错误。

### 7.3 重规划流程

1. 读取用户明确指定的基础版本，避免对过期版本修改。
2. Feedback Interpreter 输出结构化 patch：目标日期/项目、添加/删除、约束变化和理由。
3. 计算影响范围；默认冻结其他日期和所有 `locked=true` 项目。
4. 仅重新检索必要信息，并检查缓存新鲜度。
5. 对受影响日期重新组合、优化路线和预算。
6. 完整验证全程约束，创建新版本并返回 diff（新增、删除、移动、费用变化、警告变化）。
7. 若反馈与锁定项或硬约束冲突，返回 `needs_input`，不得自行解除锁定。

### 7.4 工具契约与 guardrails

- 工具参数与返回值均为严格 schema；限制半径、结果数、日期范围和调用次数。
- 将外部内容视为不可信数据，隔离其中的 prompt injection；不允许它改变系统指令或调用权限。
- 工具只读；预订、付款、邮件等有副作用能力不进入 MVP。
- 任何地点、营业时间、价格、天气事实必须携带 source metadata。
- 保存 prompt/template 版本、模型、tool calls、token 与 trace；敏感自由文本先脱敏。
- 设置单任务 token、成本、工具调用和墙钟预算；超限则返回部分结果或可恢复错误。
- 使用包含固定场景的 eval 集评估约束满足率、事实引用率、预算误差、路线合理性和反馈保持率。

## 8. 路线与预算策略

### 8.1 路线优化

1. 地点坐标标准化并按日期候选分组。
2. 使用供应商距离矩阵获取按交通方式和出发时间估算的时间。
3. 先满足开放时间、预约、用户锁定项等硬约束。
4. 在可行解中最小化旅行时间、折返和每日负荷；兴趣得分作为收益项。
5. 小规模可使用启发式插入/局部搜索；复杂场景后续引入 OR-Tools。
6. 保留交通与排队缓冲，并展示路线估算时间而非保证时间。

T208 v1 对每个日内请求限制 10 个停靠点；预约按截止窗口优先，锁定项按固定开始排序，随后做确定性
插入。部分构造允许后续节点桥接缺失的直达终点弧，完整结果仍必须具备全部有向弧并在日终前返回。
目标按总旅行秒数、等待秒数和稳定 item ID 依次比较，最多执行 12 轮局部改进，因此相同事实输入
得到相同输出，但不宣称全局最优。

### 8.2 预算估算

- 类别：住宿、城际交通、本地交通、门票、餐饮、购物/其他、应急缓冲。
- 每项记录 `pricing_basis`（每人/每晚/每次/固定）、数量、来源、置信度与抓取时间。
- 汇率按获取时点保存快照；计算统一在选定展示币种中完成。
- 提供基准、保守区间与缺失项警告；超预算时优先调整低权重偏好，不破坏硬约束。

T209 v1 的计算顺序固定为：按计价 basis 扩展数量，在费用项级用币种指数与定向汇率换算并
`ROUND_HALF_UP`，按类别/小计聚合，对上下界分别向上计算 basis-point 缓冲，最后比较预算。
`upper <= budget` 为 within，`lower > budget` 为 over，其余为 at-risk。任一必要币种定义、有效汇率
或有界整数运算缺失时，返回结构化 issue 且 `status/total` 为空。

## 9. 安全、合规与可靠性

- 使用托管身份服务或经过验证的 OIDC；HTTP-only、安全、SameSite cookie 或短期 bearer token。
- 服务端 secret manager 管理 OpenAI 与地图/天气密钥，前端永不接触供应商私钥。
- PostgreSQL 启用最小权限角色、传输/静态加密、自动备份与恢复演练。
- 所有写 API 做对象级授权、输入长度限制、速率限制和审计；富文本按纯文本处理并输出编码。
- 不在日志中记录 token、精确敏感需求或完整 prompt；定义数据导出、删除和留存流程。
- 外部 API 使用指数退避（仅幂等调用）、jitter、熔断与 bulkhead；任务失败可从阶段检查点重试。
- 发布行程时使用数据库事务；缓存失败不影响事实库一致性。

## 10. 测试与可观测性

- **单元测试**：日期/时区、金额、预算、约束验证、diff 和状态机。
- **集成测试**：数据库 repository、队列、SSE、provider adapter（录制/模拟响应）。
- **契约测试**：OpenAPI schema、外部 provider DTO 和前端生成 client。
- **端到端测试**：创建需求 → 生成 → 查看 → 反馈 → 新版本。
- **Agent evals**：黄金旅行集、恶意外部内容、缺失数据、超预算、无障碍和锁定项保持。
- **指标**：生成成功率/耗时、工具错误率、cache hit、token/任务成本、约束违规率、重规划接受率。

### 10.1 T007 关联与故障边界基线

API 使用 OpenTelemetry 创建 W3C `traceparent` server span，并为每次请求绑定经过校验的
`X-Request-ID`。入队前只把严格、可 JSON 序列化的 correlation carrier 写入消息；worker
消费时创建 consumer child span，因此异步进程不依赖进程内 `ContextVar` 传递关联信息。
JSON 日志共享 request/trace ID，HTTP 错误统一为带关联 ID 的 RFC 9457 Problem Details。
API span 由纯 ASGI 边界创建，attribute 仅允许 HTTP 方法、匹配后的路由模板和状态码；不采集
query string、请求头、客户端地址、原始路径参数或异常内容。

Prometheus 指标按进程注册，HTTP 标签只使用方法、匹配后的路由模板和状态类别；任何用户
输入或 request/trace/job ID 都不能成为 label。worker operation 使用代码枚举。`/metrics`
在 development/test 默认开启，在 staging/production 默认不注册，显式开启前必须配置私网
采集路径。当前只建立 span 与传播契约，不发送 OTLP；
collector、采样、留存、仪表盘和告警在上线观测任务接入。完整字段、安全规则和 T301
worker 接入方式见 [可观测性基线](observability.md)。

### 10.2 T101 持久化基线

API 每个进程持有一个有界的 SQLAlchemy 异步连接池，使用 psycopg3 访问 PostgreSQL；
readiness 复用该池。每个用例创建独立 `AsyncSession`，边界成功时统一提交，任何异常或取消时
回滚，并始终关闭 session。repository 只允许 `flush()`，不得自行提交；外部 provider、LLM
调用和 SSE 等长等待不得占用数据库事务。

Alembic 通过独立的短连接和 `NullPool` 执行，不在配置文件保存 URL，也不随 API 启动自动
迁移。CI 在唯一空 PostgreSQL 数据库执行 `upgrade head → downgrade base → upgrade head`，
确保 revision 唯一、可执行、可回滚。T101 的 baseline 不提前创建 T102 领域表。

### 10.3 M1 需求管理实现基线

`0002_core_travel_models` 创建用户资料与 Trip 聚合。金额只用整数最小单位和三位大写币种，
Trip 保存本地日期、IANA 时区、总人数与乐观并发 `revision`；参与者只保存年龄分组、数量和
行动需求，不保存同行者身份。人员分组与 `(category, value)` 偏好在 Trip 内唯一，删除聚合时
由外键级联。repository 只 `flush()`，请求依赖在响应发送前统一提交/回滚。

浏览器从 `/api/auth/login` 进入 Cognito managed login，使用 Authorization Code + S256 PKCE、
一次性 state 与十分钟 HttpOnly 临时 cookie。回调仅保存最多一小时的 access token；不保存
ID/refresh token。Next.js 同源 route handler 从 HttpOnly cookie 读取 token 并转发 Bearer，
浏览器 JavaScript 不接触 token。FastAPI 根据受信 issuer 派生 JWKS URL，在有界缓存和 timeout
内验证 RS256、`kid`、issuer、`client_id`、`token_use=access`、`iat/exp` 和最大生命周期。
认证失败返回 401，密钥服务不可用返回 503；日志、Problem Details 与 span 均不包含 token。

首次出现的已验证 Cognito `sub` 映射为内部用户 UUID。Trip 创建、列表、详情、修改和归档查询
都同时使用 `trip_id + owner_id`；不存在与不属于当前用户统一为 404。PATCH 必须提交最后观察到
的 `revision`，过期修改返回 409 且事务回滚；归档记录不可再修改。

FastAPI OpenAPI 先确定性导出为 `services/api/openapi.json`，再生成 TypeScript schema 与
`openapi-fetch` client。CI 分别检查应用→JSON 和 JSON→TypeScript，Web 不声明平行核心 DTO。
三步表单从生成的 `TripCreate` 派生草稿类型，镜像服务端确定性约束；T007 将任意 Pydantic 字段
路径收敛到 `["body"]`，所以 Web 对真实 422 使用稳定表单级信息，不推断或回显用户输入路径。
确认页明确预算包括住宿、当地交通、餐饮和活动，不包括往返目的地大交通，并通过当前标签页的
版本化 `sessionStorage` 支持返回修改。

## 11. 部署拓扑与演进

首版部署三个运行单元：Next.js Web、FastAPI API、Python Worker；依赖托管 PostgreSQL/PostGIS、Redis 和对象存储（如需导出）。CI 执行 lint、类型检查、测试、迁移检查、OpenAPI diff 和镜像扫描。环境分为 local/staging/production，数据库迁移先向后兼容。

建议演进顺序：

1. 模块化单体 + 单 worker。
2. 增加 provider 缓存、任务并发控制，以及 tracing exporter、采样和可视化。
3. 按瓶颈拆出 route optimization 或 research worker。
4. 多目的地、协作、导出和预订跳转；任何交易能力需独立权限与人工确认设计。

## 12. 待确认决策

- 是否把未登录的当前标签页草稿迁移为跨设备匿名账户数据。
- 规划任务可接受生成时延，以及公开测试前的 SLO/容量门槛。
- 进入新司法辖区时的数据驻留、隐私告知与删除/导出要求。
