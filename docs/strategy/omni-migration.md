# Atlas → Omni 迁移指南 v1.0

> 从个人版（Atlas）平滑升级到企业版（Omni）。
> 本指南面向 Atlas 现有用户、IT/管理员、以及评估期的团队。

---

## 0. 谁需要看这篇？

| 角色 | 关注章节 |
|---|---|
| Atlas 个人用户，团队规模 ≤ 3 | §1 决策矩阵、§2 升级路径 A |
| 准备做团队部署的 IT/Admin | §2 升级路径 B、§3 数据迁移、§5 部署 |
| 安全/合规负责人 | §4 权限模型差异、§7 合规清单、Trust Center |
| 准备给老板汇报 ROI 的人 | §1 决策矩阵 + 销售路演 HTML |

---

## 1. 我到底要不要升级？决策矩阵

### 1.1 留在 Atlas 就够了

满足以下**全部**条件，建议继续用 Atlas：

- 使用者 1–3 人，互相完全信任，可共享同一份数据
- 数据量 < 100k 文件，单机性能可承受
- 不涉及客户合规审查、SOC2/ISO27001 要求
- 不需要按团队/项目隔离知识
- 没有审计、回收、SSO 等企业刚需

**Atlas 已经能干的事，不要为了"升级"而升级**。

### 1.2 应该考虑 Omni

出现以下**任意一条**，就到了升级窗口：

| 信号 | 说明 |
|---|---|
| 团队 > 5 人 | 数据共享 vs 隔离的需求开始撕裂 |
| 出现敏感文档（合同/薪资/客户 PII） | 全员可见的 Atlas 模型不再适用 |
| HR / 法务 / 销售 任一进入系统 | 各部门要求自己的"看得见的范围" |
| IT 要求 SSO（Okta/AzureAD/飞书/钉钉） | Atlas 无 SSO |
| 需要应付审计 | Atlas 无审计日志（只有决策日志） |
| 数据量 > 200k 文件 | SQLite + 本地 Chroma 开始抖动 |
| 多人同时编辑标签/审批提议 | Atlas 没有协作冲突解决 |
| 法务问"数据存哪？谁能看？怎么撤回？" | 需要明确的多租户回答 |

> 经验值：5 人是社会学拐点，> 5 人后"我们都看一份"会快速崩塌。

### 1.3 还不到升级时机的边界

- **3 人小团队 + 高度信任**：先用 Atlas + 共享文件夹方案撑一阵
- **临时项目**：考虑用 Atlas + 项目结束归档，而不是上 Omni
- **预算紧 + 数据敏感度低**：Omni 的 RBAC 和审计是有成本的，敏感度低就不要为这些买单

---

## 2. 升级路径

### 路径 A：单用户 → 自己开个 Org（轻量）

适合：个人用户想体验 Omni 的协作能力，或为未来扩张做准备。

```
Atlas (本机)                     Omni (Cloud / Self-Host)
  ├─ 全部数据                    ├─ Org: <你的名字>
  ├─ 决策日志                    │   └─ Workspace: Personal
  └─ 标签 / 实体                 │       ├─ Team: Just Me
                                 │       └─ 全部文件 (visibility=private)
                                 ├─ User: 你
                                 └─ Membership: Owner
```

- 全部文件默认 `visibility=private`，与 Atlas 体验一致
- 想邀请人时再创建 Team / 改 visibility，0 改造成本
- 适合 freelancer、独立顾问、研究员

### 路径 B：团队迁移（重点路径）

适合：3–50 人团队，IT/管理员主导。

```
Phase 0: 评估 (1 周)
  ├─ 跑过 Atlas 的同事确认体验差异
  ├─ IT 评估部署模式（Cloud vs Self-Host）
  ├─ 确定预算 / SSO 提供商
  └─ 决定首批迁入的团队

Phase 1: 试点 (2-3 周)
  ├─ 部署 Omni（见 §5）
  ├─ 配置 Org / 一个 Workspace / 一个 Team
  ├─ 5 个种子用户，迁入个人 Atlas 数据
  ├─ 验证：搜索体验、权限、审批流
  └─ 收集反馈调整

Phase 2: 扩张 (4-8 周)
  ├─ 加入第二、第三个 Team
  ├─ 配置 SSO / SCIM
  ├─ 接入企业数据源（GDrive / Notion / Slack）
  ├─ 制定治理规则（默认 visibility / 审批策略）
  └─ 培训 Workspace Admin

Phase 3: 全面切换 (持续)
  ├─ Atlas 逐步只读化
  ├─ 旧数据归档为 Workspace Archive
  ├─ 新进入员工只用 Omni
  └─ 6 个月后下线 Atlas
```

### 路径 C：从零开始（不走 Atlas）

适合：直接评估 Omni 的新客户。

跳过本指南 §3，直接看 §5 部署 + Trust Center。

---

## 3. 数据迁移

### 3.1 Atlas 数据导出

Atlas v0.2 自带导出能力：

```bash
# 在 Atlas 项目目录
python -m atlas.cli export --output ./atlas-export.tar.gz
```

导出包含：

```
atlas-export.tar.gz
├── manifest.json              # 版本信息 + 文件计数
├── files.jsonl                # 文件元数据（每行一个 file 记录）
├── tags.jsonl                 # 标签 / 实体 / 别名
├── decisions.jsonl            # 决策日志
├── proposals.jsonl            # 历史提议（已应用/拒绝）
├── original/                  # 原始文件（按 sha256 命名）
│   ├── ab/abcd...pdf
│   └── ...
└── llm_calls.jsonl            # 成本日志（可选不导）
```

### 3.2 Omni 导入

```bash
# 假设你已经创建了 Org + Workspace
omni admin import \
    --source ./atlas-export.tar.gz \
    --target-org acme \
    --target-workspace personal-knowledge \
    --owner alice@acme.com \
    --default-visibility private \
    --default-team my-stuff
```

导入器做这些事：

1. 校验 `manifest.json`，对齐 schema 版本（Atlas v0.1 / v0.2 都支持）
2. 为每个 Atlas 文件创建 Omni `file` 记录，写入：
   - `org_id` = 目标 Org
   - `workspace_id` = 目标 Workspace
   - `team_id` = `default-team`
   - `owner_id` = `owner`
   - `visibility` = `default-visibility`
3. 复制原始文件到 Omni 对象存储（S3 / MinIO / 本地卷）
4. 重建向量（**强烈建议在 Omni 这边重新 embed**，因为可能换了模型）
5. 标签和实体迁移到对应 Workspace 的命名空间
6. 决策日志写入 `audit_log`，操作者标记为 `imported_from_atlas`
7. 历史提议**不导入**（已经历史，不再有意义），但保留计数统计

### 3.3 迁移后的数据归属

| Atlas 概念 | → | Omni 概念 |
|---|---|---|
| 单一数据库 | → | 一个 Org 下的一个 Workspace |
| 所有文件 | → | 默认归 owner，`visibility=private`，可被 owner 后续调整 |
| Tags | → | Workspace 级别命名空间（不串到别的 Workspace） |
| 决策日志 | → | 写入 `audit_log`，但标记为历史 |
| 成本日志 | → | 转入 Org 级别成本看板 |

### 3.4 反向回滚（万一不爽想回 Atlas）

我们承诺：**任何 Omni 用户都能在 30 天内拿回完整可用的 Atlas 兼容导出**。

```bash
omni admin export \
    --user alice@acme.com \
    --format atlas-v0.2 \
    --output ./alice-rollback.tar.gz
```

导出格式与 Atlas 原生导出 100% 兼容，可直接 `atlas import`。

> 这是反垄断条款。我们不靠锁定客户。

---

## 4. 权限模型差异（最重要的概念变化）

### 4.1 思维模式切换

| Atlas | Omni |
|---|---|
| 我有的就是大家有的 | 默认私有，明确赋权才共享 |
| 一个标签库 | 一个 Workspace 一套标签 |
| 一个搜索结果 | 搜索 = 我的范围 ∩ 我有权限的部分 |
| 决策日志 | 审计日志（更严格、不可改）|

### 4.2 文件可见性三态

```
private  ─── 只有 owner 看得到
team     ─── owner + 所在 Team 看得到
ws       ─── 整个 Workspace 看得到（最宽，仅 Workspace Admin 可设）
```

> 注意：**没有 "public" 这一档**。Omni 不允许跨 Org 公开。
> 跨 Org 共享走"邀请协作者作为 Guest"路径。

### 4.3 搜索与权限的耦合

Atlas 搜索：直接跑 Chroma 相似度。

Omni 搜索：
1. 先解析当前用户的可见范围 → 一组 `(workspace_id, team_id, visibility)` 元组
2. pgvector 查询 WHERE 子句注入这组过滤
3. 结果再走 LLM rerank
4. 任何一步都不能 bypass 权限

迁移后用户看到的搜索结果**会比 Atlas 时代少**——这是预期，不是 bug。

### 4.4 审批流的变化

Atlas 提议：单人审批，审批 = 应用。

Omni 提议：可配置审批阈值。

```yaml
# workspace policy
proposal_policy:
  rename_tag:    { approvers: 1, can_self_approve: true  }
  merge_tags:    { approvers: 2, can_self_approve: false }
  split_tag:     { approvers: 1, can_self_approve: true  }
  emerging:      { approvers: 1, can_self_approve: true  }
  cluster_split: { approvers: 2, can_self_approve: false }
  delete_*:      { approvers: 2, can_self_approve: false }
```

迁过去后，原来你一人能干的事，可能要找队友点同意。

### 4.5 标签命名空间

Atlas：标签是全局的。

Omni：标签 scope 在 Workspace。**两个 Workspace 都叫"客户"的标签是不同对象**。

迁移后想把 Personal 的"读书笔记"和团队 Workspace 的"读书笔记"打通，需要在 Omni 这边显式做"Tag Link"操作。

---

## 5. 部署模式选择

### 5.1 Cloud（SaaS）

最快，最少运维。

- US / EU / APAC 三 Region 可选
- 单租户隔离 by `org_id` + 行级安全
- 数据加密静态 + 传输
- 我们运维一切

适合：50 人以下团队，没有强 data residency 要求。

### 5.2 Single-Tenant Cloud

我们在你选定的云账号里给你拉一套独立的 Omni。

- AWS / Azure / GCP 都行
- 你拥有数据库、存储桶、日志
- 我们维护代码版本和 SLA

适合：50–500 人，有 data residency 要求，但没有专职 SRE。

### 5.3 Self-Hosted

最大控制权。

最低硬件要求：

```
Production 100 用户:
  - 1× API 节点  (4 vCPU / 16 GB RAM)
  - 1× Worker    (8 vCPU / 32 GB RAM)  ← 跑 ingest
  - PostgreSQL   (4 vCPU / 16 GB / 500 GB SSD, with pgvector)
  - Redis         (2 vCPU / 4 GB)
  - 对象存储      (S3 兼容, 起步 1TB)
  - Reverse proxy (Nginx / Traefik)
```

```
Production 1000 用户:
  - 3× API 节点  (Auto-scaled)
  - 3× Worker    (GPU 可选，加速音视频)
  - PostgreSQL HA (主备 + 只读副本)
  - Redis Cluster
  - S3 / MinIO 集群
  - Observability (Prometheus + Grafana + Loki)
```

适合：金融/医疗/政府/大企业、有 SRE 团队。

### 5.4 部署清单（共通）

```bash
# 1. 准备数据库
createdb omni
psql omni -c "CREATE EXTENSION vector;"
psql omni -c "CREATE EXTENSION pg_trgm;"

# 2. 设置环境
cp .env.example .env
# 填入：
# - DATABASE_URL=postgresql+psycopg://...
# - OBJECT_STORAGE=s3://omni-prod-files
# - REDIS_URL=redis://...
# - ANTHROPIC_API_KEY=sk-ant-...
# - SSO_PROVIDER=okta  (或 azuread / google / saml)
# - SSO_METADATA_URL=...
# - SCIM_TOKEN=...
# - ENCRYPTION_KEY_KMS_ARN=...

# 3. 数据库迁移
omni admin db migrate

# 4. 创建 root org
omni admin org create --name "Acme" --owner-email alice@acme.com

# 5. 启动
docker compose up -d
# or
kubectl apply -f deploy/k8s/

# 6. 健康检查
curl https://omni.acme.com/health
```

---

## 6. 用户体验差异速查

| 操作 | Atlas | Omni |
|---|---|---|
| 上传文件 | 拖进去就完事 | 选 Workspace + Team + Visibility（有默认值）|
| 搜索 | 全库搜 | 搜你能看到的部分 |
| 改标签 | 直接改 | 看是谁的文件 / 是否需要审批 |
| 接受重构提议 | 单人点同意 | 可能需要 2 人通过 |
| 看审计 | 决策日志 | 审计日志 + Trust Center 报表 |
| 分享给同事 | 复制文件 | 改 visibility 或加 ACL |
| 离职处理 | 删账号删数据 | SCIM 触发 → 数据归属转移 + 用户停用，数据保留 |
| 下载原文件 | 直接 | 需 view 权限，下载行为入审计 |
| 查月度成本 | /cost 页 | Org / Workspace / Team / User 多层级看板 |
| 备份 | 一个命令 | 我们替你做（Cloud）/ 你的 SRE 做（Self-Host）|

---

## 7. 合规与审计准备清单

迁完之后，立刻做这些事：

- [ ] 决定**默认可见性**（推荐 `private`，倒逼显式赋权）
- [ ] 决定**敏感词清单**（含这些词的文件强制 `private`，可由 LLM 实时打标）
- [ ] 配置 SSO，关闭密码登录通道
- [ ] 配置 SCIM，让 IDP 离职流自动联动
- [ ] 配置 IP 白名单（如适用）
- [ ] 配置审计日志保留期（默认 365 天，金融建议 2555 天 / 7 年）
- [ ] 选定数据驻留 region 并锁定
- [ ] 邀请 DPO / 法务在 Trust Center 验收 SOC2 报告
- [ ] 培训 Workspace Admin 看 audit log
- [ ] 跑一次 fire drill：模拟员工离职，看 SCIM → 数据归属转移是否顺畅

详细安全模型见单独的 Trust Center 文档。

---

## 8. 常见问题

**Q1：Atlas 的浏览器扩展能继续用吗？**
能。Omni 提供同一个扩展的企业版，区别仅在于多 Workspace 选择器。

**Q2：迁过去后我能拿回数据吗？**
随时可以，30 天内导出 Atlas 兼容包，无任何阻拦。

**Q3：能选自己的 LLM 吗（不是 Anthropic）？**
Phase 2 起支持 LLM Provider 抽象层，可接 OpenAI / Azure OpenAI / Bedrock / 本地 vLLM。Atlas 时代默认 Anthropic 不变，Omni 这层是配置项。

**Q4：可以同时跑 Atlas（个人）+ Omni（公司）吗？**
完全可以。一个推荐姿势：私人/家庭文档放 Atlas，公司文档全部走 Omni。两个浏览器扩展可以并存。

**Q5：会用我们的数据训练你们的模型吗？**
**不会**。这是合同条款，不是营销话术。Trust Center 章节有完整数据流图。

**Q6：要花多少钱？**
试点期免费，正式期按席位 + 用量计费。具体见销售路演文档。

**Q7：迁移失败怎么办？**
导入器是幂等的，可以反复跑。万一中途失败，回滚命令一行就清空那个 Workspace。Atlas 那边数据始终不动。

**Q8：Atlas 的决策日志会不会污染审计日志？**
不会。导入的决策记录会标记 `source: atlas-import`，审计 UI 默认折叠这部分，需要时再展开。

**Q9：如果我们公司只有 4 个人，但有合规要求？**
直接上 Omni，不用纠结。规模小不是反对它的理由，需求决定。

**Q10：数据物理上存在哪？我能审计存储位置吗？**
Cloud 客户：选 Region 时已锁定。
Self-Host 客户：你自己的机器你说了算，我们提供 verify 命令检查物理存储位置与配置一致。

---

## 9. 时间表参考（10 人团队示例）

```
W1     评估 + 试点用户征集
W2     部署 Omni（Cloud SaaS）+ 配 SSO
W3     5 个种子用户 import Atlas 数据
W4-5   日常使用，收集 friction，调整 visibility 默认值
W6     第二批 5 用户加入 + 配 SCIM
W7-8   接入 GDrive / Slack 数据源
W9     全员切换，Atlas 进入只读
W10    审计日志验收 + Workspace Admin 培训
W11+   常态化运营
```

---

## 10. 联系人

- 升级咨询：sales@omni.example
- 技术支持：support@omni.example
- 安全问题：security@omni.example
- 法务/合规：legal@omni.example

---

> **Atlas 是个人的爪子，Omni 是组织的脊椎。
> 升级不是为了堆功能，是为了在更复杂的关系里继续保持秩序。**
