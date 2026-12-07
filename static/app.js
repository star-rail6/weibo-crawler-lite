/* 微博关键词爬虫（极简版）前端逻辑 */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const state = { since: 0, timer: null, running: false };

  const els = {
    form: $("form"),
    keyword: $("keyword"),
    start: $("startDate"),
    end: $("endDate"),
    cookie: $("cookie"),
    maxPages: $("maxPages"),
    startBtn: $("startBtn"),
    stopBtn: $("stopBtn"),
    formMsg: $("formMsg"),
    statusBadge: $("statusBadge"),
    statCount: $("statCount"),
    statPages: $("statPages"),
    statElapsed: $("statElapsed"),
    statEta: $("statEta"),
    bar: $("bar"),
    progressText: $("progressText"),
    stageText: $("stageText"),
    etaHint: $("etaHint"),
    errorBox: $("errorBox"),
    count: $("count"),
    exportBtn: $("exportBtn"),
    rows: $("rows"),
    empty: $("empty"),
    tableWrap: document.querySelector(".table-wrap"),
  };

  /* ------------------------------------------------------------------ */
  /* 初始化                                                              */
  /* ------------------------------------------------------------------ */
  function init() {
    const today = new Date();
    const todayText = toDate(today);
    els.end.max = todayText;
    els.start.max = todayText;
    if (!els.end.value || els.end.value > todayText) els.end.value = todayText;
    if (!els.start.value || els.start.value > todayText) {
      els.start.value = toDate(addDays(today, -2));
    }

    els.form.addEventListener("submit", onStart);
    els.stopBtn.addEventListener("click", onStop);
    els.exportBtn.addEventListener("click", onExport);
    resumeTask();
  }

  /* ------------------------------------------------------------------ */
  /* 开始 / 停止                                                         */
  /* ------------------------------------------------------------------ */
  async function onStart(event) {
    event.preventDefault();

    const payload = {
      keyword: els.keyword.value.trim(),
      start_date: els.start.value,
      end_date: els.end.value,
      cookie: els.cookie.value.trim(),
      max_pages: Number(els.maxPages.value),
    };

    const error = validate(payload);
    if (error) {
      setMessage(error);
      return;
    }

    setMessage("");
    els.startBtn.disabled = true;
    els.startBtn.textContent = "启动中…";

    try {
      const response = await fetch("/api/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        const message = (data.errors && data.errors.join("；")) || data.error || "启动失败";
        throw new Error(message);
      }

      resetUI();
      state.since = 0;
      state.running = true;
      setRunning(true);
      setStatus("running");
      els.stageText.textContent = "任务已启动，正在请求第 1 页…";
      startPolling();
    } catch (err) {
      setMessage(err.message || "启动失败");
      setRunning(false);
    }
  }

  async function onStop() {
    els.stopBtn.disabled = true;
    els.stopBtn.textContent = "停止中…";
    try {
      await fetch("/api/stop", { method: "POST" });
      els.stageText.textContent = "正在停止，请稍候…";
    } catch (err) {
      setMessage("停止请求发送失败，请重试");
      els.stopBtn.disabled = false;
    }
    els.stopBtn.textContent = "停止";
  }

  /* ------------------------------------------------------------------ */
  /* 轮询                                                                */
  /* ------------------------------------------------------------------ */
  function startPolling() {
    if (state.timer) return;
    poll();
    state.timer = setInterval(poll, 1000);
  }

  function stopPolling() {
    if (state.timer) clearInterval(state.timer);
    state.timer = null;
  }

  async function poll() {
    try {
      const response = await fetch(`/api/status?since=${state.since}`, { cache: "no-store" });
      if (!response.ok) return;
      const data = await response.json();
      appendRows(data.rows || []);
      state.since = data.next != null ? data.next : state.since;
      updateUI(data);

      if (data.done) {
        stopPolling();
        state.running = false;
        setRunning(false);
      }
    } catch (err) {
      /* 网络短暂抖动时忽略，下一秒继续 */
    }
  }

  async function resumeTask() {
    try {
      const response = await fetch(`/api/status?since=0`, { cache: "no-store" });
      if (!response.ok) return;
      const data = await response.json();
      if (!data.running && !data.count) return;

      resetUI();
      appendRows(data.rows || []);
      state.since = data.next || 0;
      state.running = !!data.running;
      updateUI(data);
      setRunning(state.running);
      if (state.running) startPolling();
    } catch (err) {
      /* 忽略 */
    }
  }

  /* ------------------------------------------------------------------ */
  /* 渲染                                                                */
  /* ------------------------------------------------------------------ */
  function updateUI(data) {
    els.statCount.textContent = data.count || 0;
    els.statPages.textContent = data.requests || 0;
    els.statElapsed.textContent = fmtClock(data.elapsed || 0);
    els.statEta.textContent = data.done
      ? "—"
      : (data.eta == null ? "--:--" : fmtClock(data.eta));
    els.count.textContent = data.count || 0;

    const progress = data.done ? 1 : (data.progress || 0);
    els.bar.style.width = (progress * 100).toFixed(1) + "%";
    els.progressText.textContent = Math.round(progress * 100) + "%";
    els.stageText.textContent = data.message || "等待开始";
    if (data.max_pages) {
      els.etaHint.textContent = `预计剩余按每天最多 ${data.max_pages} 页粗略估算。`;
    }

    if (data.error) {
      els.errorBox.textContent = data.error;
      els.errorBox.classList.remove("hidden");
    } else {
      els.errorBox.classList.add("hidden");
      els.errorBox.textContent = "";
    }

    els.empty.classList.toggle("hidden", (data.count || 0) > 0 || data.running);
    els.exportBtn.disabled = !(data.count > 0);

    if (data.running) setStatus("running");
    else if (data.done && data.error) setStatus("failed");
    else if (data.done && data.stopped) setStatus("stopped");
    else if (data.done) setStatus("done");
    else setStatus("idle");
  }

  function appendRows(rows) {
    if (!rows.length) return;

    const nearBottom = els.tableWrap
      ? els.tableWrap.scrollTop + els.tableWrap.clientHeight >= els.tableWrap.scrollHeight - 80
      : false;

    const fragment = document.createDocumentFragment();
    for (const row of rows) {
      const tr = document.createElement("tr");

      tr.appendChild(cell(row.time || "—", "cell-time"));
      tr.appendChild(cell(row.author || "—", "cell-author"));

      const textCell = document.createElement("td");
      textCell.className = "cell-text";
      const clip = document.createElement("div");
      clip.className = "clip";
      clip.textContent = row.text || "";
      clip.title = row.text || "";
      textCell.appendChild(clip);
      tr.appendChild(textCell);

      tr.appendChild(cell(row.reposts || "0", "cell-num"));
      tr.appendChild(cell(row.comments || "0", "cell-num"));
      tr.appendChild(cell(row.likes || "0", "cell-num"));

      const linkCell = document.createElement("td");
      linkCell.className = "cell-link";
      if (row.url) {
        const anchor = document.createElement("a");
        anchor.href = row.url;
        anchor.target = "_blank";
        anchor.rel = "noopener noreferrer";
        anchor.textContent = "查看";
        linkCell.appendChild(anchor);
      } else {
        linkCell.textContent = "—";
      }
      tr.appendChild(linkCell);

      fragment.appendChild(tr);
    }

    els.rows.appendChild(fragment);
    if (nearBottom) els.tableWrap.scrollTop = els.tableWrap.scrollHeight;
  }

  function cell(text, className) {
    const td = document.createElement("td");
    td.className = className;
    td.textContent = text;
    return td;
  }

  function setStatus(kind) {
    const map = {
      idle: ["等待开始", "idle"],
      running: ["采集中", "running"],
      done: ["已完成", "done"],
      stopped: ["已停止", "stopped"],
      failed: ["失败", "failed"],
    };
    const [text, cls] = map[kind] || map.idle;
    els.statusBadge.textContent = text;
    els.statusBadge.className = "status " + cls;
  }

  function setRunning(running) {
    els.startBtn.disabled = running;
    els.stopBtn.disabled = !running;
    els.startBtn.textContent = running ? "爬取中…" : "开始爬取";
    [els.keyword, els.start, els.end, els.cookie, els.maxPages]
      .forEach((input) => { input.disabled = running; });
  }

  function resetUI() {
    els.rows.innerHTML = "";
    els.statCount.textContent = "0";
    els.statPages.textContent = "0";
    els.statElapsed.textContent = "00:00";
    els.statEta.textContent = "--:--";
    els.bar.style.width = "0%";
    els.progressText.textContent = "0%";
    els.stageText.textContent = "正在启动…";
    els.count.textContent = "0";
    els.empty.classList.remove("hidden");
    els.exportBtn.disabled = true;
    els.errorBox.classList.add("hidden");
    els.errorBox.textContent = "";
    els.formMsg.textContent = "";
  }

  /* ------------------------------------------------------------------ */
  /* 导出                                                                */
  /* ------------------------------------------------------------------ */
  async function onExport() {
    els.exportBtn.disabled = true;
    try {
      const response = await fetch("/api/export");
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.error || "导出失败");
      }
      const blob = await response.blob();
      const disposition = response.headers.get("Content-Disposition") || "";
      const match = /filename=([^;]+)/i.exec(disposition);
      const filename = match ? match[1].trim() : "weibo_result.csv";

      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      setTimeout(() => URL.revokeObjectURL(url), 3000);
    } catch (err) {
      setMessage(err.message || "导出失败");
    } finally {
      els.exportBtn.disabled = false;
      if (!els.count.textContent || els.count.textContent === "0") {
        els.exportBtn.disabled = true;
      }
    }
  }

  /* ------------------------------------------------------------------ */
  /* 工具                                                                */
  /* ------------------------------------------------------------------ */
  function validate(payload) {
    if (!payload.keyword) return "请填写关键词";
    if (!payload.start_date || !payload.end_date) return "请选择起止日期";
    if (payload.start_date > payload.end_date) return "开始日期不能晚于结束日期";
    const days = Math.round(
      (Date.parse(payload.end_date) - Date.parse(payload.start_date)) / 86400000
    ) + 1;
    if (days > 31) return "时间范围最多 31 天";
    if (!payload.cookie) return "请粘贴微博 Cookie（登录 weibo.com 后在开发者工具中复制）";
    if (!Number.isInteger(payload.max_pages) || payload.max_pages < 1 || payload.max_pages > 20) {
      return "每天页数应在 1–20 之间";
    }
    return "";
  }

  function setMessage(text) {
    els.formMsg.textContent = text || "";
  }

  function fmtClock(seconds) {
    const total = Math.max(0, Math.round(Number(seconds) || 0));
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const secs = total % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return hours > 0
      ? `${hours}:${pad(minutes)}:${pad(secs)}`
      : `${pad(minutes)}:${pad(secs)}`;
  }

  function toDate(date) {
    const pad = (n) => String(n).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  }

  function addDays(date, delta) {
    const copy = new Date(date.getTime());
    copy.setDate(copy.getDate() + delta);
    return copy;
  }

  init();
})();
