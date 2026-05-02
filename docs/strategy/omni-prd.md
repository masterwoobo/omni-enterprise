# Omni — 企业版自组织知识系统 · 详细 PRD

**版本**：v1.0 — 立项规划
**作者**：Ferris × Claude
**最后更新**：2026-05-02
**关联文档**：
- 策划案：`omni-proposal.html`
- UI 预览：`omni-ui-preview.html`
- Atlas v0.2 PRD：`personal-knowledge-system-prd.md`
- Atlas → Omni 迁移：`omni-migration.md`

---

## 一、范围与定位

Omni 是 Atlas 的**企业版本**——继承 Atlas 全部内核能力（摄入 / 理解 / 检索 / 自重构 / 决策可解释），但为团队、部门、企业的协作 / 合规 / 扩展挑战重做架构、数据模型、权限系统和商业模型。

**v1 在 Atlas v0.2 之上额外要做的事**：

| 能力维度 | 新增 |
|---|---|
| 多租户 | Organization → Workspace → Team → User 四层 |
| 认证 | SAML / OIDC SSO + SCIM provisioning |
| 授权 | 基于 ABAC 的细粒度权限，传播到向量索引 |
| 协作 | @提及 / 评论 / 多人提议评审 / 团队记忆问答 |
| 集成 | Slack / GDrive / Notion / Confluence / Jira / 邮件 / Webhook |
| 规模 | Postgres + pgvector + S3，百万级文件量 |
| 治理 | 完整审计 / 数据驻留 / 字段级加密 / SOC 2 |
| LLM | 多模型路由 + BYO 部署（Azure / 私有部署） |
| 部署 | SaaS 多租户 / 自托管 K8s |

---

## 二、用户与场景

### 2.1 用户角色矩阵

| 角色 | 默认权限 | 典型用户 |
|---|---|---|
| **Org Owner** | 全部，含计费、销毁数据、修改 SSO | CEO / CTO / IT 主管 |
| **Org Admin** | 管理成员、Team、集成；不可删 Org | IT / 安全 |
| **Workspace Admin** | 管理本 Workspace 内的所有事 | 部门负责人 |
| **Team Admin** | 管理本 Team 的成员、文件、提议 | 团队 Lead |
| **Member** | 本 Workspace 内所有可见 + 个人 Drawer | 普通员工 |
| **Guest** | 仅指定共享的资源；不可看其他 | 外部合作 / 顾问 |
| **API Service** | 受限范围；通过 API token | 集成 / 自动化 |

### 2.2 五个核心使用场景（详见策划案）

1. 新员工 onboarding 加速
2. 架构决策可追溯
3. 客户记忆永远在线
4. 审计准备时间从周到分钟
5. 跨团队"造过的轮子"自动发现
6. 取代影子 AI 工具的合规出口

---

## 三、数据模型

### 3.1 多租户层级（核心）

```
Organization (1)
  └─ Workspace (n)        e.g., 一家公司里 Acme-Engineering、Acme-Sales
       ├─ Team (n)        e.g., Engineering 下的 Backend / Frontend / Infra
       │   └─ TeamMembership (User × Team)
       └─ Membership (User × Workspace × Role)

User (n)
  ├─ OrgMembership (User × Org × Role)
  └─ TeamMembership (链上)
```

### 3.2 SQL Schema（PostgreSQL）

```sql
-- ============================================================
-- 租户层
-- ============================================================
CREATE TABLE organizations (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name        text NOT NULL,
    slug        text UNIQUE NOT NULL,           -- 用于子域名/URL
    plan        text NOT NULL DEFAULT 'team',   -- team | business | enterprise
    sso_enabled boolean DEFAULT false,
    sso_metadata jsonb,                          -- SAML/OIDC 配置
    data_residency text DEFAULT 'us',            -- us | eu | ap
    monthly_budget_usd numeric,
    created_at  timestamptz DEFAULT now()
);

CREATE TABLE workspaces (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id      uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    name        text NOT NULL,
    slug        text NOT NULL,
    created_at  timestamptz DEFAULT now(),
    UNIQUE (org_id, slug)
);
CREATE INDEX idx_workspaces_org ON workspaces(org_id);

CREATE TABLE teams (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    name         text NOT NULL,
    slug         text NOT NULL,
    created_at   timestamptz DEFAULT now(),
    UNIQUE (workspace_id, slug)
);

-- ============================================================
-- 用户与成员关系
-- ============================================================
CREATE TABLE users (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email        citext UNIQUE NOT NULL,
    name         text,
    avatar_url   text,
    created_at   timestamptz DEFAULT now()
);

CREATE TABLE org_memberships (
    user_id      uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    org_id       uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    role         text NOT NULL CHECK (role IN ('owner','admin','member','guest')),
    created_at   timestamptz DEFAULT now(),
    PRIMARY KEY (user_id, org_id)
);

CREATE TABLE team_memberships (
    user_id      uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    team_id      uuid NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    role         text NOT NULL CHECK (role IN ('admin','member')),
    created_at   timestamptz DEFAULT now(),
    PRIMARY KEY (user_id, team_id)
);

-- ============================================================
-- 文件 — 继承 Atlas 的 schema 并加权限字段
-- ============================================================
CREATE TABLE files (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id  uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    -- 权限范围（visibility）
    visibility    text NOT NULL CHECK (visibility IN
                  ('workspace','team','private','restricted')),
    team_id       uuid REFERENCES teams(id) ON DELETE SET NULL,
    -- restricted = 显式 ACL，见 file_acls
    owner_user_id uuid NOT NULL REFERENCES users(id),
    -- 内容字段同 Atlas
    title         text,
    summary       text,
    raw_text      text,
    keywords      jsonb,
    content_type  text,
    suggested_tags jsonb,
    entities      jsonb,
    user_note     text,
    source        jsonb,                         -- {kind, integration, original_id, ...}
    sha256        text,
    mime_type     text,
    size_bytes    bigint,
    -- 索引和 lifecycle
    embedding     vector(384),                   -- pgvector
    status        text DEFAULT 'pending',
    created_at    timestamptz DEFAULT now(),
    processed_at  timestamptz
);
CREATE INDEX idx_files_workspace ON files(workspace_id);
CREATE INDEX idx_files_team ON files(team_id) WHERE team_id IS NOT NULL;
CREATE INDEX idx_files_visibility ON files(workspace_id, visibility);
CREATE INDEX idx_files_embedding ON files USING ivfflat (embedding vector_cosine_ops);

CREATE TABLE file_acls (
    file_id      uuid NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    grantee_type text NOT NULL CHECK (grantee_type IN ('user','team')),
    grantee_id   uuid NOT NULL,
    permission   text NOT NULL CHECK (permission IN ('read','comment','edit','admin')),
    granted_by   uuid NOT NULL REFERENCES users(id),
    granted_at   timestamptz DEFAULT now(),
    PRIMARY KEY (file_id, grantee_type, grantee_id)
);
```

### 3.3 协作类表

```sql
-- 协作式提议（取代 Atlas 的 proposals）
CREATE TABLE proposals (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    type            text NOT NULL,
    status          text NOT NULL DEFAULT 'pending',
    target_tags     jsonb,
    target_file_ids jsonb,
    proposed_name   text,
    reasoning       text,
    confidence      int,
    evidence        jsonb,
    -- 投票阈值
    required_votes  int DEFAULT 3,
    created_at      timestamptz DEFAULT now(),
    decided_at      timestamptz
);

CREATE TABLE proposal_votes (
    proposal_id  uuid NOT NULL REFERENCES proposals(id) ON DELETE CASCADE,
    user_id      uuid NOT NULL REFERENCES users(id),
    vote         text NOT NULL CHECK (vote IN ('agree','neutral','reject')),
    voted_at     timestamptz DEFAULT now(),
    PRIMARY KEY (proposal_id, user_id)
);

CREATE TABLE comments (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    target_type  text NOT NULL CHECK (target_type IN ('file','proposal')),
    target_id    uuid NOT NULL,
    user_id      uuid NOT NULL REFERENCES users(id),
    body         text NOT NULL,
    mentions     jsonb,                          -- [user_id]
    created_at   timestamptz DEFAULT now()
);

CREATE TABLE mentions (
    user_id      uuid NOT NULL REFERENCES users(id),
    target_type  text NOT NULL,
    target_id    uuid NOT NULL,
    created_at   timestamptz DEFAULT now(),
    seen_at      timestamptz
);
```

### 3.4 治理与合规

```sql
-- 全部用户行为不可篡改
CREATE TABLE audit_log (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id       uuid NOT NULL REFERENCES organizations(id),
    user_id      uuid REFERENCES users(id),       -- null = system
    action       text NOT NULL,                   -- e.g., 'file.view', 'sso.login'
    target_type  text,
    target_id    uuid,
    metadata     jsonb,                           -- ip, user_agent, request_id, ...
    created_at   timestamptz DEFAULT now()
);
CREATE INDEX idx_audit_org_time ON audit_log(org_id, created_at DESC);

-- LLM 调用计费（含 org/workspace/team 维度）
CREATE TABLE llm_calls (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          uuid NOT NULL REFERENCES organizations(id),
    workspace_id    uuid REFERENCES workspaces(id),
    team_id         uuid REFERENCES teams(id),
    user_id         uuid REFERENCES users(id),
    purpose         text,
    model           text,
    input_tokens    int,
    output_tokens   int,
    cost_usd        numeric(10,6),
    created_at      timestamptz DEFAULT now()
);

-- 集成连接器
CREATE TABLE integrations (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    type            text NOT NULL,                -- slack | gdrive | notion | ...
    config          jsonb,
    credentials_enc bytea,                        -- 加密存储
    status          text DEFAULT 'active',
    last_synced_at  timestamptz,
    created_at      timestamptz DEFAULT now()
);
```

---

## 四、权限模型（核心设计）

### 4.1 资源-动作矩阵

```
资源              Owner  OrgAdmin  WSAdmin  TeamAdmin  Member  Guest
─────────────────────────────────────────────────────────────────
Org settings       ✓     ✓         ·        ·          ·       ·
Billing            ✓     ✓         ·        ·          ·       ·
Org member CRUD    ✓     ✓         ·        ·          ·       ·
Workspace CRUD     ✓     ✓         own      ·          ·       ·
Workspace member   ✓     ✓         own      own team   ·       ·
Team CRUD          ✓     ✓         own ws   ·          ·       ·
File workspace     R/W   R/W       R/W      R/W        R/W     [shared]
File team          R/W   R/W       R/W      own team   own team [shared]
File private       owner only    (always; not even Owner sees others' private)
Proposal vote      ✓     ✓         ✓        ✓          ✓       ·
Audit log          ✓     ✓         own ws   ·          ·       ·
```

### 4.2 权限解析算法

每次访问文件时：

```python
def can_user_see_file(user: User, file: File) -> bool:
    # 1. 用户必须是该 workspace 的成员
    if not is_workspace_member(user, file.workspace_id):
        return False

    # 2. 按 visibility 判定
    if file.visibility == 'workspace':
        return True
    if file.visibility == 'team':
        return is_team_member(user, file.team_id)
    if file.visibility == 'private':
        return file.owner_user_id == user.id
    if file.visibility == 'restricted':
        # 显式 ACL 列表
        return has_acl_grant(user, file.id, 'read')

    return False
```

### 4.3 权限信息直接进向量索引

避免后过滤导致的性能 / 召回率问题：

```python
# pgvector 上 ivfflat 索引 + WHERE 子句过滤
SELECT id, 1 - (embedding <=> :query_vec) AS score
FROM files
WHERE workspace_id = :ws_id
  AND status = 'ready'
  AND (
    visibility = 'workspace'
    OR (visibility = 'team' AND team_id = ANY(:user_team_ids))
    OR (visibility = 'private' AND owner_user_id = :user_id)
    OR (visibility = 'restricted' AND id IN (
        SELECT file_id FROM file_acls
        WHERE grantee_id = :user_id OR grantee_id = ANY(:user_team_ids)
    ))
  )
ORDER BY embedding <=> :query_vec
LIMIT 30;
```

### 4.4 SCIM 自动 provisioning

支持 SCIM 2.0 协议，IdP（Okta / Azure AD / Google）添加用户时自动建账户、分配 Team。
SCIM 端点：

```
GET    /scim/v2/Users
POST   /scim/v2/Users          创建
PUT    /scim/v2/Users/{id}     完整更新
PATCH  /scim/v2/Users/{id}     部分更新
DELETE /scim/v2/Users/{id}     ⚠ 实际是 deactivate，不真删
GET    /scim/v2/Groups         Team 映射
```

---

## 五、集成抽象层

所有外部数据源走统一接口：

```python
class Integration(Protocol):
    type: str

    def authenticate(self, config: dict) -> Credentials: ...
    def list_resources(self, creds: Credentials) -> list[Resource]: ...
    def fetch_resource(self, creds, resource_id) -> RawContent: ...
    def subscribe_changes(self, creds, callback) -> SubscriptionId: ...
    def get_permissions(self, creds, resource_id) -> list[Permission]: ...
```

### 5.1 已规划集成

| 集成 | 摄入方式 | 权限传播 | 实时性 |
|---|---|---|---|
| Slack | Bot + Events API | 频道成员 → Team 映射 | 实时（< 5s） |
| Google Drive | Push notifications | Drive 共享设置 → file ACL | 准实时（< 5min） |
| Notion | Webhook + 增量 API | Page sharing → file ACL | 准实时 |
| Confluence | Atlassian Connect | Space 权限 → Team | 增量（每小时） |
| GitHub | App + Webhook | Repo 可见性 → file ACL | 实时 |
| Jira | Atlassian Connect | Project 权限 → Team | 准实时 |
| Email | Forward-to drop-box | 发件人 → User mapping | 实时 |
| Webhook 通用 | API token | 元数据声明 | 实时 |

### 5.2 权限传播规则

```python
# 例：Slack 私有频道里的消息
# Slack channel "#executive" 只有 5 个人能看
# → ingest 时给文件的 visibility 设为 "restricted"
# → file_acls 写 5 个 user_id
# 任何 Workspace 内的其他人都搜不到这些消息
```

**关键**：**永远收紧**，不放宽。如果 Slack 是公开频道但 Workspace 默认是 team-only，文件以 team-only 入库，宁可少看到不可越权看到。

---

## 六、关键 API 设计

```
认证：
  POST /auth/sso/saml          SAML 流程
  POST /auth/sso/oidc          OIDC 流程
  POST /auth/api-token         创建服务账号 token
  POST /scim/v2/Users          SCIM 自动 provisioning

租户管理：
  GET   /orgs/{org}/workspaces
  POST  /orgs/{org}/workspaces
  GET   /workspaces/{ws}/teams
  POST  /workspaces/{ws}/teams
  GET   /workspaces/{ws}/members
  POST  /workspaces/{ws}/members        邀请新成员

摄入（兼容 Atlas API）：
  POST  /workspaces/{ws}/ingest/text
  POST  /workspaces/{ws}/ingest/url
  POST  /workspaces/{ws}/ingest/upload  + visibility 字段
  POST  /workspaces/{ws}/ingest/directory

检索（继承 Atlas，加 visibility 过滤）：
  GET   /workspaces/{ws}/search?q=...&visibility=team

团队记忆问答（Omni 独有）：
  POST  /workspaces/{ws}/qa
        body: { question, history?: [...] }
        return: { answer, citations: [{file_id, snippet, score}] }

协作：
  POST  /proposals/{id}/vote
        body: { vote: 'agree'|'neutral'|'reject', comment?: str }
  POST  /proposals/{id}/comments
        body: { body, mentions: [user_id] }
  POST  /files/{id}/comments
        body: { body, mentions: [user_id] }
  GET   /me/mentions                     未读 @

集成：
  GET   /workspaces/{ws}/integrations
  POST  /workspaces/{ws}/integrations    OAuth/Token 配置
  POST  /workspaces/{ws}/integrations/{int}/sync   触发增量同步
  DELETE /workspaces/{ws}/integrations/{int}        断开

治理 & 计费：
  GET   /orgs/{org}/audit_log?since=...   完整可导出
  GET   /orgs/{org}/audit_log/export      SOC 2 友好格式
  GET   /orgs/{org}/usage                 token / cost 按 ws/team/user 切片
  POST  /orgs/{org}/data/export           全量备份
  POST  /orgs/{org}/data/destroy          ⚠ 销毁数据（30 天宽限期）

Webhook（出向）：
  workspace.member.added
  file.created / file.shared / file.deleted
  proposal.created / proposal.accepted
  audit.access_denied
```

---

## 七、性能目标

| 操作 | 文件量级 | 目标 | 实现路径 |
|---|---|---|---|
| 单文件 ingest | - | < 30s | 异步队列 + worker pool |
| 检索响应 | 100k | < 1s | pgvector ivfflat + 过滤前置 |
| 检索响应 | 1M | < 2s | 分片 + HNSW 索引 |
| 团队记忆问答 | 10k | < 5s | 向量召回 → LLM 综合 |
| 实时同步（Slack） | - | < 5s | Events API + 异步 ingest |
| 自重构（每日） | 100k | < 30min | 增量聚类 |

---

## 八、合规与安全

详见 `omni-trust.html`。要点：

- **SOC 2 Type II**（年审）
- **GDPR / EU DPF**（数据驻留可选 EU）
- **ISO 27001**（信息安全管理体系）
- **字段级加密**（敏感字段 + BYO KMS 选项）
- **完整审计日志**（不可篡改 + WORM 选项）
- **数据销毁 SLA**：合同终止后 30 天完整删除（含备份）
- **BYO LLM**：Anthropic / OpenAI / Azure OpenAI / 私有部署

---

## 九、部署

### 9.1 SaaS（默认）

- 区域：us-east（默认）/ eu-west / ap-northeast
- Postgres：托管（RDS / Aurora）
- 向量：pgvector（同 Postgres，避免跨服务延迟）
- 对象存储：S3 兼容
- LLM：Anthropic 默认；Azure OpenAI 可选
- CDN：Cloudflare 静态资源

### 9.2 自托管（Enterprise tier）

- Helm Chart（K8s）
- 依赖：Postgres 16+ + S3 兼容 + Redis
- LLM 路由可全部走客户私有部署（Llama / Qwen 等）
- 客户提供 IdP（Okta / Azure AD / Google）

### 9.3 混合（Air-gapped）

- 完全离线场景（金融 / 政府）
- 本地 LLM + 本地 embedding
- 所有 SaaS 功能保留，只是无外网调用

---

## 十、12 月路线图（详细版）

详见策划案 §08。这里展开关键里程碑：

### Phase 1 — 多租户与权限（月 1-3）

**M1**：Org/Workspace/Team/User schema 落地，基础 CRUD
**M2**：SAML / OIDC SSO + SCIM provisioning
**M3**：权限引擎 + pgvector 过滤 + Helm Chart 自托管初版
**验收**：能跑通"新建 Org → SSO 登录 → 邀请成员 → 上传文件 → 按权限检索"全流程

### Phase 2 — 集成与协作（月 4-6）

**M4**：Slack 实时 ingestion（Bot + Events）
**M5**：Google Drive / Notion / Confluence 增量同步
**M6**：@提及 / 评论 / 协作式提议（多人投票）
**验收**：3 家 alpha 客户连接至少 2 个集成，团队提议形成共识工作流

### Phase 3 — 规模化与高级智能（月 7-9）

**M7**：性能优化（分片 / HNSW / Redis 缓存层）
**M8**：团队记忆问答（多文档 RAG + 引用追溯）
**M9**：跨团队主题涌现 + BYO LLM（Azure / 私有部署）
**验收**：10k 文件量级检索 < 1s，团队记忆问答引用准确率 > 85%

### Phase 4 — 合规与商业化（月 10-12）

**M10**：SOC 2 Type I 完成，Type II 启动
**M11**：GDPR DPA / EU 数据驻留 / 字段级加密 / WORM 审计
**M12**：计费系统 / 客户成功流程 / 落地实施 SOP
**验收**：3 家 logo 客户付费上线，第一份续约

---

## 十一、关键决策点（待定）

1. **价格策略**：是否按"知识资产价值"而非"席位"定价？传统席位定价对 Omni 这种"被动用户"场景不友好。
2. **开源策略**：是否 source-available（看得到代码不能商业用）？平衡企业信任与商业保护。
3. **合作伙伴**：是否做 Slack / Notion 应用商店上架？流量大但抽成高。
4. **AI 模型默认值**：Claude vs OpenAI 默认哪个？影响成本曲线和企业接受度。
5. **多语言**：默认中英双语 vs 优先英语市场？影响产品定位。

这五条建议在 Phase 1 末尾（M3）做出明确决策。

---

## 十二、风险

| 风险 | 概率 | 影响 | 缓解 |
|---|---|---|---|
| Atlas 个人版没出 PMF 就投入 Omni | 中 | 高 | 至少 1000 个 Atlas 周活才启动 Omni Phase 1 |
| 多租户隔离漏洞 | 低 | 严重 | 自动化租户隔离测试套件 + 第三方 pen-test |
| 集成权限传播 bug 导致越权 | 中 | 严重 | "永远收紧"原则 + 红队测试 |
| LLM 成本失控（被某客户刷爆） | 中 | 中 | per-org 月度上限 + 异常告警 |
| SOC 2 审计延期 | 中 | 中 | M9 启动 Type I, M11 启动 Type II, 给 6 个月缓冲 |
| 大厂跟进相同功能 | 高 | 中 | 速度优先 + 决策可解释护城河（很难被复制） |

---

## 十三、附录

### A 项目结构（Phase 1 末）

```
omni/
├── backend/
│   ├── omni/
│   │   ├── tenancy/          Org/Workspace/Team 模型 + 中间件
│   │   ├── auth/             SAML/OIDC/SCIM
│   │   ├── permissions/      RBAC/ACL 引擎
│   │   ├── ingest/           继承 Atlas + 权限传播
│   │   ├── retrieve/         pgvector + 权限过滤
│   │   ├── proposals/        协作式提议
│   │   ├── integrations/     Slack/GDrive/Notion 等
│   │   ├── governance/       audit / billing / data export
│   │   └── api/              FastAPI 路由
│   ├── alembic/              DB migration
│   └── tests/
├── frontend/                 Next.js 14 + 多租户路由
├── helm/                     K8s 部署
└── docs/                     用户文档 / API 文档
```

### B 与 Atlas 代码复用

约 60-70% 的 Atlas 后端代码可直接复用，主要是：
- `ingest/extract.py`（18 种格式解析逻辑，几乎不变）
- `ingest/understand.py`（LLM 理解 system prompt，仅小调）
- `ingest/embed.py`（embedding 模型层，不变）
- `restructure.py` + `smart_proposals.py`（自重构核心）
- `llm.py`（LLM 调用 + 计费）

需要重写的是：
- `db.py`（Postgres 替代 SQLite + tenancy 字段）
- `store/vectors.py`（pgvector 替代 Chroma）
- 所有 API 加 tenant context middleware
- 检索查询加 visibility 过滤

---

*文档结束 — Omni v1.0 PRD 立项规划版本*
