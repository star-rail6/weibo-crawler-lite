# -*- coding: utf-8 -*-
"""微博关键词爬虫（极简版）

功能：
    输入关键词、起止日期和微博 Cookie，按天翻页采集搜索结果，
    页面实时显示作者、发布时间、正文、转发/评论/点赞，结束后导出 CSV。

设计原则：
    1. 只用一个 Python 文件，不拆模块、不引入数据库、不做复杂调度；
    2. 先按天循环，再按页循环，逻辑一眼能看懂；
    3. 前端每秒轮询一次 /api/status，增量追加表格；
    4. 只保留最核心的字段和功能。

运行：
    python app.py
    浏览器打开 http://127.0.0.1:5000
"""

from __future__ import annotations

import csv
import io
import re
import sys
import threading
import time
import webbrowser
from datetime import date, datetime, timedelta
from urllib.parse import quote

try:
    import requests
    from flask import Flask, Response, jsonify, render_template, request
    from parsel import Selector
except ImportError as exc:  # 提示用户用错了解释器或没装依赖
    raise SystemExit(
        f"缺少依赖：{getattr(exc, 'name', '')}。"
        "请先运行：pip install -r requirements.txt"
    ) from exc

app = Flask(__name__)
app.json.ensure_ascii = False

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------
MAX_DAYS = 31              # 最多查询多少天
MAX_PAGES_LIMIT = 20       # 每天最多翻多少页
REQUEST_TIMEOUT = 20       # 单次请求超时（秒）
PAGE_DELAY = 2.0           # 每页之间的等待，避免请求过快
PORT = 5000

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/122.0.0.0 Safari/537.36"
)

LOGIN_MARKERS = (
    "passport.weibo.com/sso/signin",
    "passport.weibo.com/visitor",
    "Sina Visitor System",
    "visitor/genvisitor",
    "登录 - 微博",
)

# ---------------------------------------------------------------------------
# 全局任务状态（本项目同一时间只跑一个任务，所以不需要任务 id）
# ---------------------------------------------------------------------------
STATE: dict = {}
LOCK = threading.RLock()
STOP = threading.Event()


class StopCrawl(Exception):
    """用户点击停止时用来跳出循环。"""


def reset_state(keyword: str, start: date, end: date, max_pages: int) -> None:
    with LOCK:
        STATE.clear()
        STATE.update({
            "running": False,
            "done": False,
            "stopped": False,
            "error": "",
            "message": "等待开始",
            "keyword": keyword,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "max_pages": max_pages,
            "rows": [],
            "seen": set(),
            "requests": 0,
            "max_requests": 0,
            "total_days": 0,
            "current_day": 0,
            "current_page": 0,
            "started_at": None,
            "finished_at": None,
        })


# ---------------------------------------------------------------------------
# 网页解析
# ---------------------------------------------------------------------------
def clean_text(text: str) -> str:
    """去掉零宽字符、展开/收起按钮等页面噪声。"""
    text = text or ""
    text = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", text)
    text = text.replace("\u00a0", " ").replace("\u3000", " ")
    text = re.sub(r"(?:展开全文|展开|收起)\s*[a-zA-Z]?\s*$", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def normalize_time(raw: str) -> str:
    """把“14分钟前 / 今天 10:20 / 12-03 10:20”统一成 YYYY-MM-DD HH:MM。"""
    raw = re.sub(r"\s+", " ", (raw or "").strip())
    if not raw:
        return ""
    raw = raw.split("来自")[0].strip()
    now = datetime.now()

    if "刚刚" in raw:
        return now.strftime("%Y-%m-%d %H:%M")

    match = re.match(r"(\d+)\s*秒前", raw)
    if match:
        moment = now - timedelta(seconds=int(match.group(1)))
        return moment.strftime("%Y-%m-%d %H:%M")

    match = re.match(r"(\d+)\s*分钟前", raw)
    if match:
        moment = now - timedelta(minutes=int(match.group(1)))
        return moment.strftime("%Y-%m-%d %H:%M")

    match = re.match(r"(\d+)\s*小时前", raw)
    if match:
        moment = now - timedelta(hours=int(match.group(1)))
        return moment.strftime("%Y-%m-%d %H:%M")

    if raw.startswith("今天") or raw.startswith("昨天"):
        base = now if raw.startswith("今天") else now - timedelta(days=1)
        clock = re.search(r"(\d{1,2}):(\d{2})", raw)
        if clock:
            return f"{base:%Y-%m-%d} {int(clock.group(1)):02d}:{clock.group(2)}"
        return base.strftime("%Y-%m-%d 00:00")

    match = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:\s+(\d{1,2}):(\d{2}))?", raw)
    if match:
        return _datetime_text(*match.groups())

    match = re.match(r"(\d{1,2})-(\d{1,2})(?:\s+(\d{1,2}):(\d{2}))?", raw)
    if match:
        month, day, hour, minute = match.groups()
        return _datetime_text(now.year, month, day, hour, minute)

    return raw


def _datetime_text(year, month, day, hour=None, minute=None) -> str:
    try:
        moment = datetime(int(year), int(month), int(day),
                          int(hour or 0), int(minute or 0))
    except (TypeError, ValueError):
        return ""
    return moment.strftime("%Y-%m-%d %H:%M")


def is_login_page(html: str) -> bool:
    """判断返回的是不是登录页 / 访客验证页。"""
    if not html:
        return True
    if "card-wrap" in html or "card-no-result" in html:
        return False
    return any(marker in html for marker in LOGIN_MARKERS)


def has_next_page(selector: Selector) -> bool:
    """下一页按钮存在且没有 disabled。"""
    for anchor in selector.xpath('//a[contains(@class,"next")]'):
        classes = anchor.attrib.get("class", "")
        if "disabled" not in classes:
            return True
    return False


def page_count(selector: Selector) -> int:
    """读取页码列表中的最大页码；新版页码会被省略号折叠，不能直接数 li。"""
    pages: list[int] = []
    for href in selector.xpath('//ul[contains(@class,"page-list")]//a/@href').getall():
        match = re.search(r"[?&]page=(\d+)", href)
        if match:
            pages.append(int(match.group(1)))
    return max(pages) if pages else 0


def count_of(card: Selector, action: str) -> str:
    raw = "".join(card.xpath(f'.//a[@action-type="{action}"]//text()').getall())
    match = re.search(r"(\d+(?:\.\d+)?\s*(?:万|亿)?)", raw)
    return match.group(1).replace(" ", "") if match else "0"


def like_count_of(card: Selector) -> str:
    raw = card.xpath('.//*[contains(@class,"woo-like-count")]/text()').get()
    if not raw:
        raw = "".join(card.xpath('.//a[@action-type="feed_list_like"]//text()').getall())
    match = re.search(r"(\d+(?:\.\d+)?\s*(?:万|亿)?)", raw or "")
    return match.group(1).replace(" ", "") if match else "0"


def parse_page(selector: Selector) -> list[dict]:
    """从一页搜索结果里提取微博。"""
    rows: list[dict] = []

    for card in selector.xpath('//div[@class="card-wrap"]'):
        # 作者
        anchor = card.xpath('.//a[@nick-name]')
        author = (anchor.attrib.get("nick-name") or "").strip() if anchor else ""
        if not author:
            author = (card.xpath(
                './/div[contains(@class,"info")]//a[contains(@class,"name")]/text()'
            ).get() or "").strip()
        if not author:
            continue

        # 用户主页链接：新版形如 //weibo.com/2078001193?refer_flag=...
        # 先截掉查询串，避免把 refer_flag 误当成用户 ID
        profile = (anchor.attrib.get("href", "") if anchor else "")
        path = profile.split("?")[0]
        match = re.search(r"/u/(\d+)", path) or re.search(r"/(\d{5,})/?$", path)
        user_id = match.group(1) if match else ""

        # 正文：优先完整版，其次普通版，且排除转发块里的正文
        nodes = card.xpath('.//p[@node-type="feed_list_content_full"]')
        if not nodes:
            nodes = card.xpath('.//p[contains(@class,"txt")]')
        text = ""
        for node in nodes:
            if node.xpath('ancestor::div[contains(@class,"card-comment")]'):
                continue
            text = clean_text(node.xpath('string(.)').get() or "")
            # 有些微博正文前会带位置图标（2北京），把这段前缀去掉
            for anchor in node.xpath('.//a'):
                icon = anchor.xpath('./i[contains(@class,"wbicon")]/text()').get()
                if icon != "2":
                    continue
                location = clean_text(anchor.xpath('string(.)').get() or "")
                if location.startswith("2"):
                    location = location[1:]
                if location and text.startswith("2" + location):
                    text = text[len("2" + location):].strip()
                break
            break
        if not text:
            continue

        # 发布时间和原帖链接
        from_node = card.xpath('.//div[contains(@class,"from")]')
        raw_time = ""
        url = ""
        if from_node:
            raw_time = (from_node.xpath('./a[1]/text()').get()
                        or from_node.xpath('string(.)').get() or "")
            url = from_node.xpath('./a[1]/@href').get() or ""
            if url.startswith("//"):
                url = "https:" + url
            url = url.split("?")[0].rstrip("/")

        rows.append({
            "mid": card.attrib.get("mid", ""),
            "user_id": user_id,
            "author": author,
            "time": normalize_time(raw_time),
            "text": text,
            "reposts": count_of(card, "feed_list_forward"),
            "comments": count_of(card, "feed_list_comment"),
            "likes": like_count_of(card),
            "url": url,
        })

    return rows


# ---------------------------------------------------------------------------
# 采集线程
# ---------------------------------------------------------------------------
def build_url(keyword: str, day: date, page: int) -> str:
    start_text = f"{day:%Y-%m-%d}-0"
    end_text = f"{day + timedelta(days=1):%Y-%m-%d}-0"
    return (
        f"https://s.weibo.com/weibo?q={quote(keyword, safe='')}"
        f"&typeall=1&suball=1"
        f"&timescope=custom:{start_text}:{end_text}"
        f"&page={page}"
    )


def crawl_worker(keyword: str, start: date, end: date,
                 cookie: str, max_pages: int) -> None:
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    max_requests = len(days) * max_pages

    session = requests.Session()
    session.headers.update({
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": f"https://s.weibo.com/weibo?q={quote(keyword, safe='')}",
        "Cookie": cookie,
    })

    with LOCK:
        STATE["total_days"] = len(days)
        STATE["max_requests"] = max_requests
        STATE["started_at"] = time.time()
        STATE["message"] = "开始采集…"

    try:
        for day_index, day in enumerate(days, start=1):
            for page in range(1, max_pages + 1):
                if STOP.is_set():
                    raise StopCrawl()

                if STATE["requests"] > 0 and STOP.wait(PAGE_DELAY):
                    raise StopCrawl()

                with LOCK:
                    STATE["current_day"] = day_index
                    STATE["current_page"] = page
                    STATE["message"] = (
                        f"第 {day_index}/{len(days)} 天，第 {page}/{max_pages} 页，请求中…"
                    )

                try:
                    response = session.get(build_url(keyword, day, page),
                                           timeout=REQUEST_TIMEOUT)
                except requests.RequestException as exc:
                    raise RuntimeError(f"网络请求失败：{exc.__class__.__name__}") from exc

                if response.status_code in (418, 429):
                    raise RuntimeError("请求被微博限流（418/429），请稍后再试或减少页数。")
                if response.status_code != 200:
                    raise RuntimeError(f"微博返回异常状态码：{response.status_code}")

                response.encoding = "utf-8"
                html = response.text
                if is_login_page(html):
                    raise RuntimeError(
                        "Cookie 无效或已过期：微博返回了登录页。"
                        "请重新登录 weibo.com，复制新的 Cookie 后再试。"
                    )

                selector = Selector(text=html)
                total_pages = page_count(selector)
                posts = parse_page(selector)

                new_count = 0
                with LOCK:
                    STATE["requests"] += 1
                    for post in posts:
                        key = post["mid"] or (
                            f'{post["author"]}|{post["time"]}|{post["text"][:50]}'
                        )
                        if key in STATE["seen"]:
                            continue
                        STATE["seen"].add(key)
                        STATE["rows"].append(post)
                        new_count += 1
                    STATE["message"] = (
                        f"第 {day_index}/{len(days)} 天，第 {page}/{max_pages} 页："
                        f"新增 {new_count} 条"
                    )

                # 没有结果、没有下一页，或已到页码列表中的最后一页，就结束当天翻页
                if not posts or not has_next_page(selector):
                    break
                if total_pages and page >= total_pages:
                    break

        with LOCK:
            STATE["done"] = True
            STATE["running"] = False
            STATE["finished_at"] = time.time()
            STATE["message"] = f"采集完成，共 {len(STATE['rows'])} 条"

    except StopCrawl:
        with LOCK:
            STATE["done"] = True
            STATE["running"] = False
            STATE["stopped"] = True
            STATE["finished_at"] = time.time()
            STATE["message"] = f"已停止，共采集 {len(STATE['rows'])} 条"

    except Exception as exc:  # 把错误显示到页面上，而不是只打印在控制台
        with LOCK:
            STATE["done"] = True
            STATE["running"] = False
            STATE["error"] = str(exc)
            STATE["finished_at"] = time.time()
            STATE["message"] = "采集失败"


# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------
@app.get("/")
def index():
    today = date.today()
    return render_template(
        "index.html",
        default_start=(today - timedelta(days=2)).isoformat(),
        default_end=today.isoformat(),
        today=today.isoformat(),
    )


@app.post("/api/start")
def start():
    payload = request.get_json(silent=True) or {}

    keyword = str(payload.get("keyword", "")).strip()
    start_text = str(payload.get("start_date", "")).strip()
    end_text = str(payload.get("end_date", "")).strip()
    cookie = str(payload.get("cookie", "")).strip()
    max_pages_raw = payload.get("max_pages", 5)

    errors: list[str] = []
    if not keyword:
        errors.append("请填写关键词")
    elif len(keyword) > 60:
        errors.append("关键词不能超过 60 个字符")

    try:
        start_date = datetime.strptime(start_text, "%Y-%m-%d").date()
        end_date = datetime.strptime(end_text, "%Y-%m-%d").date()
    except ValueError:
        errors.append("日期格式不正确")
        start_date = end_date = date.today()

    if start_date > end_date:
        errors.append("开始日期不能晚于结束日期")
    if end_date > date.today():
        errors.append("结束日期不能晚于今天")
    if (end_date - start_date).days + 1 > MAX_DAYS:
        errors.append(f"时间范围最多 {MAX_DAYS} 天")

    try:
        max_pages = int(max_pages_raw)
    except (TypeError, ValueError):
        max_pages = 0
    if not 1 <= max_pages <= MAX_PAGES_LIMIT:
        errors.append(f"每天页数应在 1–{MAX_PAGES_LIMIT} 之间")

    if cookie.lower().startswith("cookie:"):
        cookie = cookie[len("cookie:"):].strip()
    cookie = cookie.replace("\r", "").replace("\n", "; ").strip()
    if not cookie:
        errors.append("请粘贴微博 Cookie（登录 weibo.com 后获取）")

    if errors:
        return jsonify(ok=False, errors=errors), 400

    with LOCK:
        if STATE.get("running"):
            return jsonify(ok=False, errors=["已有任务正在运行，请先停止"]), 409
        reset_state(keyword, start_date, end_date, max_pages)
        STATE["running"] = True

    STOP.clear()
    threading.Thread(
        target=crawl_worker,
        args=(keyword, start_date, end_date, cookie, max_pages),
        daemon=True,
    ).start()
    return jsonify(ok=True)


@app.post("/api/stop")
def stop():
    STOP.set()
    with LOCK:
        STATE["message"] = "正在停止…"
    return jsonify(ok=True)


@app.get("/api/status")
def status():
    try:
        since = max(0, int(request.args.get("since", 0)))
    except ValueError:
        since = 0

    with LOCK:
        total = len(STATE.get("rows", []))
        rows = STATE.get("rows", [])[since:] if total else []
        requests_done = STATE.get("requests", 0)
        max_requests = STATE.get("max_requests", 0)
        started_at = STATE.get("started_at")
        finished_at = STATE.get("finished_at")
        done = bool(STATE.get("done"))
        running = bool(STATE.get("running"))

        if started_at:
            elapsed = (finished_at or time.time()) - started_at
        else:
            elapsed = 0.0

        if running and requests_done > 0 and max_requests > 0:
            avg = elapsed / requests_done
            eta = int(avg * max(0, max_requests - requests_done))
        else:
            eta = 0 if done else None

        progress = 1.0 if done else (
            min(0.99, requests_done / max_requests) if max_requests else 0.0
        )

        payload = {
            "ok": True,
            "running": running,
            "done": done,
            "stopped": bool(STATE.get("stopped")),
            "error": STATE.get("error", ""),
            "message": STATE.get("message", ""),
            "keyword": STATE.get("keyword", ""),
            "count": total,
            "next": since + len(rows),
            "rows": rows,
            "requests": requests_done,
            "max_requests": max_requests,
            "max_pages": STATE.get("max_pages", 0),
            "total_days": STATE.get("total_days", 0),
            "current_day": STATE.get("current_day", 0),
            "current_page": STATE.get("current_page", 0),
            "elapsed": int(elapsed),
            "eta": eta,
            "progress": round(progress, 4),
        }
    return jsonify(payload)


@app.get("/api/export")
def export():
    with LOCK:
        rows = list(STATE.get("rows", []))
        keyword = STATE.get("keyword", "weibo")

    if not rows:
        return jsonify(ok=False, error="还没有可导出的数据"), 400

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["发布时间", "作者", "内容", "转发", "评论", "点赞", "链接"])
    for row in rows:
        writer.writerow([
            row.get("time", ""),
            row.get("author", ""),
            row.get("text", ""),
            row.get("reposts", "0"),
            row.get("comments", "0"),
            row.get("likes", "0"),
            row.get("url", ""),
        ])

    data = "\ufeff" + buffer.getvalue()  # BOM 让 Excel 打开不乱码
    filename = f"weibo_{datetime.now():%Y%m%d_%H%M%S}.csv"
    return Response(
        data,
        content_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    print("=" * 56)
    print("  微博关键词爬虫 ")
    print(f"  访问地址：http://127.0.0.1:{PORT}")
    print("  停止服务：在本窗口按 Ctrl+C")
    print("=" * 56)

    if "--no-browser" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{PORT}")).start()

    app.run(host="127.0.0.1", port=PORT, debug=False, threaded=True, use_reloader=False)
