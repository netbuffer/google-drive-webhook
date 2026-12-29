# AGENTS.md — AI 智能体协作规范

本文件面向在本仓库中工作的 AI 智能体，定义公开/私有边界、修改权限、编码与日志红线、验收门禁和排障路径。
`README.md` 是面向人类的设计说明；本文件是面向智能体的可执行约束。
**本文件本身是公开文件，不得写入任何凭据、业务标识、目标地址、外部服务账号或本机路径。**

---

## 0. 首要红线（先读再动手）

1. **公开/私有严格二分**：本仓库公开的是通用运行时能力；业务规则、文件筛选条件、目标接口与凭据只存在于本机 `private/`（已 gitignore）。不得把 `private/` 中任何内容搬运、转述、举例或加密前明文写入公开文件、提交信息、测试夹具、issue 或日志。
2. **中性化是硬要求**：公开文件（含本文件）不得出现具体业务名称、目标平台/产品名、域名/主机名、账号或应用标识、文件夹 ID、Webhook/API Key、令牌、服务账号邮箱、云项目 ID、业务文案示例、外部定时任务 ID、本机用户名与绝对路径。需要列举敏感词表时，词表只放 `private/`，绝不入库。
3. **禁止泄露运行态敏感值**：不要把 Secrets、密钥、token、完整 URL、文件路径、文档标题/正文、文件 ID、媒体 ID 打印到日志、异常消息、测试输出或提交信息。
4. **不提交 `private/` 与 `.workbuddy/`**：任何 `git add` 前先确认暂存区不含这两个目录及任何 `.env` / `*.json` 凭据文件。
5. **外部写操作先说明再执行**：修改 GitHub Secrets、外部调度器、远程分支历史或部署环境属于外部写操作，须先说明影响并获得用户确认；不得回显其值。

---

## 1. 架构与职责分层

| 边界 | 范围 | 允许看到什么 | 关键不变量 |
| --- | --- | --- | --- |
| 打包边界（本机） | `private/`、`scripts/pack_job.py`、`scripts/verify_drive.py` | 全部明文与密钥 | 明文不落公开仓库、不进 CI |
| 编排边界（公开仓库） | `.github/`、`README.md`、`AGENTS.md`、依赖与配置文件 | 只有密文与 Secrets 名称 | workflow 不含业务逻辑，`secrets` 不进 `if:` 表达式 |
| 执行边界（Runner） | `src/` | 运行时内存中解密后的数据 | 私有 job 不落盘、不进日志、不作为 artifact 上传 |

三方 Secrets 名称（公开名称本身无敏感内容）：`JOB_BUNDLE`、`JOB_BUNDLE_KEY`、`GOOGLE_SERVICE_ACCOUNT_JSON`。
禁止使用 Actions Variables 存放业务信息（公开仓库对所有人明文可见）。

---

## 2. 文件级修改权限

| 路径 | 可修改 | 约束 |
| --- | --- | --- |
| `src/crypto.py` | 可 | Bundle 线格式为 `MAGIC(4) + VERSION(1) + NONCE(12) + AES-256-GCM(密文‖标签16)`，base64 编码，AAD 为 `gdw-job-bundle-v1`。改格式必须同步升版本并考虑已部署 bundle 的兼容性；认证失败只抛 `BundleError`，不回显密文或密钥 |
| `src/bootstrap.py` | 可 | 仅从环境变量读 `JOB_BUNDLE` / `JOB_BUNDLE_KEY`；保持 `allowedActors` 校验与仓库所有者默认放行；保持对嵌套 `bundle.secrets` 的递归 `::add-mask::`；`exec` 私有源码仅在内存中；异常统一收口，未知异常只打印类型名 |
| `src/drive_reader.py` | 可 | 唯一与 Google 通信的模块，只读 scope；不得加入文件夹 ID、查询规则或业务判断；Google 原生文档走 `export_media`，普通文件走 `get_media`；认证日志不得打印服务账号邮箱或项目 ID |
| `src/relay_client.py` / `src/dingtalk_client.py` | 可 | 通用 HTTP 能力，不得硬编码业务路径、域名或凭据；异常不回显请求 URL；返回错误只含结构化错误码 |
| `src/errors.py` | 可 | 保持异常继承关系与退出码语义：`ConfigurationError`（含 `BundleError` / `AccessDeniedError`）→ 2；其他 `BridgeError` 与未知异常 → 1；成功 → 0 |
| `scripts/pack_job.py` | 可 | 公开仓库与私有配置的唯一桥接点；不传 `--key` 时每次生成新密钥，因此更新时 `JOB_BUNDLE` 与 `JOB_BUNDLE_KEY` 必须成对同步（或显式 `--key` 复用），并在输出中提醒用户；生成的 `github_secrets.json` 只写 `private/` |
| `scripts/verify_drive.py` | 可 | 只读验证，复用同一份私有配置，不做写操作 |
| `.github/workflows/sync.yml` | 谨慎 | 只声明触发条件、权限 `contents: read`、外部 IP 采集与 Secrets 注入；`checkout` 保持 `persist-credentials: false`；`run-name` 用于显示触发来源；不监听 `pull_request` |
| `.github/workflows/validate.yml` | 可 | 质量门禁：`compileall` + `ruff check` + `pytest`；不引用 `private/` 或已删除路径 |
| `tests/` | 可 | 只用 mock 与中性化样例（如 `targetId`、`TARGET_1`），不得出现真实凭据、业务标识或联网调用 |
| `README.md` | 可 | 面向人类，允许叙事与 emoji；仍受中性化红线约束 |
| `AGENTS.md` | 可 | 面向 AI；不得写入任何真实敏感值或可反推业务的词表 |
| `private/`、`.workbuddy/` | 按用户明确指示 | gitignored；不提交、不在公开文档中引用其内容 |

---

## 3. 编码与日志约定

- 目标运行时 Python 3.12；UTF-8、LF 换行、4 空格缩进、单行长度 100。
- 遵守 ruff 规则 `E/F/I/UP/B`；新代码使用 `from __future__ import annotations` 与完整类型标注。
- 模块 docstring 与人工注释用中文；异常消息与运行日志字符串用英文。
- 运行日志只允许输出**数量、结果、状态与耗时**，不输出标题、文件名、文件 ID、媒体 ID、邮箱、项目 ID、URL、凭据内容；捕获外部 HTTP 客户端异常时只记录 `type(exc).__name__`。
- 新增依赖须最小必要，并同步维护 `requirements.txt` / `requirements-dev.txt`，说明用途。
- 保持注释与日志的中性化：公开仓库的 CI 日志对所有人可见。

---

## 4. Bundle 与 Secrets 契约

- `scripts/pack_job.py` 产出的 bundle 字段：`version`、`allowedActors`、`config`、`secrets`、`jobSource`（必须定义 `def run(ctx): ...`）。
- `JobContext` 是私有 job 的显式能力边界：`reader`、`config`、`secrets`、`require_secret`、`require_secret_map`、`meta`、`logger`。扩展能力时只增加通用原语，不引入业务语义。
- `bootstrap.py` 先解密并校验 actor，再注册 masks，最后执行 job；顺序不可颠倒。
- 若修改了 `JobContext`、`DriveReader` 或 bundle 结构，需在结论中提醒用户：私有 job 可能需同步调整并重新打包，且重新打包后 GitHub Secrets 需成对更新。
- 判读认证失败：`JOB_BUNDLE authentication failed (wrong key or tampered)` 表示密文与密钥不成对或粘贴截断，不是网络或服务账号问题。

---

## 5. 调度与运行语义

- `sync.yml` 三种触发：`schedule`（UTC cron，**不要使用 `timezone` 字段**，本账号/仓库不支持）、`workflow_dispatch`（可选 `trigger_source` 输入）、`repository_dispatch`（`gdw-sync`）。
- `concurrency: group: gdw-sync, cancel-in-progress: false`，防止并发重复投递。
- GitHub 原生 `schedule` 可能延迟数小时，仅作兜底；生产定时由外部调度器以 `workflow_dispatch` 触发并传 `trigger_source`。
- 因此 Actions 列表中的 actor 会显示为所用 PAT 的账号、标记成「手动运行」：这是预期行为，判断真实来源应看 `run-name` 与日志中的 `TRIGGER_SOURCE`。
- 私有 job 按当天窗口筛选 Drive 文件；上游内容上传可能晚于触发时刻。出现 `No files for today; nothing to deliver` 且退出码 0 表示**正常空跑**，不是调度故障。排查顺序：外部调度器执行历史 → GitHub 运行与 `TRIGGER_SOURCE` → bundle 解密日志 → Drive 文件时间戳。

---

## 6. 变更流程与验收门禁

1. 先判断改动落在公开边界还是 `private/`，确认不跨越保密边界。
2. 最小必要改动；不重构无关代码，不在公开文件中添加业务细节或调试残留。
3. 本地验收（全部通过才算完成）：

   ```bash
   python -m compileall -q src scripts
   python -m ruff check .
   python -m pytest -q tests
   ```

4. 公开文件中性化自检：用保存在 `private/` 的词表扫描所有拟提交文件；并执行 `git check-ignore private/` 确认忽略规则仍生效。
5. 提交前检查 `git status --short` 与 `git diff --cached`；**不主动 commit、push、改写历史或强推**，除非用户明确要求。
6. 涉及 Secrets、外部定时器或线上部署的变更，先给出影响面与回滚方式，得到确认后执行，并在结论中写明验证结果。

---

## 7. 常见故障速查

| 现象 | 首因 | 处理方向 |
| --- | --- | --- |
| `JOB_BUNDLE authentication failed (wrong key or tampered)` | 两个 bundle Secrets 不是同一对，或复制时截断 | 从同一份产物成对更新 `JOB_BUNDLE` 与 `JOB_BUNDLE_KEY` |
| `JOB_BUNDLE_KEY is not valid base64` / `must decode to 32 bytes` | 密钥含非法字符或长度不符 | `decode_key` 已容忍首尾空白；重新从对应文件复制全文 |
| `JOB_BUNDLE and JOB_BUNDLE_KEY must be set` | Secrets 未配置或为空 | 检查仓库 Actions Secrets |
| `actor ... is not authorized` | 触发者不在 `allowedActors` | 校验 actor 与仓库所有者放行逻辑 |
| `No files for today; nothing to deliver` | 当天窗口内 Drive 无文件 / 上游尚未上传 | 属正常空跑；核对文件时间戳与触发时间窗口 |
| Actions 显示「Manually run by ...」 | `workflow_dispatch` 使用 PAT 的正常表现 | 查 `run-name` 与 `TRIGGER_SOURCE`，不要误判为调度失效 |
| 原生定时未按时执行 | GitHub 调度器延迟或漏投 | 查外部调度器历史；不要依赖 `schedule` 的准点性 |
