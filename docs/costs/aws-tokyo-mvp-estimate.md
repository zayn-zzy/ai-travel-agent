# AWS 东京区 MVP 成本基线

- 估算日期：2026-08-19
- 区域：AWS `ap-northeast-1`（东京）
- 计价口径：USD、730 小时/月、Linux/ARM、On-Demand、未含税
- 精度：架构预算，不是账单承诺；单价来自文末 AWS Price List 快照

本估算落实 ADR-0001 对 T005 的成本复审要求。它覆盖 Web、API、worker、
PostgreSQL/PostGIS、Redis、负载均衡和基础运维费用；OpenAI、Google Maps、
Cognito 超额用量等按调用计费项目仍在各自预算中单独追踪。

## 环境假设

规格中的 `0.25/0.5` 表示 `0.25 vCPU / 0.5 GB`。

| 环境 | Fargate | RDS PostgreSQL/PostGIS | ElastiCache Redis | 网络与流量 |
|---|---|---|---|---|
| dev | Web `0.25/0.5`、API `0.25/0.5`、worker `0.5/1`；每月运行 160–730 小时 | `db.t4g.micro` Single-AZ、20 GB gp3；160–730 小时 | `cache.t4g.micro` 单节点；160–730 小时 | 共享 ALB、1 NAT、10–25 GB NAT 流量 |
| staging | 与 dev 同规格；360–730 小时 | `db.t4g.small` Single-AZ、30 GB gp3；730 小时 | `cache.t4g.micro` 单节点；730 小时 | 共享 ALB、1 NAT、25–50 GB NAT 流量 |
| production | Web 2×`0.25/0.5`、API 2×`0.5/1`、worker `0.5/1`–`1/2` | `db.t4g.small` Multi-AZ 50 GB 至 `db.t4g.medium` Multi-AZ 100 GB | 2×micro 至 2×small，跨 AZ 主从 | 共享 ALB、2 NAT、100–250 GB NAT 流量、200 GB 互联网出口 |

日志按 dev 2 GB、staging 10 GB、production 50 GB/月估算；Secrets
Manager 分别按 6、6、8 个 secret。RDS 备份只计算超过实例总 provisioned
storage 的部分。dev 下限要求定时停机或销毁；RDS 停机仍收存储费，
ElastiCache、ALB 和 NAT 只有删除后才停止固定计费。

## 当前单价快照

| 项目 | 东京区单价 |
|---|---:|
| Fargate Linux/ARM vCPU | `$0.04045/vCPU-hour` |
| Fargate Linux/ARM memory | `$0.00442/GB-hour` |
| RDS `db.t4g.micro` Single-AZ | `$0.025/hour` |
| RDS `db.t4g.small` Single/Multi-AZ | `$0.050/$0.101 per hour` |
| RDS `db.t4g.medium` Multi-AZ | `$0.202/hour` |
| RDS gp3 Single/Multi-AZ | `$0.138/$0.276 per GB-month` |
| RDS 超额备份 | `$0.095/GB-month` |
| ElastiCache `cache.t4g.micro` | `$0.025/node-hour` |
| ElastiCache `cache.t4g.small` | `$0.049/node-hour` |
| ALB | `$0.0243/hour + $0.008/LCU-hour` |
| NAT Gateway | `$0.062/hour + $0.062/GB processed` |
| 公网 IPv4 | `$0.005/IP-hour` |
| 东京互联网出口（前 10 TB） | `$0.114/GB`，账户级前 100 GB/月免费 |
| CloudWatch Logs 标准摄入/存储 | `$0.76/GB` / `$0.033/GB-month` |
| Secrets Manager | `$0.40/secret-month + $0.05/10,000 calls` |

若运行镜像不能使用 ARM，Fargate Linux/x86 的东京单价为 `$0.05056/vCPU-hour`
和 `$0.00553/GB-hour`，计算部分约增加 25%。默认 20 GB Fargate ephemeral
storage 不另计费。

## 月成本结果

推荐基线采用私有 Fargate task 和 NAT Gateway：

| 项目 | dev | staging | production |
|---|---:|---:|---:|
| Fargate Web/API/worker | `$7.89–35.98` | `$17.74–35.98` | `$71.96–89.95` |
| RDS PostgreSQL/PostGIS | `$6.76–21.01` | `$40.64` | `$87.53–175.06` |
| ElastiCache Redis | `$4.00–18.25` | `$18.25` | `$36.50–71.54` |
| 共享 ALB | `$4.02–18.32` | `$19.20` | `$23.58` |
| NAT、NAT IPv4、ALB IPv4 | `$12.94–57.76` | `$57.76–59.31` | `$111.32–120.62` |
| CloudWatch | `$0–1.59` | `$7.47–11.43` | `$46.19–50.15` |
| Secrets Manager | `$2.40` | `$2.40` | `$3.20` |
| 超额 RDS 备份 | `$0–0.95` | `$0–2.85` | `$0–9.50` |
| 互联网出口 | `$0–1.14` | `$0–5.70` | `$11.40–22.80` |
| **预估总计/月** | **`$38–157`** | **`$163–196`** | **`$392–566`** |

生产下限的主要公式为：

```text
Fargate =
  2 × (0.25 × 0.04045 + 0.5 × 0.00442) × 730
+ 2 × (0.5  × 0.04045 + 1.0 × 0.00442) × 730
+ 1 × (0.5  × 0.04045 + 1.0 × 0.00442) × 730
= $71.96

RDS = 0.101 × 730 + 50 × 0.276 = $87.53
Redis = 2 × 0.025 × 730 = $36.50
ALB = (0.0243 + 1 LCU × 0.008) × 730 = $23.58
双 NAT 与公网地址 =
  2 × 0.062 × 730 + 4 × 0.005 × 730 + 100 × 0.062
= $111.32
```

ALB LCU 按新连接、活跃连接、处理字节和规则评估四个维度的最大值计费；
负载测试后必须用真实 LCU 替换这里的 dev/staging/production
`0.1/0.25/1` 假设。

## NAT 敏感性与护栏

生产双 NAT 在没有任何业务流量前的固定成本已约为：

```text
2 × $0.062 × 730 + 2 × $0.005 × 730 = $97.82/月
```

若 dev/staging 将 Fargate task 放在公网子网、分配公网 IPv4，并以安全组只允许
ALB 入站，估算可分别降至约 `$29–118` 和 `$118–155`；production 约
`$306–471`。该方案扩大公网地址面，需在 T504 安全评审后才能采用。生产默认
保留跨两个可用区的私有子网和双 NAT；优先用 VPC endpoint 降低 NAT 流量。

成本护栏：

- dev 资源按工作时间自动启停；闲置 NAT、ALB、Redis 必须销毁；
- AWS Budgets 设置 50%/80%/100% 告警；
- 可重试 worker 才允许 Fargate Spot，未把其最高约 70% 折扣计入基线；
- 公开测试和每次负载模型变化后，在 AWS Pricing Calculator 重新保存估算；
- 用 Cost Explorer 的 NAT bytes、ALB LCU、日志摄入、备份和跨 AZ 流量替换假设。

## 未计入项

- OpenAI、Google Places/Maps/Weather/Routes；
- Cognito 超免费 MAU、邮件和短信；
- ECR、Route 53、WAF、CloudFront、S3；
- 跨 AZ 应用流量、RDS T4g 超基线 CPU credit、customer-managed KMS key；
- AWS Support、税费及峰值自动扩容。

## 官方依据

精确区域单价来自 AWS 当前东京 Price List：

- [Amazon ECS/Fargate](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonECS/current/ap-northeast-1/index.json)
- [Amazon RDS](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonRDS/current/ap-northeast-1/index.json)
- [Amazon ElastiCache](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonElastiCache/current/ap-northeast-1/index.json)
- [Elastic Load Balancing](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSELB/current/ap-northeast-1/index.json)
- [Amazon EC2/NAT](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/current/ap-northeast-1/index.json)
- [Amazon VPC/IPv4](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonVPC/current/ap-northeast-1/index.json)
- [CloudWatch](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonCloudWatch/current/ap-northeast-1/index.json)
- [Secrets Manager](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSSecretsManager/current/ap-northeast-1/index.json)
- [Data Transfer](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSDataTransfer/current/ap-northeast-1/index.json)

计费规则参考 [Fargate pricing](https://aws.amazon.com/fargate/pricing/)、
[RDS for PostgreSQL pricing](https://aws.amazon.com/rds/postgresql/pricing/)、
[ELB pricing](https://aws.amazon.com/elasticloadbalancing/pricing/)、
[VPC pricing](https://aws.amazon.com/vpc/pricing/) 和
[RDS backup cost](https://aws.amazon.com/blogs/database/demystifying-amazon-rds-backup-storage-costs/)。
上线规格冻结后，还应在 [AWS Pricing Calculator](https://calculator.aws/) 保存一份
可共享估算；本文件是可版本化、可审查的当前导出基线。
