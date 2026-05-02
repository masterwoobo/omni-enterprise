# Omni 威胁模型 v1.0 — STRIDE Analysis

> 与 Trust Center 上的 5 条承诺一一对应。每个威胁列出：是什么、攻击路径、当前对抗、残余风险、负责对抗的具体代码。
>
> Last reviewed: 2026-04-30
> Reviewer: Security Eng Lead
> Refresh cadence: 每季度 + 每次 Phase 边界

---

## 0. 资产 / 信任边界图

```
                            ┌────────────────────────┐
  Untrusted Internet  ──→   │  Edge / WAF / TLS 1.3  │  ← TRUST BOUNDARY 1
                            └────────────┬───────────┘
                                         ↓
                            ┌────────────────────────┐
                            │  API Gateway           │  ← rate limit, auth
                            └────────────┬───────────┘
                                         ↓
                            ┌────────────────────────┐
                            │  Tenant Context Mw     │  ← TRUST BOUNDARY 2
                            │  (resolves Org/WS)     │     auth boundary
                            └────────────┬───────────┘
                                         ↓
                            ┌────────────────────────┐
                            │  Permission Engine     │  ← TRUST BOUNDARY 3
                            │  visible_files_filter  │     authz boundary
                            └────────────┬───────────┘
                                         ↓
            ┌────────────────────────────┼────────────────────────────┐
            ↓                            ↓                            ↓
    ┌──────────────┐            ┌──────────────┐            ┌──────────────┐
    │  Postgres    │            │  S3+KMS      │            │  LLM Provider│
    │  (multi-org) │            │  (per-org    │            │  (3rd party) │
    │              │            │   DEK)       │            │              │
    └──────────────┘            └──────────────┘            └──────────────┘
                                                            ← TRUST BOUNDARY 4
```

**关键资产（按敏感度递降）：**
1. 客户原始文件内容（最敏感）
2. 客户元数据（标签、摘要、实体）
3. 审计日志（合规关键）
4. 用户身份与权限信息
5. 系统配置 / 客户秘密（API keys、KMS ARN）

---

## 1. SPOOFING — 身份伪造

### S-1 · 伪造 JWT 假冒已认证用户
| 字段 | 值 |
|---|---|
| 攻击路径 | 攻击者构造一个声明 `sub` 为合法 user_id 的 JWT，绕过登录 |
| 当前对抗 | (a) `jose.jwt.decode` 用 HS256 + `JWT_SECRET` 校验签名；(b) `JWT_SECRET` ≥ 32 chars 强制；(c) `iat`/`exp` 过期校验；(d) Phase 2 SSO 后切到 IdP-issued tokens（无本地签名密钥） |
| 代码位置 | `omni/tenancy/middleware.py:_decode_token` |
| 残余风险 | `JWT_SECRET` 泄漏 = 全员伪造。**部署须从 Vault/KMS 取，绝不入仓** |
| 检测 | 成功登录后审计 IP 跨地理区域突变 → 告警 |

### S-2 · SSO 断言伪造（SAML 重放、OIDC 替换）
| 字段 | 值 |
|---|---|
| 攻击路径 | 偷一份合法的 SAML 断言，replay 给 ACS 端点 |
| 当前对抗 | Phase 2 实施时：(a) `InResponseTo` + `NotOnOrAfter` 校验；(b) `Audience` 必匹配 SP entityID；(c) 断言 ID 一次性使用（已用列表 24h TTL） |
| 残余风险 | IdP 私钥泄漏 → 客户责任 |
| 测试 | M5 单元测试覆盖 5 类 SAML/OIDC 攻击向量 |

### S-3 · 服务账号 token 泄漏被盗用
| 字段 | 值 |
|---|---|
| 攻击路径 | API service account token 泄到 GitHub / 日志 |
| 当前对抗 | (a) Service token 长度 ≥ 64 chars；(b) IP 白名单可选；(c) 调用入审计；(d) Org Admin 一键 revoke |
| 残余风险 | 客户员工泄漏自家 token，我们无能为力 |
| 缓解 | 文档明示"service token 视同生产凭证"，定期 rotate |

---

## 2. TAMPERING — 数据篡改

### T-1 · 篡改另一 Org 的文件元数据
| 字段 | 值 |
|---|---|
| 攻击路径 | 用 Org A 的 token 调 PATCH `/files/{id}` 改 Org B 的文件 |
| 当前对抗 | `get_file_or_404` 通过 `visible_files_filter()` 校验 → 返回 404 不暴露存在性 |
| 代码位置 | `omni/api/deps.py:get_file_or_404` + `omni/permissions/engine.py:visible_files_filter` |
| 测试 | `cross_tenant_fuzz.py` 中 100+ 用例 |
| 残余风险 | 新增 file 写入路径未走 deps → CI guardrail grep 拦截 |

### T-2 · 通过未约束的 JSON 字段植入危险内容（XSS/SSRF）
| 字段 | 值 |
|---|---|
| 攻击路径 | 在 `tags` / `entities` JSONB 字段塞入 `<script>` 或 `file://` URL，前端渲染时执行 |
| 当前对抗 | (a) 前端用 React 默认转义，不允许 `dangerouslySetInnerHTML`；(b) 后端摄入 LLM-rerank 时显式 sanitize；(c) tags 限制为字符串数组 + 长度上限 |
| 代码位置 | `frontend/app/files/page.tsx`（React escape）；`omni/api/files_router.py`（schema 验证） |
| 残余风险 | 未来加入富文本编辑器需重审 |

### T-3 · 篡改审计日志
| 字段 | 值 |
|---|---|
| 攻击路径 | DBA 或入侵者直接 UPDATE 审计表掩盖痕迹 |
| 当前对抗 | (a) 应用层从不发 UPDATE/DELETE 到 audit_log；(b) Postgres 角色 `omni_app` 只授 INSERT/SELECT 权限给 audit_log；(c) WAL 异地复制 + 月度只读分区 + WORM S3 备份 |
| 代码位置 | `omni/audit/logger.py`（仅 INSERT）；migration 中 GRANT 配置 |
| 残余风险 | DBA 或基础设施管理员仍有理论能力。**关键缓解：双人审批所有数据库直接操作 + 操作录屏** |
| 检测 | 备份 hash 与实时表 hash 周对账 |

---

## 3. REPUDIATION — 抵赖

### R-1 · 用户否认操作（"不是我做的"）
| 字段 | 值 |
|---|---|
| 攻击路径 | 用户做了删除/分享后，事后否认 |
| 当前对抗 | 每次写操作 + 敏感读（导出/下载）入 audit_log，含：actor_id, actor_email, actor_ip, actor_user_agent, action, resource_id, result, timestamp |
| 代码位置 | `omni/audit/logger.py` |
| 残余风险 | Insider 在认证后操作仍计入其账号；MFA + token 短 TTL 缓解 |

### R-2 · 我方工程师否认紧急访问
| 字段 | 值 |
|---|---|
| 攻击路径 | 内部工程师走紧急访问通道操作客户数据后否认 |
| 当前对抗 | (a) 客户工单批准；(b) 双人签字；(c) 全程录屏；(d) 录屏归客户审阅 |
| 残余风险 | 录屏存储被篡改 → WORM 存储，访问需打破玻璃 |

---

## 4. INFORMATION DISCLOSURE — 信息泄露 ⭐ MOST CRITICAL

### I-1 · 跨租户文件可见 ⭐⭐⭐
| 字段 | 值 |
|---|---|
| 攻击路径 | Org A 用户读到 Org B 的文件内容 |
| 当前对抗 | **核心不变量**：每条 SELECT files 必经 `visible_files_filter()`，固定 `File.org_id == ctx.org_id`。Org admin 也不例外。 |
| 代码位置 | `omni/permissions/engine.py:visible_files_filter` |
| 测试 | `cross_tenant_fuzz.py` 500 次随机攻击 + `test_tenant_isolation.py` 真 Postgres 测试 |
| CI 守门 | `guardrails` job grep 检查任何 `query(File)` / `select(File)` 必出现在权限层文件中 |
| 残余风险 | (a) Phase 2 加 vector search 必须在 SQL WHERE 注入同一 filter；(b) 缓存层（Redis）需 keyed by `org_id`；(c) LLM context 必经 redaction |
| 检测 | 周/月跑 fuzz 套件，结果纳入 SOC2 证据 |

### I-2 · 通过 visibility 提权读到团队/工作区敏感文件
| 字段 | 值 |
|---|---|
| 攻击路径 | 普通成员把自己文件改 `visibility=ws` 让全 Workspace 能看 → 反向：恶意 owner 把别人的私密信息塞自己文件再改 ws |
| 当前对抗 | (a) `visibility=ws` 仅 WS Admin / Org Admin 可设；(b) `permissions.check(FILE_SET_VISIBILITY_WS)` 强制 |
| 代码位置 | `omni/permissions/engine.py:can_set_visibility` |
| 残余风险 | 用户主动外泄无能为力 — 由 DLP（Phase 3+）补 |

### I-3 · 通过 LLM 上下文泄漏到第三方
| 字段 | 值 |
|---|---|
| 攻击路径 | 摄入 prompt 包含敏感片段，发到 Anthropic/OpenAI 时被对方训练用 |
| 当前对抗 | (a) Provider opt-out 强制启用；(b) DPA 明确禁止训练；(c) 客户可切到 Bedrock/Azure 私部 |
| 代码位置 | `omni/llm/anthropic.py`（Phase 2 实现） — 必须 `extra_body={"metadata":{"opt_out_training":True}}` |
| 残余风险 | Provider 漏洞或合同违反 → 监控 + 法律追溯 |
| 检测 | 每月对账 Provider 端日志（若可获取） |

### I-4 · S3 bucket 被错误公开
| 字段 | 值 |
|---|---|
| 攻击路径 | 部署时 bucket policy 配错允许匿名 GET |
| 当前对抗 | (a) Terraform 模块默认 block_public_access=true；(b) 启动时 sanity check 拒绝公开 bucket；(c) S3 Object Lock + 版本控制 |
| 代码位置 | `omni/storage/s3.py:_assert_bucket_private`（Phase 2） |
| 残余风险 | 客户 BYOK 自管 bucket 错配 → 客户责任，但我们文档警示 |

### I-5 · 错误信息泄漏后端结构
| 字段 | 值 |
|---|---|
| 攻击路径 | 异常堆栈到客户端暴露表名/列名 |
| 当前对抗 | (a) FastAPI 全局 exception handler 在 prod 仅返回类别 + correlation_id；(b) 详细信息只入 server log；(c) 404 vs 403 统一 404 不暴露存在性 |
| 代码位置 | `omni/api/deps.py:get_file_or_404`（404 不 403） |

### I-6 · 通过推理时序差异侧信道
| 字段 | 值 |
|---|---|
| 攻击路径 | 调用对存在 vs 不存在文件的延迟差，反向探测 |
| 当前对抗 | (a) 404 路径与 403 路径走相同分支；(b) 真实查询走索引（O(1) 差异 < 10ms） |
| 残余风险 | 高级攻击者仍可统计推断；可考虑加 jitter |

---

## 5. DENIAL OF SERVICE — 拒绝服务

### D-1 · 大文件耗尽存储/带宽
| 字段 | 值 |
|---|---|
| 攻击路径 | 反复上传 1GB 文件耗尽 quota |
| 当前对抗 | (a) `org.upload_quota_bytes_per_month` 阈值；(b) 单文件 size limit 1GB；(c) Cloudflare 边缘速率限制 |
| 代码位置 | `omni/storage/quota.py`（Phase 2 OMNI-008） |

### D-2 · 高并发 LLM 调用耗尽预算
| 字段 | 值 |
|---|---|
| 攻击路径 | 自动化触发大量重 ingest 把月度 LLM 预算花光 |
| 当前对抗 | (a) `org.monthly_llm_budget_usd` 强制；(b) `BudgetExceeded` 异常停止后续请求；(c) 每用户 rate limit |
| 代码位置 | `omni/llm/__init__.py:call_with_logging`（继承自 Atlas） |

### D-3 · 慢查询耗尽 DB 连接
| 字段 | 值 |
|---|---|
| 攻击路径 | 复杂搜索 query 触发全表扫 |
| 当前对抗 | (a) 所有查询有索引；(b) PG `statement_timeout = 5s`；(c) PgBouncer 限连接数；(d) Vector 查询限制 top_k ≤ 100 |

---

## 6. ELEVATION OF PRIVILEGE — 提权

### E-1 · 普通成员提权为 Org Admin
| 字段 | 值 |
|---|---|
| 攻击路径 | 直接 PATCH `/api/tenancy/memberships/{id}` 改自己 role |
| 当前对抗 | (a) 该端点不存在（Phase 1 设计就没有自助升权 API）；(b) Phase 2 通过 SCIM 单向同步，应用层不可直接改 role；(c) 任何 role 变更走双签 + audit |
| 代码位置 | 显式不在 API surface 中 |

### E-2 · 通过 SQL 注入获得任意权限
| 字段 | 值 |
|---|---|
| 攻击路径 | 在 query 参数注入 SQL |
| 当前对抗 | SQLAlchemy ORM 全部 parameterized；不存在 raw string concatenation |
| 代码位置 | grep 检查：`omni/` 下无 `text("…" + …)` |

### E-3 · WS Admin 跨工作区操作
| 字段 | 值 |
|---|---|
| 攻击路径 | Eng WS Admin 通过 API 操作 HR 工作区 |
| 当前对抗 | `permissions.check` 中所有 WS_* 动作都把 resource 解析为 ws_id 并校验 `ctx.is_ws_admin(ws_id)` |
| 代码位置 | `omni/permissions/engine.py:_coerce_ws_id` |
| 测试 | `[WS-ADMIN] ws-admin CANNOT cross to another ws` |

---

## 7. 残余风险登记

| ID | 描述 | 概率 | 影响 | 缓解 | Owner |
|---|---|---|---|---|---|
| R-1 | JWT_SECRET 泄漏 | L | 极高 | Vault + 30 天轮换 | SRE |
| R-2 | DBA 直接改 audit_log | VL | 高 | 双签 + 录屏 + WORM 备份 | Sec + SRE |
| R-3 | LLM Provider 违反 DPA | L | 高 | 合同 + 月度对账 + 客户私部选项 | Legal + Eng |
| R-4 | 客户员工外泄文件 | M | 中 | DLP（Phase 3）+ 审计 | 客户 |
| R-5 | 业务逻辑错误引入新漏洞 | M | 高 | CI guardrails + 双 review + fuzz | Eng |

---

## 8. 持续验证

```
每次 PR        ├─ CI guardrails grep 检查 visible_files_filter() 调用
每周           ├─ cross_tenant_fuzz.py 500 用例
每月           ├─ 完整 STRIDE walk-through review
每季度         ├─ 外部安全顾问 review + 内部 red team
每年 2 次      └─ 第三方渗透测试
```

---

## 9. 报告漏洞

发现潜在威胁请发 [security@omni.example](mailto:security@omni.example)，PGP key 见 Trust Center。

72 小时内首次回复。高危 7 天内修复。$200~$20,000 赏金，按 CVSS 评级。
