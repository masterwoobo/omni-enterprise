# Omni 攻击树 v1.0

> 从攻击者最有价值的目标反向推导。每个叶节点（实际可执行的攻击步骤）必须有对抗。
>
> 用法：每次 Phase 边界审视一遍；新功能上线前看本树是否有新增叶节点未对抗。

---

## 顶级目标 G0：读到不属于我的客户文件

```
G0  攻击者读到不应该看到的客户文件
│
├── G1  通过应用层 API 拿到
│   ├── A1  伪造 token 假冒别人
│   ├── A2  在自己合法会话里绕过权限检查
│   ├── A3  通过侧信道推断
│   └── A4  社会工程获得他人 token
│
├── G2  绕过应用层直接拿数据
│   ├── B1  直接攻击数据库
│   ├── B2  直接读对象存储
│   └── B3  截获网络流量
│
├── G3  通过第三方拿到
│   ├── C1  攻击 LLM Provider 的日志
│   ├── C2  攻击我们的子处理者
│   └── C3  攻击客户 IdP
│
└── G4  通过我们内部拿到
    ├── D1  攻击我们工程师的工作站
    ├── D2  收买/胁迫我们员工
    └── D3  供应链攻击（我们的依赖）
```

---

## 路径 A：应用层

### A1 · 伪造 token 假冒别人

```
A1.1  暴力破解 JWT_SECRET                            ❌ 32+ chars HS256，10^60 keyspace
A1.2  从仓库 / 日志 / 备份 leak JWT_SECRET             🛑 KMS 托管 + 30d 轮换 + 仓库 secret scanning
A1.3  伪造 SAML 断言（Phase 2）                       🛑 Audience + InResponseTo + 一次性 ID
A1.4  替换 OIDC ID token（Phase 2）                  🛑 nonce + iss + aud + exp 校验
A1.5  从客户员工浏览器 XSS 偷 localStorage           🛑 React 默认转义 + CSP + httpOnly cookie 选项
A1.6  从客户机器内存读 token                         ⚠️ 客户责任，文档建议短 TTL
```

### A2 · 在合法会话内绕过权限

**这是产品代码必须挡住的核心面**。

```
A2.1  调用未挂权限检查的端点
    A2.1.1 找到 forgot-to-check 的端点              🛑 全 API 经 get_tenant_context dep；CI guardrail
    A2.1.2 利用 OPTIONS / HEAD 偏移                 🛑 OPTIONS 被 CORS handler 早期返回；HEAD 走相同 path
    A2.1.3 利用未公开的 admin 端点                  🛑 /api/admin/* 启动时不挂载，需打标签

A2.2  绕过 visible_files_filter
    A2.2.1 通过参数构造让 filter 返回 always-true   🛑 filter 参数无用户输入，仅 ctx 衍生
    A2.2.2 通过 SQL 注入跳过 WHERE 子句              🛑 ORM parameterized；grep 无 text(... + ...)
    A2.2.3 通过 JSONB 路径表达式越界                 🛑 JSONB 字段不参与权限判断
    A2.2.4 通过未命中索引的 race condition          🛑 PG transaction isolation REPEATABLE READ + retry

A2.3  通过 file_id 枚举
    A2.3.1 顺序枚举                                 🛑 UUIDv4 不可预测；端点返回 404 不区分 不存在 vs 无权限
    A2.3.2 时序差攻击                               ⚠️ 残余；考虑加 jitter

A2.4  Phase 2 加搜索后绕过
    A2.4.1 vector search 跳过 WHERE                 🛑 必须用同一 visible_files_filter；CI guardrail 强制
    A2.4.2 LLM rerank 把跨租户结果混入              🛑 rerank 输入已先 filter；rerank 内部不再访问 DB

A2.5  通过提议系统跨域操作
    A2.5.1 投票通过一个跨 ws 提议                   🛑 PROPOSAL_VOTE 检查 ctx.can_see_workspace(ws_id)
    A2.5.2 创建影响其他 ws 的提议                   🛑 proposal.workspace_id 必须在 ctx 内

A2.6  通过审计日志读出文件内容
    A2.6.1 details JSONB 字段含原文                 🛑 audit logger 已 _redact PII；不写文件 body
    A2.6.2 错误信息含文件片段                       🛑 异常 handler 仅返回类别 + correlation_id
```

### A3 · 侧信道

```
A3.1  时序差异 — exists vs not exists                ⚠️ 索引 O(1) 差异 < 10ms；高级攻击可统计
A3.2  错误码差异 — 403 vs 404                       🛑 统一返回 404
A3.3  rate limit 反应差异                           🛑 全租户共享 limit pool 部分；存在性不影响 limit
A3.4  缓存命中差异                                   🛑 cache key 含 (org_id, user_id, ...)，跨租户不共享
A3.5  日志行长度差异（攻击审计 LSM 树侧信道）        ⚠️ 难以完全消除；属可接受残余
```

### A4 · 社工获取 token

```
A4.1  钓鱼让客户员工把 JWT 粘到假表单                ⚠️ 客户教育 + 短 TTL + IP 异地告警
A4.2  胁迫客户员工                                   ⚠️ 物理胁迫范畴；不在威胁模型内
```

---

## 路径 B：绕过应用层

### B1 · 直接攻击数据库

```
B1.1  通过暴露的 PG 端口连接                         🛑 RDS 仅在私有 subnet；安全组只允许 API/Worker
B1.2  通过 SQL injection 获得 DB shell               🛑 ORM 全 parameterized；勿信"信任输入"
B1.3  通过 PG 扩展提权（pg_read_server_files）       🛑 应用 role 不授 SUPERUSER；扩展白名单
B1.4  从备份恢复获得历史快照                         🛑 备份加密 SSE-KMS；KMS 权限隔离
B1.5  从 read replica 拿数据                         🛑 replica 同样 KMS 加密；连接需同样 IAM 角色
```

### B2 · 直接读对象存储

```
B2.1  S3 bucket 公开                                🛑 Terraform 默认 block_public_access；启动时 sanity
B2.2  S3 ACL 错配 cross-account                     🛑 bucket policy 拒绝 cross-account；CloudTrail 监控
B2.3  presigned URL 泄漏到日志                      🛑 URL 5min TTL；不入审计 details；不入应用日志
B2.4  KMS 密钥跨租户                                🛑 每 Org 独立 DEK（alias omni/<org_id>）；权限互斥
B2.5  S3 Object Lock 被 root 操作                  ⚠️ 需 root 操作 + 双签策略；操作录屏
```

### B3 · 截获网络流量

```
B3.1  攻击 TLS                                      🛑 TLS 1.3 强制；HSTS preload；证书 pinning（mobile）
B3.2  内部服务间未加密                              🛑 Service mesh mTLS（Phase 2 Linkerd/Istio）
B3.3  日志服务未加密传输                            🛑 Datadog API 走 TLS；VPC peering for prod
```

---

## 路径 C：第三方

```
C1  LLM Provider 日志泄漏
    C1.1 Provider 端日志被入侵                      ⚠️ 合同要求 + DPA；客户可改用私部 LLM
    C1.2 Provider 训练数据混入客户内容              🛑 opt-out 强制启用；月度对账

C2  子处理者
    C2.1 AWS / Cloudflare 故障导致数据泄漏          ⚠️ 合同要求；事件通知 24h
    C2.2 Datadog SIEM 含敏感片段                    🛑 redaction at source；filenames 选择性脱敏

C3  客户 IdP
    C3.1 客户 Okta 配置错误把外人加进来              ⚠️ 客户责任；SCIM webhook 监控异常变化
    C3.2 客户 IdP 私钥泄漏                          ⚠️ 客户责任
```

---

## 路径 D：内部威胁

```
D1  攻击工程师工作站
    D1.1 钓鱼安装恶意软件偷生产凭证                  🛑 工程师无生产直接凭证；走临时 SSO + 跳板
    D1.2 通过 IDE 插件供应链                         🛑 仅白名单插件；CI 不在工作站
    D1.3 SSH key 被偷                                🛑 SSH 通过堡垒机 + 短 TTL OIDC token；MFA

D2  内鬼
    D2.1 工程师走紧急访问拿数据                      🛑 客户批准 + 双签 + 录屏归客户
    D2.2 工程师改代码植后门                          🛑 代码强制 review + CI guardrails；commit signing
    D2.3 工程师泄漏到第三方                          ⚠️ NDA + 监控异常导出；属保险范畴
    D2.4 财务/客户成功拿元数据                        🛑 分级访问；CSM 仅看用量元数据，看不到内容

D3  供应链
    D3.1 npm/pip 包植入恶意代码                      🛑 SBOM + dependabot + 锁版本 + 编译签名
    D3.2 base 镜像被入侵                             🛑 distroless / Chainguard images；签名验证
    D3.3 CI/CD 凭证泄漏                              🛑 OIDC federation；不存长期凭证；密钥轮换
```

---

## 应对优先级

```
🛑  已对抗，CI 守门 + 测试覆盖
⚠️  残余风险，文档化 + 监控
❌  攻击路径不成立或代价不可行
```

---

## 测试映射

| 攻击树叶节点 | 自动化测试 | 频率 |
|---|---|---|
| A2.1.* (端点漏挂权限) | CI guardrails grep | 每次 PR |
| A2.2.* (filter 绕过) | cross_tenant_fuzz.py | 每周 |
| A2.3.* (枚举/时序) | timing_consistency_test.py（待写） | 每月 |
| A2.4.* (Phase 2 搜索) | M3 提议 sprint 内补 | 每次 PR |
| A2.5.* (提议跨域) | test_proposal_isolation.py（待写） | 每次 PR |
| B1-B2 (基础设施) | InfraSec audit | 每季度 |
| B3 (网络) | TLS 配置自动扫描 | 每日 |
| C-D (人/供应链) | SOC 2 流程 | 持续 |

---

## 复审历史

| 日期 | 审视者 | 变更 |
|---|---|---|
| 2026-04-30 | Sec Lead | 初稿 |
| (Phase 2 启动后) | + 外部顾问 | 加入 SSO/SCIM/Vector search 路径 |
| (Phase 3 启动后) | + 外部顾问 | 加入 DLP / multi-LLM 路径 |
