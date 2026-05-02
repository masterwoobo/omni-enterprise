# Omni Phase 2 工程拆解 v1.0

> 从 Phase 1 骨架 → 第一个能给 PoC 客户用的版本。
> 周期估计 12 周，需要 2 后端 + 0.5 前端 + 0.3 SRE + 0.2 PM。

---

## 0. 前置盘点

**Phase 1 已交付（已完成）：**

- 多租户数据模型（Org/Workspace/Team/User/Memberships）
- File 模型 + Visibility 三态 + ACL
- Permission Engine（可见性 SQL 过滤器 + 行级 check）
- Tenant Context 中间件（JWT → 解析 + 装载 ws/team scope）
- Audit Log（append-only + 自动脱敏）
- 三个核心 Router（tenancy / files / audit）
- Alembic 初始迁移
- 单元测试（14 个权限场景，14/14 通过）

**Phase 1 没做的（Phase 2 内补齐）：**

- 文件实际上传 / 下载（只有 metadata register 端点）
- 摄入管道（解析、抽取、embed）
- 向量搜索（pgvector 接入）
- LLM Provider 抽象层
- SSO（SAML/OIDC）+ SCIM 自动 provisioning
- 前端
- 后台任务系统（Celery / RQ）

---

## 1. Phase 2 目标

**完成定义（Definition of Done）：**

PoC 客户能够：
1. 通过 SSO 登录
2. 上传任意支持格式的文件
3. 系统自动抽取、embed、入索
4. 在搜索框输入自然语言问题，得到带权限过滤的答案
5. 看到自己范围内的审计记录
6. 通过 SCIM 自动创建/停用账号

**非目标（留 Phase 3+）：**

- 自重构提议系统（Atlas 已有但 Omni 暂不做）
- 浏览器扩展
- 多 LLM Provider 对比 / 自动路由
- 实时协作编辑
- 移动端

---

## 2. 工作流模块拆解

### M1 · 文件存储与上传（Week 1-2）

**目标：** 真正能上传/下载文件，对象存储抽象支持本地 + S3。

| 任务 | 工时 | 验收 |
|---|---|---|
| `omni/storage/base.py` 抽象接口 | 0.5d | put/get/delete/presigned_url 四个方法 |
| 本地实现（dev） | 0.5d | 写到 `./var/storage/<sha256>` |
| S3 实现（prod） | 1d | boto3 + KMS 加密 + presigned URL 7d 过期 |
| `POST /files/upload` 端点 | 1d | multipart, 计算 sha256, 写存储, 写 DB |
| `GET /files/{id}/download` 端点 | 0.5d | 通过 presigned URL 重定向, 入审计 |
| 上传去重（sha256 命中已有文件） | 0.5d | 不重复占用空间但创建独立 file 记录 |
| 单元测试 | 1d | 覆盖：上传、下载、跨租户拒绝、deleted_at 拦截 |
| **Total** | **5d** | |

**风险：** S3 region 与客户 region 配置一致性 —— 必须通过 region_locked_at 卡死。

---

### M2 · 摄入管道（Week 2-4）

**目标：** 文件落库后，触发后台任务抽取/embed/索引。代码 70% 从 Atlas 端口过来。

| 任务 | 工时 | 验收 |
|---|---|---|
| 后台任务系统选型与搭建（Celery + Redis） | 1d | enqueue, retry, DLQ, monitoring |
| `omni/ingest/extract.py` 端口 Atlas 提取器 | 2d | 18+ 格式（PDF/DOCX/PPTX/XLSX/EPUB/iWork/audio/video/email/calendar/Jupyter/JSON/HEIC/bookmark/Notion） |
| `omni/ingest/transcribe.py` 端口 Atlas faster-whisper 包装 | 0.5d | 时间戳保留 |
| `omni/ingest/keyframes.py` 端口 ffmpeg + LLM vision | 1d | 视频关键帧理解 |
| `omni/ingest/pptx_render.py` 端口 LibreOffice + vision | 1d | PPT 幻灯片图像理解 |
| Job 表 + status 跟踪 | 1d | pending/running/done/failed + retry_count |
| `POST /ingest/file/{id}` 触发摄入 | 0.5d | 入队，立即返回 job_id |
| `GET /jobs/{id}` 查进度 | 0.5d | 进度 % + 当前阶段 |
| 统一错误处理 + 部分成功 | 1d | 抽取失败但元数据保留 |
| 单元测试 + 集成测试 | 2d | 4 类格式 happy path + 错误恢复 |
| **Total** | **10.5d** | |

**风险：**
- Celery + Redis 引入运维复杂度 → 可考虑直接用 PostgreSQL LISTEN/NOTIFY + 后台 worker（Atlas 用的方案）
- LibreOffice headless 的容器化（Docker layer 大）→ 接受 ~2GB 镜像或拆 worker

---

### M3 · 向量搜索（Week 4-6）

**目标：** pgvector 入索，权限过滤注入到向量查询。

| 任务 | 工时 | 验收 |
|---|---|---|
| 添加 file_chunks 表（带 embedding 列） | 0.5d | text, vector(1024), file_id, position, sha256 |
| Alembic 迁移 + pgvector ivfflat 索引 | 0.5d | 1M 行检索 < 500ms |
| `omni/embed/local.py` sentence-transformers 包装 | 0.5d | multilingual MiniLM-L12-v2 |
| `omni/embed/remote.py` 可选 Cohere/Voyage | 0.5d | 通过抽象层切换 |
| 摄入管道接 chunking + embedding | 1d | 512-token chunk + 64-token overlap |
| `omni/search/query.py` 向量查询 + 权限过滤 | 2d | **核心：visible_files_filter() 注入到 vector query 的 WHERE 子句** |
| `omni/search/rerank.py` LLM rerank（端口 Atlas） | 1d | top-50 → top-10，Haiku |
| `POST /search` 端点 | 1d | query 参数 + ws_id + filter 参数 |
| `POST /qa` 端点（基于检索的问答） | 2d | 检索 + Sonnet 答案合成 + 引用 |
| 性能测试 1k / 10k / 100k chunks | 1d | p95 latency 达标 |
| 单元测试 + 跨租户测试 | 2d | **必跑：A 用户搜不到 B 的私有内容** |
| **Total** | **12d** | |

**关键不变量：** 向量查询必须通过同一个 `visible_files_filter()`。**任何走捷径直接查 chunks 表的代码都不能合并 PR**。

**风险：**
- pgvector 性能在 1M 行 + 高维向量时退化 → 提前压测，必要时上 IVFFlat / HNSW
- 多租户 + ANN 索引共享：考虑按 org_id partition 表

---

### M4 · LLM Provider 抽象（Week 6-7）

**目标：** Anthropic 默认，支持客户切换到 Azure OpenAI / Bedrock / 自部署 vLLM。

| 任务 | 工时 | 验收 |
|---|---|---|
| `omni/llm/base.py` Protocol 接口 | 0.5d | complete, embed, vision 三个方法 |
| Anthropic 实现（端口 Atlas） | 1d | claude-sonnet, haiku, 成本日志 |
| OpenAI 实现 | 1d | gpt-4o, gpt-4o-mini |
| Azure OpenAI 实现 | 0.5d | endpoint + deployment 名称配置 |
| Bedrock 实现 | 0.5d | claude on bedrock |
| 配置层：每个 Org 选 provider + model | 1d | 写 organizations 表的 llm_config JSONB |
| 成本日志（端口 Atlas） | 1d | llm_calls 表，按 org/ws/user 聚合 |
| 月度上限 + 拒绝逻辑（端口 Atlas） | 0.5d | BudgetExceeded 抛错 |
| 单元测试 + mock provider | 1d | 覆盖切换、失败回退 |
| **Total** | **7d** | |

**风险：** Vendor 训练 opt-out 在每个 provider 上的开关方式不同 —— 必须在文档里逐 provider 列清楚，并且代码上默认强制启用。

---

### M5 · SSO + SCIM（Week 7-9）

**目标：** Okta / Azure AD / Google 任一即可上线。

| 任务 | 工时 | 验收 |
|---|---|---|
| SAML 2.0 SP 实现（python3-saml） | 2d | metadata, ACS, SLO endpoint |
| OIDC 实现 | 1.5d | authorization code + PKCE |
| JIT 用户创建（首次 SSO 登录自动建账号） | 1d | 默认 role=Member, primary_org 从配置 |
| Org SSO 配置 UI（最小版） | 1d | metadata URL + IDP 证书上传 |
| SCIM 2.0 server 实现 | 3d | /Users + /Groups + 标准 schema |
| SCIM token 鉴权 + 速率限制 | 0.5d | per-org token, 100 req/min |
| 用户停用流程（SCIM DELETE） | 1d | is_active=false + 数据保留 + 文件归属转移 |
| 与 Okta / Azure AD / Google 真实联调 | 2d | 三家各跑一遍完整流程 |
| 文档：客户配置指南 | 1d | 每家 IDP 一份截图教程 |
| 测试 | 2d | 单元 + 端到端 |
| **Total** | **15d** | |

**风险：**
- python3-saml 依赖 xmlsec 系统库 → Docker 镜像注意
- 真实 IDP 联调通常踩坑（证书格式、claim 映射），预留 buffer

---

### M6 · 最小可用前端（Week 9-11）

**目标：** PoC 客户能用浏览器完整走通流程。

继承 Atlas 前端 70%，加多租户上下文。

| 任务 | 工时 | 验收 |
|---|---|---|
| Next.js 14 项目搭建 + 设计 token 沿用 Omni 风格 | 1d | 深 navy + 金 |
| Workspace 切换器（顶部下拉） | 1d | 切换写 X-Workspace-Id header |
| 登录页 / SSO 跳转 | 1d | auto-redirect 到 IDP |
| 资料库列表 + 上传 | 2d | 拖拽上传 + 进度 + 显示 visibility 选择器 |
| 文件详情页 + visibility 编辑 + ACL 管理 | 2d | 含权限不足时的 disable 状态 |
| 搜索页（带 ws/team filter） | 1.5d | 实时输入 + 高亮 |
| 问答页 | 1.5d | 流式输出 + 引用块 |
| 审计日志页（仅 admin 可见） | 1d | 时间筛选 + 操作类型筛选 |
| 设置页：SSO/SCIM 配置（admin） | 1.5d | 表单 + 测试连接按钮 |
| Empty states + 错误提示 | 1d | 0 数据时的引导 |
| 集成测试（Playwright） | 2d | 关键路径冒烟 |
| **Total** | **15.5d** | |

---

### M7 · 部署与运维（Week 10-12，并行）

| 任务 | 工时 | 验收 |
|---|---|---|
| Dockerfile + docker-compose（dev） | 1d | up 一条命令 |
| Helm chart for K8s | 2d | 三 deployment（api/worker/scheduler）+ HPA |
| Terraform 模块（AWS） | 2d | RDS pgvector / S3 / ElastiCache / ALB |
| CI/CD（GitHub Actions） | 1d | test → build → push → deploy staging |
| 可观测性：Prometheus + Grafana + Loki | 2d | API latency / Worker queue depth / LLM cost |
| 备份脚本 + RPO 验证 | 1d | RDS 自动 + S3 cross-region |
| 安全：Vault for secrets, OPA for ws-policy | 1.5d | 不存明文 |
| Runbook（10 个常见故障） | 1.5d | DB 主备切换 / Worker 卡死 / IDP 不可用 / etc |
| **Total** | **12d** | |

---

### M8 · 安全审查与文档（Week 11-12）

| 任务 | 工时 | 验收 |
|---|---|---|
| 内部 threat model review | 1d | STRIDE 表格 |
| 外部渗透测试触达 + 修复 | 3d | 高危 0 / 中危 ≤ 3 |
| API 文档（OpenAPI 自动生成 + 手写补充） | 2d | docs.omni.example/api |
| 客户配置文档（基于 M5 SSO 各 IDP） | 已含在 M5 | |
| 数据导入（从 Atlas） + 测试 | 1.5d | 1k 文件 import < 30 分钟 |
| 数据导出（rollback 路径）| 1d | Atlas v0.2 兼容包 |
| **Total** | **8.5d** | |

---

## 3. 总工时估算

| 模块 | 工时（人日） |
|---|---|
| M1 文件存储 | 5 |
| M2 摄入管道 | 10.5 |
| M3 向量搜索 | 12 |
| M4 LLM 抽象 | 7 |
| M5 SSO + SCIM | 15 |
| M6 前端 | 15.5 |
| M7 部署运维 | 12 |
| M8 安全/文档 | 8.5 |
| **合计** | **85.5 人日** |

按 2 个全职后端 + 0.5 前端 + 0.3 SRE 配置，约 **9-12 周**（含 buffer）。

---

## 4. 时间线（甘特视图）

```
W1 -- M1 文件存储 ━━━━
W2 -- M1 ━ M2 摄入管道 ━━━━━━━━━━
W3 ----- M2 ━━━━━━━━━━━━━━━━━━━━━
W4 ----- M2 ━ M3 向量搜索 ━━━━━━━━━━━━
W5 -------- M3 ━━━━━━━━━━━━━━━━━━━━━━
W6 -------- M3 ━ M4 LLM 抽象 ━━━━━━━
W7 ----------- M4 ━ M5 SSO+SCIM ━━━━━━━━━━━━━━━━━━━
W8 -------------- M5 ━━━━━━━━━━━━━━━━━━━━━━━━━━━━
W9 -------------- M5 ━ M6 前端 ━━━━━━━━━━━━━━━━━━━
W10 ----------------- M6 ━ M7 部署 ━━━━━━━━━━━━━━━
W11 ----------------- M6 ━ M7 ━ M8 安全 ━━━━━━━━━━
W12 ---------------------- M7 ━ M8 ━━━━━━━━━━━━━━━ → PoC ready
```

---

## 5. 关键依赖与里程碑

| 时点 | 里程碑 | 卡点 |
|---|---|---|
| W2 末 | 文件可上传 / 下载 | 对象存储选型敲定 |
| W4 末 | 文件可摄入并入向量库 | Celery vs LISTEN/NOTIFY 选定 |
| W6 末 | **核心 Demo 可用：上传 → 搜 → 问答** | pgvector 性能达标 |
| W7 末 | LLM Provider 切换可演示 | Anthropic + 一家其他 provider 至少两家 |
| W9 末 | SSO + SCIM 端到端通 | 一家 IDP 真实联调通过 |
| W11 末 | 前端 + 部署完整闭环 | 内部 dogfood 一周 |
| W12 末 | **PoC ready** | 渗透测试中危 ≤ 3 |

---

## 6. 团队配置建议

| 角色 | 全职/兼职 | 专注模块 |
|---|---|---|
| Backend Lead | 1.0 FTE | M2 摄入 + M3 搜索 + 架构守护 |
| Backend SWE | 1.0 FTE | M1 存储 + M4 LLM + M5 SCIM |
| Frontend SWE | 0.5 FTE | M6 前端（兼职可与现 Atlas 前端复用） |
| SRE | 0.3 FTE | M7 部署 + 监控 + Runbook |
| Security Eng | 0.2 FTE | M8 渗透 + threat model |
| Product Manager | 0.2 FTE | PoC 客户对齐 + 需求分流 |
| **总投入** | **3.2 FTE** × **12 周** | ≈ **38.4 人周** |

预算估算（含 LLM/云资源）：**$150k–$220k**

---

## 7. 风险登记

| 风险 | 概率 | 影响 | 缓解 |
|---|---|---|---|
| pgvector 1M 行性能不达标 | 中 | 高 | 提前 Week 3 压测；备选 Qdrant / Weaviate |
| SSO 真实 IDP 联调踩坑超期 | 高 | 中 | M5 单独留 1 周 buffer |
| LibreOffice 容器化巨大 | 中 | 低 | 拆 worker 镜像；可选关闭 PPT 视觉理解 |
| 第一家 PoC 客户拖延 | 中 | 中 | 同步招募 2-3 家备份客户 |
| 团队招聘不到位 | 中 | 高 | 关键人月内到岗，否则推迟启动 |
| 跨租户漏洞 | 低 | **极高** | 每周一次跨租户 fuzz 测；外部渗透专项 |

---

## 8. 验收标准（PoC ready 检查表）

- [ ] 5 个种子用户能完成：登录 → 上传 → 搜索 → 问答 → 看审计 全流程
- [ ] 一家真实 IDP（Okta 或 AzureAD）SCIM 联通
- [ ] 至少 2 家 LLM Provider 可切换
- [ ] 跨租户测试 0 失败
- [ ] 1M 模拟 chunks 搜索 p95 < 2s
- [ ] 渗透测试高危 = 0
- [ ] 数据导入工具能吃下 Atlas 导出包
- [ ] 部署文档 IT 团队可独立执行
- [ ] Trust Center 上的所有承诺均可在系统中验证
- [ ] 备份恢复演练通过

---

## 9. Phase 3 预告（不在本计划内）

完成 Phase 2 后下一步路线（仅供参考）：

- 自重构提议（端口 Atlas 的智能提议系统）
- 浏览器扩展（端口 Atlas）
- 集成商城：Slack / Notion / GDrive / Confluence / Salesforce 同步源
- 团队协作：评论 / 标注 / @mention
- LLM 路由器（按任务自动选 provider/model）
- 多语言界面（中/英/日/德优先）
- HIPAA / FedRAMP 认证
- 移动端

---

> **Phase 1 是脊椎，Phase 2 是肌肉。
> 12 周后，Omni 第一次能独立站立。**
