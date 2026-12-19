# Changelog

本项目的所有重要变更都将记录在此文件中。格式参考 [Keep a Changelog](https://keepachangelog.com/)，版本号遵循语义化版本（Semantic Versioning）。

## [0.3.0] - 2026-12-19

### Added

- **按域名限流与 `429`/`503` 退避重试**：`ScanConfig` 新增 `per_host_concurrency`（默认 `3`）与 `max_retries`（默认 `2`），CLI 同步新增 `--per-host-concurrency` 与 `--retries` 参数；遇到限流时自动释放信号量、优先尊重 `Retry-After` 响应头并支持 `cancel_event` 即时打断。
- **URL 并发去重缓存（Singleflight）**：引擎对剥离 `#锚点` 后相同的外链仅发起 1 次网络请求，多处引用共享结果并完整保留各自原始文件路径与行号。
- **更全面的 Markdown 与 HTML 解析**：支持引用式链接定义 `[ref]: url`（自动避开脚注与正文冒号）、尖括号自动链接 `<https://...>`、HTML `<a href>` / `<img src>`（自动还原 `&amp;` 等实体）。
- **仓库根相对路径解析**：自动向上探测 `.git` 仓库根目录，使 `/docs/...` 类路径在 Windows 与 Linux 下均可准确解析。

### Fixed

- **HTML 注释假链接误报**：单趟过滤单行与跨行 `<!-- ... -->` 注释内的链接，行号零偏移。
- **协议相对 URL 误判**：将 `//cdn.example.com/...` 规范为 `https://...` 并正确归类为外链。
- **非 UTF-8 编码文件崩溃**：`parse_file()` 按 `utf-8-sig → gb18030 → utf-8 (replace)` 顺序解码，兼容 Windows GBK 文档与带 BOM 文件。
- **空白异常原因**：捕获 `httpx.HTTPError` 时始终附带异常类名（如 `请求失败 (ConnectError)`），消除空白报错。
- **维基百科等站点 `HTTP 403`**：`User-Agent` 升级为包含项目地址的标准格式，解决 Wikimedia 等站点的误拦。

## [0.2.0] - 2026-12-17

### Added

- **桌面 GUI 外壳（`gui/`）**：在**零修改 `core/` 核心引擎代码**的前提下，基于 `CustomTkinter` 构建桌面应用，支持选择目录/文件、配置并发与超时、配置忽略规则、实时进度条、按状态筛选结果及一键中途取消。
- **线程隔离调度器（`gui/worker.py`）**：通过后台线程运行独立 `asyncio` 事件循环，使用线程安全 `queue.Queue` 回传进度事件，并通过 `loop.call_soon_threadsafe(cancel_event.set)` 实现安全跨线程取消。
- **隔离的 GUI 可选依赖**：将 `customtkinter` 隔离在 `pyproject.toml` 的 `[project.optional-dependencies] -> gui` 分组中，纯 CLI 安装不引入界面依赖；新增 `md-linkcheck-gui` 启动入口。
- **自动化 Windows `.exe` 发布流水线（`.github/workflows/release.yml`）**：推送 `v*` 标签时，在 `windows-latest` 上通过 PyInstaller 自动构建免 Python 单文件 `md-linkcheck-windows-x64.exe` 并自动附加到 GitHub Release。
- **离线后台调度单测（`tests/test_gui_worker.py`）**：新增 4 条无需显示器的全离线测试，覆盖实时进度队列、跨线程取消、异常上报与防并发重复启动。

## [0.1.0] - 2026-12-17

### Added

- **核心数据契约（`core/models.py`）**：定义不可变数据类 `LinkItem`、`CheckResult`，枚举 `LinkKind`、`CheckStatus`，以及扫描配置 `ScanConfig`。
- **Markdown 解析器（`core/parser.py`）**：按行精准提取链接与图片并记录行号；过滤围栏代码块、行内代码、纯页内锚点及 `mailto:` / `tel:` 等非 HTTP 协议；支持含括号 URL、可选标题、尖括号含空格路径与徽章嵌套。
- **链接校验器（`core/checker.py`）**：
  - 本地路径剥离 `#锚点` 与 `?查询参数`，解码 URL 编码并基于当前文档目录验证存在性；
  - 外链校验复用 `httpx.AsyncClient`，通过 `asyncio.Semaphore` 并发限流，支持重定向与超时控制，并在 `HEAD` 返回 `403` / `405` 时自动降级流式 `GET` 重试。
- **扫描编排器（`core/engine.py`）**：递归扫描 `.md` 文件并自动跳过 `.git`、`node_modules`、`.venv` 等无关目录；支持 `ignore_patterns` 忽略规则、逐条触发 `on_progress` 回调及响应 `cancel_event` 优雅取消。
- **命令行外壳（`cli.py`）**：基于 `typer` 提供 `md-linkcheck` 命令，支持 `--concurrency`、`--timeout`、`--ignore`、`--json` 及 `0` / `1` / `2` 标准退出码。
- **工程质量保障**：配套 38 条 100% 离线单元测试（`tmp_path` + `httpx.MockTransport`）、`core/` 零 UI/CLI 耦合红线守卫测试，以及 GitHub Actions 自动化 CI（`ruff` + `pytest`）。
