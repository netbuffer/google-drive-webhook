# 🚀 Google Drive → HTTP 投递桥

> ✨ **公开的是通用能力，保密的是业务意图** · 🔒 **读哪些文件、调哪个云端接口、用什么凭据，全在加密包里**
>
> 国内环境无法直连 Google 服务时，借用 GitHub 托管 Runner 跨越网络边界：从 Google Drive 读取指定文件，经固定出口中转调用目标 HTTP 接口。

---

## 📑 目录

| | 章节 | 看什么 |
| --- | --- | --- |
| 🎯 | 设计动机与原则 | 为什么这么拆、保密底线在哪 |
| 🏗️ | 总体架构 | 三个执行边界与数据流 |
| 📂 | 目录结构与职责 | 每个文件为什么在这、哪些能开源 |
| 🔄 | 端到端流转 | 一次运行分 6 步怎么走 |
| 📜 | 核心契约 | 加密包结构、job 能力、中转调用 |
| ✅ | 上线前必填参数 | 需要你逐项确认的 9 个值 |
| ⚡ | 快速开始 | 本地加密打包 → 配置 Secrets → 验证 |
| 🛡️ | 安全与自检 | 红线、日志脱敏、本地测试 |

---

## 🎯 1. 设计动机与原则

**问题** 🔍：国内服务器无法直连 Google，而 Google Drive 每天会产出新内容，需要自动送到国内可达的 HTTP 接口。

**解法** 💡：把「能连 Google 的那一半」放到 GitHub 托管的海外 Runner 上，把「业务规则与凭据」锁进加密包，让 Runner 只做无状态搬运工；目标接口由固定出口的中转服务转发，调用方无需维护出口 IP 白名单。

| 原则 | 落地方式 |
| --- | --- |
| 🟢 公开能力，保密意图 | `src/` 全是通用 Drive 读取、加解密、HTTP 中转；业务规则只在加密的 `JOB_BUNDLE` 中 |
| 🔒 不用 Variables 存业务信息 | 公开仓库的 Actions Variables 对所有人明文可见，一律禁用 |
| 🧠 业务代码不留痕 | 私有 `job.py` 在 Runner 内存中解密执行，不落盘、不进日志、不进 artifacts |
| 🛡️ 防止陌生人滥用 | 加密 bundle 内带 `allowedActors` 白名单，运行时校验触发者 |
| 🔑 凭据不进公开仓库 | 中转标识与目标凭据全部加密存入 GitHub Secrets |

---

## 🏗️ 2. 总体架构

```mermaid
flowchart TB
  subgraph LOCAL["本机（不提交）"]
    P["private/settings.json<br/>+ job.py + Google 凭据"]
    PK["scripts/pack_job.py<br/>AES-256-GCM 加密"]
    P --> PK
  end

  subgraph GH["公开 GitHub 仓库"]
    WF[".github/workflows/sync.yml<br/>定时 / 手动 / dispatch"]
    SEC["GitHub Secrets<br/>JOB_BUNDLE · JOB_BUNDLE_KEY · Google 凭据"]
    BT["src/bootstrap.py<br/>解密 → 校验 → 内存执行"]
    WF --> BT
    SEC -.->|运行时注入| BT
  end

  subgraph RUN["GitHub Runner（海外，无状态）"]
    RD["src/drive_reader.py<br/>只读 Drive"]
    JOB["私有 job（内存中）<br/>选文件 · 组装内容"]
    RC["src/relay_client.py<br/>通用 HTTP 中转调用"]
    BT --> RD --> JOB --> RC
  end

  PK -.->|密文填入| SEC
  RC -->|HTTPS 经固定出口中转| T["目标 HTTP 接口"]

  style LOCAL fill:#f6f8fa,stroke:#8c959f
  style GH fill:#eef6ff,stroke:#54aeff
  style RUN fill:#fff8e6,stroke:#d4a72c
```

**三个执行边界** 📍

| 边界 | 运行位置 | 职责 | 能看到什么 |
| --- | --- | --- | --- |
| 💻 打包边界 | 你的本机 | 编写明文业务文件并加密 | 全部明文与密钥 |
| ☁️ 编排边界 | GitHub 仓库 + Actions | 调度、注入 Secrets、启动运行时 | 仅密文与 `secrets.*` 名称 |
| ⚙️ 执行边界 | GitHub Runner | 读 Drive、执行私有 job、调用中转接口 | 解密后的内存态业务数据 |

---

## 📂 3. 目录结构与职责

```text
.
├── .github/workflows/
│   ├── sync.yml              # ⏰ 调度入口：只声明触发条件、权限与 Secrets 注入
│   └── validate.yml          # ✅ 质量门禁：compileall + ruff check + pytest
├── src/                      # 🌐 公开运行时（所有文件都与具体业务无关）
│   ├── bootstrap.py          # 🔓 解密 bundle → 校验 actor → 内存 exec 私有 job
│   ├── crypto.py             # 🔑 AES-256-GCM 加解密
│   ├── dingtalk_client.py    # 🔔 可选群通知客户端（Webhook Markdown）
│   ├── drive_reader.py       # 📥 Google Drive v3 只读客户端（Service Account）
│   ├── relay_client.py       # 📤 通用 HTTP 中转客户端（固定出口转发）
│   ├── errors.py             # 🚨 统一异常类型与退出码映射
│   └── __init__.py
├── scripts/
│   ├── pack_job.py           # 📦 本地打包器：单一 settings.json → JOB_BUNDLE + KEY + Secrets
│   └── verify_drive.py       # 🔎 只读验证：用同一份 settings.json 检查 Drive 访问
├── tests/                    # 🧪 加解密、bootstrap、中转调用的单元测试
├── private/                  # 🔒 [gitignored] 本机明文业务文件与内部文档
├── .editorconfig             # 🎨 编辑器格式约定
├── .gitattributes            # 📎 换行符与二进制文件约定
├── .gitignore                # 🚫 排除 private/、密钥、缓存与 IDE 文件
├── pyproject.toml            # ⚙️ pytest / ruff 工具配置
├── requirements.txt          # 📋 运行时依赖
├── requirements-dev.txt      # 🧰 开发/CI 依赖
├── LICENSE                   # 📄 MIT
├── README.md                 # 📖 本文件（面向人类读者）
└── AGENTS.md                 # 🤖 给 AI 智能体的协作规范与红线
```

**为什么这样划分** 🧩

- 🟢 `src/` 与 `.github/` 可以放心开源：换个业务目标（不同的 Drive 目录、不同的目标接口），**这两个目录一行都不用改**。
- 📦 `scripts/` 只在本机运行，不进 CI，负责把「明文」变成「密文」。
- 🔒 `private/` 被 `.gitignore` 排除，是唯一存放明文规则、地址与内部文档的地方。
- 🧪 `tests/` 用 mock 验证公开运行时，不依赖任何真实凭据。

---

## 🔄 4. 端到端流转（逐步拆解）

一次完整运行分 6 步，每一步的输入、输出和执行位置如下：

| 步骤 | 执行位置 | 做什么 | 输入 → 输出 |
| --- | --- | --- | --- |
| **① 触发** ⏰ | GitHub Actions | `schedule` 定时 / `workflow_dispatch` 手动 / `repository_dispatch` 外部触发，启动 `sync.yml` | 事件 → Runner 进程 |
| **② 解密与鉴权** 🔓 | Runner · `src/bootstrap.py` | 从 env 取 `JOB_BUNDLE` 与 `JOB_BUNDLE_KEY`，AES-256-GCM 解密；校验 `allowedActors`；对嵌套 secrets 注册 `::add-mask::` | 密文 → 内存中的 `config` / `secrets` / `jobSource` |
| **③ 认证 Drive** 🎫 | Runner · `src/drive_reader.py` | 用 Service Account 换取 `drive.readonly` 凭证 | Google 凭据 → Drive v3 客户端 |
| **④ 选文件并下载** 📥 | Runner · 私有 `job.py` 调用 `ctx.reader` | 按 `config.selection.query` 分页列出文件，逐个 `download_bytes(file_id)` | Drive `q` 表达式 → 文件元数据与字节流 |
| **⑤ 组装载荷** 🧩 | Runner · 私有 `job.py`（内存） | 按 `config` 中的业务规则处理文本/图片/路由，拼出目标接口要求的请求 | Drive 文件 → 请求体与参数 |
| **⑥ 中转调用** 📤 | Runner · `src/relay_client.py` | 按 `secrets` 中的中转地址与路径，HTTPS 调用固定出口中转接口，校验返回 `errcode` | 请求体 → 目标接口响应 |

### 数据流示意 🌊

```text
Google Drive 文件 📁
   │  iter_files(q)  →  [{id, name, mimeType, modifiedTime, ...}]
   │  download_bytes(id)  →  bytes
   ▼
私有 job（内存）🧠  ←  config（选哪些文件 / 怎么分组 / 什么规则）
   │  按目标接口契约拼请求
   ▼
src/relay_client.py 📤  →  <中转地址>/<中转标识>/<目标路径>
   ▼
固定出口中转服务 🔁  →  目标 HTTP 接口 ✅
```

> ⚠️ **注意**：第 ④⑤ 步的具体规则**不在公开仓库中**。公开代码只提供 `ctx.reader` 等通用能力，具体「读哪个文件夹、按什么条件筛、调哪个接口」由 `private/settings.json` 与 `private/job.py` 决定，并加密进 `JOB_BUNDLE`。

---

## 📜 5. 核心契约

### 5.1 🔐 加密 Bundle 结构（由 `scripts/pack_job.py` 生成）

```json
{
  "version": 1,
  "allowedActors": ["github-actions[bot]"],
  "config": { "selection": {}, "业务规则字段": "..." },
  "secrets": { "中转地址": "...", "中转标识": "...", "目标凭据": "..." },
  "jobSource": "def run(ctx): ..."
}
```

> 🔑 密钥与密文使用 AES-256-GCM 认证加密，AAD 固定为 `gdw-job-bundle-v1`，防止密文被挪用到其他上下文。

### 5.2 🧰 私有 `job.py` 可用的能力（`JobContext`）

| 成员 | 作用 |
| --- | --- |
| `ctx.reader.iter_files(query, page_size=100)` | 📥 按 Drive v3 `q` 语法分页列文件，返回元数据 dict 迭代器 |
| `ctx.reader.download_bytes(file_id)` / `download_text(file_id)` | 💾 下载字节流或文本（Google Docs 自动导出；默认上限 256 MiB） |
| `ctx.config` | ⚙️ 解密后的业务配置（筛选条件、路由规则等） |
| `ctx.secrets` / `ctx.require_secret(name)` / `ctx.require_secret_map(name)` | 🔒 解密后的凭据；后者用于嵌套字典 |
| `ctx.meta` / `ctx.logger` | 📝 运行元信息与日志器 |

> 💡 私有 job 只需实现 `def run(ctx): ...`；本仓库的 `private/job_template.py` 是本机参考模板。

### 5.3 🔁 中转调用契约（`src/relay_client.py`）

```python
client = RelayClient(base_url, relay_id, prefix="/<中转前缀>")
client.call("GET", "/<远程路径>", params={...})
client.post_json("/<远程路径>", body={...}, **params)
client.post_file("/<远程路径>", filename, raw, content_type, **params)
```

- 实际拼出的 URL 为 `<base_url><prefix>/<relay_id>/<remote_path>?<params>`；
- 中转服务高保真转发 method / query / headers / body，并统一出口 IP；
- 中转鉴权失败与上游业务错误都可能以 **HTTP 200 + 非零 `errcode`** 返回，`RelayClient.call()` 会统一校验并抛 `RelayError`（只含 `errcode`，不回显请求 URL）。

---

## ✅ 6. 上线前必须确认的参数

> 🚧 **当前工程为通用骨架，以下参数尚未填入，需逐项确认后才能提交并跑通。**
> 🔒 这些值全部写入本机 `private/` 并加密进 `JOB_BUNDLE`，不会出现在公开仓库。

| # | 待确认项 | 说明 | 填写位置 |
| --- | --- | --- | --- |
| 1️⃣ | Google 服务账号密钥 | 启用 Drive API、创建 Service Account、共享目标文件夹为「查看者」 | GitHub Secrets |
| 2️⃣ | Drive 文件夹 ID / 筛选条件 | `google.folderId` 与 `config.selection`（`query` 自动生成） | `private/settings.json` |
| 3️⃣ | 文件类型与命名规则 | 哪些是文本、哪些是图片；如何确定标题、正文与分组 | `private/job.py` + `settings.json` |
| 4️⃣ | 增量窗口与去重 | 每次读取最近多久的文件、重复运行如何避免重复投递 | `private/settings.json` + 接收端 |
| 5️⃣ | 中转地址与中转标识 | 公网中转 Base URL、白名单标识与路径前缀 | `private/settings.json` → `secrets` |
| 6️⃣ | 目标接口路径与凭据 | 具体远程路径、鉴权参数与请求格式 | `private/settings.json` → `secrets` + `job.py` |
| 7️⃣ | 载荷格式 | 目标接口要求的 JSON 字段、编码方式与大小限制 | `private/job.py` |
| 8️⃣ | 触发频率 | `sync.yml` 的 cron 表达式，是否启用手动 / 外部触发 | `.github/workflows/sync.yml`（仅调度时间公开） |
| 9️⃣ | 允许的 GitHub 触发账号（可选） | 仓库所有者与定时 bot 自动放行；仅其他协作者需写入 `allowedActors` | `private/settings.json` |

---

## ⚡ 7. 快速开始

1️⃣ **准备 Google 只读凭据** 🎫：启用 Drive API，创建 Service Account 并共享目标文件夹为「查看者」，下载 JSON 密钥放进 `private/`。

2️⃣ **填好第 6 节参数** ✍️：本机只需维护**一个配置文件** `private/settings.json`（从 `private/settings.example.json` 复制），参考 `private/job_template.py` 准备 `private/job.py`。

3️⃣ **只读验证 + 本地加密打包** 📦：

   ```bash
   python -m pip install -r requirements.txt
   python scripts/verify_drive.py --download-all   # 验证 Google 凭据与文件夹读取
   python scripts/pack_job.py                      # 生成全部 GitHub Secrets 到 private/github_secrets.json
   ```

4️⃣ **配置 GitHub Secrets** 🔑：按 `private/github_secrets.json` 的键值逐个填入 `JOB_BUNDLE`、`JOB_BUNDLE_KEY`、`GOOGLE_SERVICE_ACCOUNT_JSON`。

5️⃣ **验证** 🧪：先在 Actions 页手动 Run workflow，确认目标接口收到请求后，再依赖定时任务。

---

## 🛡️ 8. 安全与自检

- 🚫 **红线**：公开仓库与 Actions Variables 中不得出现业务规则、目标地址、凭据或任何业务标识；`private/` 绝不提交。
- 🧹 **日志**：CI 环境下 `bootstrap.py` 自动对 `bundle.secrets` 的所有字符串（含嵌套字典）注册 `::add-mask::`；异常只打印类型名，不回显原始响应或请求 URL。
- 🔐 **权限**：workflow 仅 `contents: read`，`actions/checkout` 关闭凭据持久化，未监听 `pull_request`。
- 🧪 **本地自检**：

  ```bash
  python -m pip install -r requirements-dev.txt
  python -m compileall -q src scripts
  ruff check .
  python -m pytest -q tests
  ```

- 🤖 **AI 协作**：在本仓库中使用 AI 智能体时，请先阅读 [AGENTS.md](AGENTS.md)（公开/私有边界、日志脱敏与验收门禁）。

---

## 📄 许可

MIT — 见 [LICENSE](LICENSE)。

---

> 🎉 **一句话总结**：`private/` 里写规则，`pack_job.py` 加密成密文，GitHub Runner 只负责「读 Drive → 内存解密 → 经固定出口调目标接口」，全程不暴露业务意图。
