# weibo-crawler

> 基于 Python + Flask 的微博关键词爬虫：输入关键词和日期，实时采集、可视化展示，并导出 CSV。
>
> A lightweight Flask-based Weibo keyword crawler with real-time progress and CSV export.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.1-000000?logo=flask&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)

## 项目简介

`weibo-crawler` 是一个面向课程学习和轻量采集场景的微博关键词爬虫。

它把“输入关键词 → 采集 → 展示 → 导出”做成一个可以直接操作的本地网页：

- 输入关键词、起止日期和微博 Cookie；
- 按天、按页采集微博搜索结果；
- 页面实时显示采集条数、请求页数、进度和预计剩余时间；
- 结束后一键导出 7 列 CSV，Excel 可直接打开。

> 关键词匹配由微博搜索接口完成；本项目负责关键词编码、时间切片、翻页、HTML 解析、去重和结果导出。

## 界面预览

![运行界面](docs/screenshot.png)

## 功能特点

- **关键词 + 时间范围**：支持最长 31 天，按天切片请求。
- **实时进度**：后台线程采集，前端每秒轮询，不阻塞页面。
- **增量表格**：只追加新增行，不整表刷新。
- **可停止**：随时停止，已采集结果保留。
- **CSV 导出**：UTF-8 BOM，Excel 打开不乱码。
- **登录态自检**：检测到登录页会明确提示，而不是静默返回 0 条。
- **单文件后端**：所有 Python 逻辑集中在 `app.py`，方便阅读和二次修改。

## 技术栈

| 技术 | 用途 |
| --- | --- |
| Python 3.12 | 运行环境（3.10+ 理论可用） |
| Flask 3.1 | 本地 Web 服务、页面渲染、JSON 接口 |
| requests 2.32 | 请求微博搜索页 |
| parsel 1.10 | XPath / CSS 选择器解析 HTML |
| 原生 HTML / CSS / JavaScript | 页面、样式、轮询和表格 |

## 目录结构

```text
weibo-crawler/
├── app.py                  # Flask 服务 + 爬虫 + CSV 导出
├── requirements.txt        # Python 依赖
├── run.bat                 # Windows 一键启动脚本
├── templates/
│   └── index.html          # 页面结构
├── static/
│   ├── app.js              # 轮询、表格渲染、导出
│   └── style.css           # 页面样式
├── docs/
│   └── screenshot.png      # README 预览图
├── README.md
├── LICENSE
├── SECURITY.md
├── .gitignore
├── .gitattributes
└── .editorconfig
```

## 快速开始

### 1. 克隆仓库

```bash
git clone https://github.com/star-rail6/weibo-crawler-lite.git
cd weibo-crawler-lite
```

### 2. 创建虚拟环境（推荐）

Windows：

```bash
python -m venv .venv
.venv\Scripts\activate
```

macOS / Linux：

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. 安装依赖

```bash
pip install -r requirements.txt
```

### 4. 启动

```bash
python app.py
```

浏览器会自动打开：

```text
http://127.0.0.1:5000
```

如果不想自动打开浏览器：

```bash
python app.py --no-browser
```

Windows 用户也可以在安装依赖后直接双击 `run.bat`。

### 5. 在 PyCharm 中运行

1. 用 PyCharm 打开本项目文件夹；
2. 选择 Python 3.10+ 解释器；
3. 运行 `app.py`；
4. 浏览器访问 `http://127.0.0.1:5000`。

## 使用步骤

1. 登录 [weibo.com](https://weibo.com)；
2. 按下方步骤复制 Cookie；
3. 在页面填写关键词、起止日期、Cookie 和每天最多页数；
4. 点击“开始爬取”；
5. 观察进度和表格；
6. 点击“停止”可提前结束；
7. 点击“导出 CSV”下载结果。

### 如何获取 Cookie

1. Chrome / Edge 打开 `https://weibo.com` 并完成登录；
2. 按 `F12` 打开开发者工具；
3. 切换到 **Network（网络）**；
4. 刷新页面；
5. 点击任意一个 `weibo.com` 请求；
6. 在 **Headers → Request Headers** 中找到 `Cookie`；
7. 复制 `Cookie:` 后面的完整值，粘贴到页面输入框。

> Cookie 只保存在当前进程的内存中，不会写入日志，也不会进入导出文件。请勿把 Cookie 提交到 Git 仓库或公开分享。

## 导出字段

CSV 固定 7 列：

| 字段 | 说明 |
| --- | --- |
| 发布时间 | 统一成 `YYYY-MM-DD HH:MM` |
| 作者 | 微博昵称 |
| 内容 | 微博正文 |
| 转发 | 转发数 |
| 评论 | 评论数 |
| 点赞 | 点赞数 |
| 链接 | 原微博链接 |

文件名格式：

```text
weibo_20261206_220000.csv
```

## 实现思路

```text
浏览器
  │  填写关键词 / 日期 / Cookie
  ▼
Flask 路由 /api/start
  │  校验参数、重置 STATE、启动后台线程，立即返回
  ▼
crawl_worker 线程
  │  按天循环 → 按页循环
  │  build_url() 拼搜索 URL
  │  requests 请求微博
  │  is_login_page() 判断登录页
  │  parse_page() 解析 HTML
  │  按 mid 去重，追加到 STATE
  ▼
浏览器每秒 GET /api/status?since=N
  │  只取新增行
  ▼
表格追加 + 进度更新
  │
  ▼
GET /api/export → CSV 文件
```

### 核心文件 `app.py`

- `build_url()`：拼关键词、日期、页码；
- `crawl_worker()`：后台采集主线；
- `parse_page()`：解析一页 HTML；
- `STATE` / `LOCK` / `STOP`：内存状态、线程锁、停止事件；
- 5 个 Flask 路由：页面、启动、停止、状态、导出。

### HTTP 接口

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| GET | `/` | 返回主页面 |
| POST | `/api/start` | 校验参数并启动采集线程 |
| POST | `/api/stop` | 设置停止事件 |
| GET | `/api/status?since=N` | 返回新增结果、进度、预计时间 |
| GET | `/api/export` | 下载 CSV |

## 项目限制

这是一个**轻量课程项目**，不是生产级爬虫：

- 单任务：同一时间只运行一个采集任务；
- 内存存储：服务重启后结果丢失，请先导出；
- 最长 31 天，每天最多 20 页；
- 每页之间固定等待 2 秒，采集速度较慢；
- 没有自动按小时切片，热门关键词可能被截断；
- 微博页面结构和登录策略可能变化，选择器需要相应维护；
- 不保证在所有网络环境和所有时间可用。

## 常见问题

### Cookie 无效或已过期

重新登录 `weibo.com`，按上面的步骤重新复制 Cookie。  
如果页面提示登录页，说明当前 Cookie 没有通过微博的登录校验。

### 端口 5000 被占用

关闭之前残留的 Python 进程，或修改 `app.py` 中的：

```python
PORT = 5000
```

改成其他端口，例如 `5001`。

### 采集结果为 0 条

可能原因：

- Cookie 失效；
- 关键词当天没有结果；
- 微博返回了登录页或访客页；
- 页面结构发生变化。

先看页面上的错误提示，再检查 Cookie 和网络。

### 缺少依赖

```bash
pip install -r requirements.txt
```

确认当前 IDE / 终端使用的是同一个 Python 解释器。

## 安全与合规

- 本项目仅用于课程学习、技术交流和非商业用途；
- 只采集公开可见的微博搜索结果；
- 请遵守微博的用户协议、robots 规则和当地法律法规；
- 不要采集、传播他人隐私数据，不要用于骚扰、画像或商业爬取；
- Cookie 属于敏感凭据，请勿提交到仓库、截图或公开分享；
- 导出的 CSV 可能包含用户内容，公开前请自行评估。

更详细的说明见 [SECURITY.md](SECURITY.md)。

## License

本项目使用 [MIT License](LICENSE)。

如果这个项目对你有帮助，欢迎 Star。
