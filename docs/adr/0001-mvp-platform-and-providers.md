# ADR-0001：MVP 项目边界、首发市场与基础供应商

- 状态：Accepted
- 决策日期：2026-08-19
- 决策负责人：项目架构组
- 适用阶段：MVP 至公开测试
- 复审时间：首个公开测试前，或任一复审触发条件发生时

## 1. 背景

AI Travel Planner 需要确定项目根目录、首发地区和语言、认证方式、云环境，以及地点、天气和路线供应商。选择应支持中文用户的日本自由行场景，能够较快交付，同时确保价格可控、数据许可清晰、供应商可以通过 adapter 替换。

本文中的价格与配额是 2026-08-19 查阅官方公开资料所得，均可能变化，不构成供应商报价。上线前必须在实际注册账户、账单地址和所选区域中再次确认。金额如无特别说明均为美元、未含税。

## 2. 决策摘要

| 决策项 | 选择 | 结论 |
|---|---|---|
| 项目根目录 | `ai-travel-agent/` | 该目录是独立 Git 仓库和产品根目录 |
| 首发市场 | 日本自由行 | MVP 支持日本境内单城市或相邻城市行程 |
| 产品语言 | 简体中文 `zh-CN` | 地点名保留日文原名，英文作为回退；架构预留 i18n |
| 认证 | Amazon Cognito User Pools Essentials | 邮箱 passwordless/验证码优先；后续增加 Google/Apple 社交登录 |
| 云环境 | AWS `ap-northeast-1`（东京） | Web、API、Worker、PostgreSQL、Redis 均以东京为主区域 |
| 地点/地理编码 | Google Places API (New) + Geocoding API | 使用字段掩码和 session token 控制成本 |
| 路线 | Google Routes API | MVP 使用 Compute Routes/Route Matrix Essentials；应用侧优化访问顺序 |
| 天气 | Open-Meteo Commercial Professional | 日本可用；16 天预报，远期使用明确标注的 CMIP6 气候估计 |
| 地图展示 | Google Maps JavaScript API | 与 Google Places 内容同图展示并保留规定署名 |

## 3. 决策详情

### 3.1 项目根目录

`/data/PR/ai-travel-agent/` 是产品根目录。前端、后端、基础设施和文档均在该仓库内演进；不依赖上层蛋白质研究工作区的构建、依赖或发布流程。

后续 T002 在此目录创建：

```text
ai-travel-agent/
├── apps/web/
├── services/api/
├── packages/
├── infra/
└── docs/
```

### 3.2 首发地区与语言

首发场景是“中文用户规划日本自由行”，产品 UI、Agent 回复、错误信息和客服文档使用简体中文。地点实体保存：

- `name_local`：供应商返回的日文原名；
- `name_display`：当前 locale 下的展示名；
- `provider_place_id`：供应商地点标识；
- IANA 时区：日本 MVP 固定为 `Asia/Tokyo`，但模型不写死；
- 金额默认展示 JPY，用户预算允许传入其他 ISO 4217 币种。

选择日本是为了让 MVP 有明确的语言、时区、交通和供应商覆盖边界。首版不声称支持中国大陆境内地图服务，也不承诺跨国、多时区或签证规划。

复审触发条件：需要支持中国大陆境内行程、首发增加英语、目的地跨多个国家，或日本公共交通路线质量不满足验收集。

### 3.3 认证：Amazon Cognito Essentials

采用 Cognito User Pools Essentials，并以 OIDC/OAuth 2.0 Authorization Code + PKCE 集成。浏览器由 Next.js 建立安全、HttpOnly、SameSite cookie 会话；FastAPI 校验短期 JWT，不保存用户密码。首版启用邮箱登录，短信登录默认关闭以避免 SNS 成本与号码合规复杂度。

#### 成本与配额

- Essentials/Lite 对直接登录或社交身份登录提供每账户/组织每月 10,000 MAU 免费额度。
- Essentials 超出免费额度的公开示例单价为 `$0.015/MAU`；企业 SAML/OIDC 联邦另按其价格维度计算，免费额度仅 50 MAU。
- 邮件、SMS、Lambda trigger、M2M token 和购买额外 API 配额会产生独立费用。
- 默认 API request-rate quota 因操作类别和区域而异；实施时通过 Service Quotas 读取实际值并设置告警，不把公开默认值写入业务代码。

#### 许可与数据责任

Cognito 是托管身份服务，不改变应用对用户资料和隐私合规的责任。只在 Cognito 保存认证所需属性；旅行偏好保存在应用数据库。隐私政策必须说明 AWS 作为处理方、数据区域、删除与导出流程。生产环境开启 MFA 能力，但 MVP 不强制 SMS MFA。

#### 替代方案

| 方案 | 优点 | 成本/限制 | 不选择原因 |
|---|---|---|---|
| Auth.js + 自建凭据 | 开源、供应商独立 | 需要自行承担密码、找回、防滥用和会话安全 | 安全与运维责任过大；可用于纯社交登录的后续降本方案 |
| Clerk | Next.js 体验好、开发快 | 按公开套餐/MAU 与附加能力收费；平台依赖较强 | API/Worker 与单云身份治理不如 Cognito 一致 |
| Auth0 | 成熟、企业连接丰富 | 免费层与付费套餐随 MAU/能力变化，规模化成本通常更高 | MVP 不需要复杂 B2B federation |
| Supabase Auth | 与 PostgreSQL 体验好 | 托管区域、MAU、邮件发送和平台绑定需单独评估 | 已选择 AWS 托管基础设施，不引入第二控制平面 |

官方依据：[Amazon Cognito pricing](https://aws.amazon.com/cognito/pricing/)、[Cognito quotas](https://docs.aws.amazon.com/cognito/latest/developerguide/quotas.html)、[Cognito cost management](https://docs.aws.amazon.com/cognito/latest/developerguide/tracking-cost.html)。

### 3.4 云环境：AWS 东京区

生产主区域选择 `ap-northeast-1`：

- Next.js Web：ECS Fargate behind Application Load Balancer；
- FastAPI API：ECS Fargate 独立 service；
- Planning Worker：ECS Fargate service，按队列深度伸缩；
- 数据库：RDS for PostgreSQL，启用 PostGIS；
- 队列与缓存：ElastiCache for Redis（若成本优先，可在早期使用 SQS + PostgreSQL cache）；
- 镜像：ECR；密钥：Secrets Manager；日志/指标：CloudWatch；
- 静态资源和导出：S3 + CloudFront。

开发环境使用 Docker Compose。Staging 与 production 使用独立 AWS account 或至少独立 VPC、数据库和密钥。

#### 成本与配额

AWS 没有一个固定的“平台月费”；费用由实际配置组成：Fargate 按 vCPU、内存、操作系统、架构和运行秒数计费，RDS 按实例小时、存储、I/O/备份与数据传输计费，ALB、NAT Gateway、CloudWatch、Secrets Manager 和公网流量另计。Fargate Spot 对可中断任务最高可比常规价格低 70%，只用于可安全重试的非交互 worker。

在 T002/T005 确定容器和网络规格后，必须用 AWS Pricing Calculator 为东京区生成 dev/staging/production 三份估算并提交链接或导出。当前 ADR 不提供虚假精确总价。成本护栏为：

- dev 环境允许按需停止；
- staging 默认单副本且非工作时间缩容；
- production API/Web 至少两个任务，数据库上线时采用 Multi-AZ；
- 设置 AWS Budgets 的 50%/80%/100% 告警；
- NAT Gateway 上线前单独评估，它可能高于小型计算实例成本。

#### 许可与数据责任

AWS 服务受 AWS Customer Agreement、Service Terms 和 Data Processing Addendum 约束。上线前确认账户签约主体、数据传输路径和备份区域；生产数据不复制到未经批准的区域。

#### 替代方案

| 方案 | 优点 | 成本/限制 | 不选择原因 |
|---|---|---|---|
| Vercel + Render/Railway | 原型部署快、前端体验好 | 多平台账单、私网和数据出口复杂；持续 worker/数据库成本需分别核算 | Agent worker 与数据层需要更统一的网络和可观测性 |
| Google Cloud Run + Cloud SQL | 容器按需伸缩，与 Google Maps 账单统一 | Cloud SQL、冷启动、区域与出口费需评估 | 团队基线选择 AWS；是第一云替代方案 |
| Azure Container Apps | 良好的 serverless container 能力 | 团队熟悉度与日本区服务组合需验证 | 当前没有 Microsoft 生态依赖 |
| 单机 VPS | 最低初期账单 | 可用性、备份、安全和伸缩由团队承担 | 不符合公开测试的可靠性目标 |

官方依据：[AWS Fargate pricing](https://aws.amazon.com/fargate/pricing/)、[Amazon RDS for PostgreSQL pricing](https://aws.amazon.com/rds/postgresql/pricing/)、[AWS service quotas](https://docs.aws.amazon.com/general/latest/gr/aws_service_limits.html)、[AWS service terms](https://aws.amazon.com/service-terms/)。

### 3.5 地点与地理编码：Google Maps Platform

采用 Places API (New) 的 Autocomplete、Text Search、Nearby Search、Place Details，并使用 Geocoding API 做地址/区域解析。请求必须使用 FieldMask，只请求当前页面或 Agent 阶段所需字段；Autocomplete 必须使用一次性 session token。

#### 公开价格与配额

下表为全球价格表的最低用量档（每月免费用量之后、前 100,000 个计费事件内，每 1,000 events）：

| SKU | 每月免费用量 | 单价/1,000 events |
|---|---:|---:|
| Autocomplete Requests | 10,000 | `$2.83` |
| Geocoding | 10,000 | `$5.00` |
| Place Details Essentials | 10,000 | `$5.00` |
| Nearby Search Pro | 5,000 | `$32.00` |
| Text Search Pro | 5,000 | `$32.00` |
| Place Details Pro | 5,000 | `$17.00` |
| Place Details Enterprise | 1,000 | `$20.00` |

实际 SKU 由所请求字段的最高级别决定。Places API (New) 按 method、project 管理每分钟配额；具体默认数值和可提升额度必须在项目 Cloud Console 中读取。部署时设置更低的日配额和 billing alerts，避免意外费用。

T203 为 T207 的开放时间验证固定请求 `regularOpeningHours`，并同时归一化价格、评分、电话和网站；该详情 FieldMask 触发 Place Details Enterprise。一个保守的 1,000 次行程/月示例，若每次使用 6 次 Text/Nearby Search Pro 和 12 次 Place Details Enterprise，则扣除上述月免费用量后约为 `$32 + $220 = $252/月`；这只估算这两个 SKU，不含地图、地理编码、路线、税和失败后的重复调用。通过候选集上限、FieldMask 和允许范围内的请求合并控制成本。

#### 许可约束（架构硬约束）

- Google Places 内容必须按政策显示 Google 及第三方署名；在地图上展示 Places 结果时使用 Google Map。
- 不预抓取、批量下载、建立竞争性地点数据库或将 Google 内容与其他地图混用。
- `place_id` 可长期保存；其他 Google Places 内容不得被当作永久自有事实。T203 不缓存名称、地址、分类、评分、开放时间、署名或负结果；`retrieved_at`/`expires_at` 只表达调用方的新鲜度边界，不授予存储权利。
- 用户或团队自行编写的备注、排序、预算和 itinerary 是自有派生数据，但不能复制 Google 评论正文形成数据集。
- 使用用户定位前取得同意，并允许撤回；隐私政策引用 Google Privacy Policy。

T206 据此把 `Place`、可长期保存的 opaque provider reference、`Source` 与逐事实 citation 分表。
`Source.storage_policy` 必须声明为 `application_owned`、`licensed_persistent` 或 `reference_only`；
canonical 附近查询只读取前两类且 name/location 来源必须当前有效。这个声明不是自动许可：Google
Places 的名称、地址、分类、评分和开放时间不得因存在 citation 就进入长期 canonical 字段；当前
只把允许长期保存的 place ID 放入 provider reference。若未来合同取得持久化权，需以新的 ADR、
明确 policy 和清理/留存流程启用，不能静默改变写入边界。

#### 替代方案

| 方案 | 优点 | 成本/配额/许可概要 | 采用条件 |
|---|---|---|---|
| HERE Geocoding & Search | 地图、搜索、路线一体化 | 按 HERE 当前 plan/transaction 定价；缓存与展示遵循 HERE 条款 | Google 在日本 POI 或公共交通验收失败，且商务报价更合适 |
| Mapbox Search + Directions | Web 地图可定制、SDK 成熟 | 按请求/MAU 分 SKU；永久 geocoding 与临时 geocoding 权利不同 | 产品需要强地图视觉定制并接受 Mapbox 数据条款 |
| OpenStreetMap + 自托管 Nominatim/Overpass | ODbL 开放数据、可自托管 | API 服务自建成本；公共实例有严格使用政策，禁止重负载 | 团队能运维导入、更新、容量并履行 ODbL attribution/share-alike |
| Foursquare Places | POI 分类与商业地点能力 | 按套餐/调用量；详情、照片和缓存权利需按合同确认 | 作为 POI 补充源，且不得与 Google 内容违规混合 |

官方依据：[Google Maps pricing list](https://developers.google.com/maps/billing-and-pricing/pricing)、[Places usage and billing](https://developers.google.com/maps/documentation/places/web-service/usage-and-billing)、[Places policies and attribution](https://developers.google.com/maps/documentation/places/web-service/policies)、[Place ID policy](https://developers.google.com/maps/documentation/places/web-service/place-id)、[Google Maps Platform terms](https://cloud.google.com/maps-platform/terms)。

### 3.6 路线：Google Routes API

使用 Compute Routes 给用户展示段路线，使用 Compute Route Matrix 获取候选点间时间。应用侧的确定性优化器负责访问顺序，不在 MVP 使用 Fleet Routing；只有在复杂时间窗求解需求出现后才评估 Route Optimization API 或 OR-Tools。

#### 公开价格与配额

| SKU | 每月免费用量 | 最低用量档单价/1,000 |
|---|---:|---:|
| Compute Routes Essentials | 10,000 requests | `$5.00` |
| Compute Route Matrix Essentials | 10,000 elements | `$5.00` |
| Compute Routes Pro | 5,000 requests | `$10.00` |
| Compute Route Matrix Pro | 5,000 elements | `$10.00` |
| Route Optimization Single Vehicle | 5,000 submissions | `$10.00` |

Matrix 按 `origins × destinations` 的 element 数计费。MVP 每日最多 10 个候选点进入矩阵，并在生成前计算 element 预算。T205 对请求内重复坐标去重后，在任何付费外呼前一次性原子预留完整 element 成本；拆批只解决单次 HTTP 上限，不分批做配额决策。Routes 的 QPM、waypoint、origin/destination 和单请求 element 上限依具体能力与项目 quota；部署时以 Cloud Console 实际值为准，并设置日配额。

#### 许可与替代方案

路线内容遵循 Google Maps Platform Terms、署名和缓存限制，前端在 Google Map 上展示。不得把路线响应积累为自有导航数据集。T205 不保存跨请求的距离/时长结果；“缓存”仅表示一次方法调用内对完全相同坐标去重并在返回前丢弃映射。

替代顺序为 HERE Routing、Mapbox Directions、开源 OSRM/Valhalla。OSRM/Valhalla 软件开源，但底层 OSM 数据受 ODbL 约束，且公共 demo server 不能作为生产 SLA。若日本公共交通是硬需求而 Google Routes 验收不足，应专项评估日本交通数据供应商，而不是用 LLM 猜测班次。

官方依据：[Routes usage and billing](https://developers.google.com/maps/documentation/routes/usage-and-billing)、[Routes policies](https://developers.google.com/maps/documentation/routes/policies)、[Google Maps pricing list](https://developers.google.com/maps/billing-and-pricing/pricing)。

### 3.7 天气：Open-Meteo Commercial Professional

2026-08-25 复审发现 Google Weather API 官方覆盖明确排除日本，与首发市场冲突，因此按 ADR 的
替代条件改用 Open-Meteo Commercial。所有生产调用使用固定的
`customer-api.open-meteo.com` 与 secret-manager API key；免费 endpoint 仅可用于非商业评估，
不得作为本产品生产后端。

Forecast API 最多提供未来 16 天。只有整段请求均落在目的地当地今天起的该窗口内才标记为
`forecast`；任一天超出则整段降级，避免混合结果。远期路径使用 `/v1/climate` 的偏差修正 CMIP6
日级数据并固定一个具备所需变量的模型以保持 v1 契约确定。该数据是气候投影估计，不是天气预报，
也不是 WMO 1991–2020 三十年气候常模；`climate_normal` 只是现有中立 DTO 的兼容枚举，UI 必须
显示“远期气候估计”。过去日期和 2050-01-01 之后的日期明确 unavailable，不由 LLM 补写。

#### 价格、配额与许可

- Standard 为 1M calls/month，但不包含 Historical、Climate、Ensemble 或 Satellite API；T204 的
  远期降级因此要求 Professional（5M calls/month）或 Enterprise。
- 商业计划为固定月调用预算、专用 endpoint 和 99.9% uptime target；应用仍以 Redis 独立限流和
  合并城市/日期请求防止异常消耗。Open-Meteo 每个开始的 14 日数据块按一个 commercial API call
  计量，因此 adapter 对最长 31 日窗口一次性扣除三个本地配额 token，而不是低估为一次调用。
- API 数据为 CC BY 4.0。缓存、归一化和展示必须保留 Open-Meteo attribution 并说明发生转换；
  同时提供 CC BY 4.0 许可链接；Climate 结果还必须署名 CMIP6。缓存只保存严格中立 DTO，不保存
  raw payload。

Google Weather 保留为后续候选，但只有其日本覆盖发生变化且重新通过覆盖/许可验收后才可启用；
第二替代为 OpenWeather，采用前重新核对所选产品的调用量、署名、缓存和再分发条款。

官方依据：[Open-Meteo Forecast API](https://open-meteo.com/en/docs)、
[Climate API](https://open-meteo.com/en/docs/climate-api)、
[commercial pricing](https://open-meteo.com/en/pricing)、
[CC BY licence](https://open-meteo.com/en/licence)、
[Google Weather coverage FAQ](https://developers.google.com/maps/documentation/weather/faq)。

## 4. 成本控制基线

上线前建立三类预算：

1. **固定基础设施预算**：AWS Calculator 生成，并包含计算、RDS、Redis/SQS、ALB、NAT、日志、备份和出口流量。
2. **每次规划变量成本**：分别记录 Places search/details、route matrix elements、weather requests、OpenAI tokens；每个 job 写入 cost telemetry。
3. **月度硬护栏**：AWS Budgets 和 Google Cloud Billing alerts；Google API 设置低于财务上限的 quota，避免账单系统延迟造成超支。

MVP 默认每次规划护栏：最多 20 个最终 POI 候选、每天最多 10 个进入路线矩阵的地点、天气按城市/日期窗口合并查询、同一任务最多一次自动工具重试。具体数字由 eval 结果调整，而非由 Agent 自行突破。

## 5. 后果

### 正面影响

- 单一 Google 地理数据生态减少地点 ID、坐标和地图展示不一致。
- AWS 东京区接近首发目的地和东亚用户，API、worker、身份与数据库治理统一。
- Provider protocol 仍保留更换供应商的能力。
- 清晰的市场边界让时区、语言、交通验收和 eval 数据集可控。

### 负面影响与缓解

- Google Places 许可限制长期缓存和跨地图混用。缓解：provider snapshot 与自有数据分离、短 TTL、长期只保存允许的 ID。
- Google Maps 的 Text/Nearby Search 是主要变量成本。缓解：FieldMask、候选上限、session token、quota 和调用成本追踪。
- AWS 小规模固定成本可能高于 PaaS。缓解：开发/预发布缩容，在公开测试前用 Calculator 决定是否改用 Cloud Run/PaaS。
- 日本公共交通结果依赖供应商覆盖。缓解：以固定城市验收集测量，失败则触发 HERE/本地供应商专项 ADR。
- 多供应商集中风险。缓解：所有调用经 adapter、标准 DTO 和 contract test；不让 Google 类型进入领域层。

## 6. 实施约束

- 所有密钥由环境变量注入，生产使用 Secrets Manager；前端 key 必须按 HTTP referrer 限制，服务端 key 按 API 和来源限制。
- 每个 provider tool 都要有严格 Pydantic 输入/输出、timeout、错误分类、quota/cost telemetry 和 mock contract tests。
- 使用 Google Places 数据的页面必须有合规署名；任何地图替换前先做数据混用许可审查。
- 数据库 schema 不得将 provider 返回内容误标为永久 canonical truth。
- T005 已输出可版本化的 [AWS 东京区 MVP 成本基线](../costs/aws-tokyo-mvp-estimate.md)；公开测试前在 AWS Pricing Calculator 保存共享估算，并再次截图/导出所有供应商配额与账单配置。

## 7. 复审触发条件

发生以下任一情况必须新建 ADR，而不是静默更换：

- Google Maps 单月费用超过既定预算 80%，或核心 API 配额无法获批；
- POI 搜索正确率、公共交通路线或天气覆盖未达到 eval 门槛；
- 产品进入中国大陆、EEA 或新的数据驻留司法辖区；
- 需要长期保存/再分发供应商地点、天气或路线内容；
- AWS 东京区不可满足成本、延迟、可用性或合规目标；
- 认证超过 10,000 MAU、需要企业 SSO，或安全风险要求 Cognito Plus。
