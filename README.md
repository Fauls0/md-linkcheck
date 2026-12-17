# md-linkcheck

[![CI](https://github.com/Fauls0/md-linkcheck/actions/workflows/ci.yml/badge.svg)](https://github.com/Fauls0/md-linkcheck/actions/workflows/ci.yml)

一个轻量、快速、异步并发的 Markdown 链接与图片有效性校验工具。递归扫描单个 `.md` 文件或整个文档目录，精准输出 **文件路径 + 行号 + 目标 + 失败原因**，并原生支持接入 CI。

## 核心特性

- **精准定位行号**：按行扫描 Markdown 行内链接 `[text](target)` 与图片 `![alt](target)`，支持含括号 URL（如维基百科）、可选标题、尖括号含空格路径及徽章嵌套。
- **零误报过滤**：自动忽略围栏代码块（`` ``` `` / `~~~`）与行内代码（`` `...` ``）中的假链接，自动跳过纯页内锚点（`#section`）与非 HTTP 协议（`mailto:`、`tel:` 等）。
- **本地路径校验**：自动剥离 `#锚点` 与 `?查询参数`，解码 `%20` 与中文 URL 编码，基于当前 `.md` 文件目录判断目标是否存在。
- **异步并发外链校验**：基于 `httpx.AsyncClient` 与 `asyncio.Semaphore` 并发限流，支持重定向与超时控制；优先发 `HEAD`，遇到 `403` / `405` 自动降级流式 `GET` 重试。
- **原生适配 CI**：全部通过返回退出码 `0`，发现任意断链返回 `1`，目标路径不存在返回 `2`；支持 `--json` 结构化输出。
- **核心与外壳解耦**：纯逻辑引擎（`core/`）与命令行（`cli.py`）、桌面界面（`gui/`）严格隔离，内置 `on_progress` 进度回调与 `cancel_event` 优雅取消机制。
- **桌面 GUI 与免环境 `.exe`**：提供基于 `CustomTkinter` 的桌面端，扫描不卡界面、支持中途取消与结果筛选；GitHub Releases 直接提供免 Python 环境双击即用的 Windows `.exe`。

## 快速开始（3 分钟上手）

前置要求：Python 3.12+ 与 [uv](https://docs.astral.sh/uv/)。

### 方式一：直接通过 `uv tool` 安装命令行工具

```bash
uv tool install git+https://github.com/Fauls0/md-linkcheck.git
md-linkcheck --help
```

### 方式二：克隆源码本地运行

```bash
git clone https://github.com/Fauls0/md-linkcheck.git
cd md-linkcheck
uv sync
uv run md-linkcheck README.md
```

### 方式三：使用桌面 GUI（Windows 免安装 `.exe` 或源码启动）

- **无需 Python 环境（推荐给普通用户）**：前往 [GitHub Releases](https://github.com/Fauls0/md-linkcheck/releases) 下载 `md-linkcheck-windows-x64.exe`，双击即可运行。
- **从源码启动桌面端**：

```bash
uv sync --extra gui
uv run md-linkcheck-gui
```

## 使用示例

```bash
# 扫描当前目录下所有 Markdown 文件（自动跳过 .git / node_modules / .venv）
uv run md-linkcheck .

# 扫描单个文件
uv run md-linkcheck docs/guide.md

# 自定义并发数、超时时间并忽略本地调试地址与指定域名
uv run md-linkcheck docs/ --concurrency 20 --timeout 5 --ignore localhost --ignore "https://internal.example.com/*"

# 输出 JSON 格式报告（便于脚本或流水线消费）
uv run md-linkcheck README.md --json
```

### CLI 参数说明

| 参数 | 简写 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `target` | — | `.` | 要扫描的 Markdown 文件或目录路径 |
| `--concurrency` | `-c` | `10` | 外链校验最大并发数（须 `>= 1`） |
| `--timeout` | `-t` | `10.0` | 单次外链请求超时秒数（须 `>= 0.1`） |
| `--ignore` | `-i` | 无 | 忽略匹配该子串或通配符的链接（可重复传入多次） |
| `--json` | — | `false` | 以 JSON 格式输出完整扫描结果与汇总 |

### 退出码约定

| 退出码 | 含义 |
| :--- | :--- |
| `0` | 全部链接有效（或已忽略），无断链 |
| `1` | 检测到至少 1 处断链 |
| `2` | 指定的扫描路径不存在 |

### 输出示例

```text
发现 2 处断链：
  [BROKEN] docs/guide.md:12 -> ./missing.png (本地文件不存在: ./missing.png)
  [BROKEN] docs/guide.md:27 -> https://example.com/404 (HTTP 404)
扫描完成：共 8 条链接（通过 6，断链 2，跳过 0）
```

## 接入 GitHub Actions

```yaml
- name: Check Markdown links
  run: uvx --from git+https://github.com/Fauls0/md-linkcheck.git md-linkcheck docs/
```

## 本地开发与离线测试

本项目全部单元测试（本地路径 `tmp_path` + 外链 `httpx.MockTransport`）100% 离线可重复，无需访问外网：

```bash
uv sync
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

## 变更日志与版本规划

- 完整版本变更记录请查看 [CHANGELOG.md](./CHANGELOG.md)。
- **`v0.1.0`**：纯逻辑核心引擎（`core/`）+ Typer 命令行工具 + 全离线测试 + GitHub Actions CI。
- **`v0.2.0`**（当前版本）：在零修改核心引擎代码的前提下新增 `CustomTkinter` 桌面 GUI（后台线程跑 `asyncio`、实时进度条、中途取消、结果筛选）与 GitHub Actions + PyInstaller 自动打包 Windows `.exe`。

## 许可证

本项目基于 [MIT License](./LICENSE) 开源。
