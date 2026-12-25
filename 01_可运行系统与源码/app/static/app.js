const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));

let state = { tasks: [], meta: null };

/* Desktop Glass 外壳（本地桌面客户端）以 ?shell=glass 载入：让真实桌面从玻璃后透出来 */
if (new URLSearchParams(location.search).get("shell") === "glass") {
  document.documentElement.dataset.shell = "glass";
  // 外观面板的「玻璃通透度」：0 = 原材质，1 = 最清透（只缩放玻璃本体透明度，不碰窗口合成）
  window.addEventListener("message", (e) => {
    if (e.source !== window.parent) return;
    const data = e.data;
    if (!data || data.type !== "dg-ui-alpha") return;
    const raw = Number(data.value);
    if (!Number.isFinite(raw)) return;
    const t = Math.min(1, Math.max(0, raw));
    document.documentElement.style.setProperty("--ui-alpha", (1 - 0.45 * t).toFixed(3));
  });
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch (_) {}
    throw new Error(detail);
  }
  return res.status === 204 ? null : res.json();
}

function toast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.remove("show"), 2200);
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function renderTables(text) {
  const lines = text.split("\n");
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const isRow = /^\s*\|.*\|\s*$/.test(lines[i]);
    const isSep = i + 1 < lines.length && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1]);
    if (isRow && isSep) {
      const cells = (line) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const head = cells(lines[i]);
      i += 2;
      const body = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) {
        body.push(cells(lines[i]));
        i += 1;
      }
      out.push(
        '<table class="md-table"><thead><tr>' + head.map((h) => `<th>${h}</th>`).join("") +
        "</tr></thead><tbody>" +
        body.map((r) => "<tr>" + r.map((c) => `<td>${c}</td>`).join("") + "</tr>").join("") +
        "</tbody></table>"
      );
      continue;
    }
    out.push(lines[i]);
    i += 1;
  }
  return out.join("\n");
}

function renderMarkdown(text) {
  let s = esc(text);
  // 正文里的 ISO 时刻也按统一格式展示，避免与页面其它时间字段不一致
  s = s.replace(/(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}):\d{2}(?:[+-]\d{2}:\d{2})/g, "$1 $2");
  s = s.replace(/^### (.*)$/gm, "<h4>$1</h4>")
       .replace(/^## (.*)$/gm, "<h3>$1</h3>")
       .replace(/^# (.*)$/gm, "<h2>$1</h2>");
  s = renderTables(s);
  s = s.replace(/^---+$/gm, "<hr/>")
       .replace(/^&gt;\s?(.*)$/gm, "<blockquote>$1</blockquote>")
       .replace(/^- (.*)$/gm, "<li>$1</li>");
  s = s.replace(/(<li>.*<\/li>\n?)+/g, (m) => `<ul>${m}</ul>`);
  s = s.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/(https?:\/\/[^\s<]+)/g, '<a href="$1" target="_blank">$1</a>');
  s = s.replace(/\n/g, "<br/>");
  // 块级元素之间不应残留换行符产生的 <br/>，否则列表与标题会被撑开
  s = s.replace(/<br\/>\s*(?=<\/(?:li|ul|ol|h[2-4]|p|td|th|tr|thead|tbody|blockquote)>)/g, "")
       .replace(/(<\/(?:li|ul|ol|h[2-4]|p|table|blockquote)>)\s*<br\/>/g, "$1")
       .replace(/<br\/>\s*(?=<(?:ul|ol|h[2-4]|li|table|thead|tbody|tr|th|td|blockquote|hr))/g, "");
  return s;
}

function typeLabel(t) { return state.meta?.templates?.[t]?.label || t; }

function sourceCount(raw) {
  try {
    const rows = JSON.parse(raw || "[]");
    return Array.isArray(rows) ? rows.length : 0;
  } catch (_) { return 0; }
}

function statusClass(s) { return ["success", "failed", "queued", "running", "manual"].includes(s) ? s : ""; }

const STATUS_LABELS = { success: "成功", failed: "失败", queued: "排队中", running: "运行中", manual: "人工" };
function statusLabel(s) { return STATUS_LABELS[s] || s || "—"; }

const TRIGGER_LABELS = { schedule: "计划调度", manual: "手动触发", retry: "重试", restart: "重启恢复", recover: "重启恢复", backfill: "回填" };
function triggerLabel(s) { return TRIGGER_LABELS[s] || s || "—"; }

const REPEAT_LABELS = { hourly: "每小时", daily: "每天", weekly: "每周", monthly: "每月", once: "一次性" };
function repeatLabel(s) { return REPEAT_LABELS[s] || s || "—"; }

const LOG_KIND_LABELS = {
  heartbeat: "心跳", dispatch: "派发", delivery: "投递", task: "任务", manual: "手动",
  retry: "重试", failure: "失败", restart: "重启", misfire: "错过", expiry: "到期",
  access_sync: "归档同步", access_sync_failed: "同步失败", record_error: "记录异常",
  heartbeat_simulated: "心跳模拟",
};
function logKindLabel(s) { return LOG_KIND_LABELS[s] || s || "—"; }

function engineLabel(s) {
  if (!s) return "—";
  return s === "local_template" ? "本地模板" : s;
}

const LOG_MESSAGE_LABELS = { "service alive": "服务心跳正常" };
function logMessage(m) { return LOG_MESSAGE_LABELS[m] || m; }

/* 展示用时间：2026-12-07T12:00:00+08:00 → 2026-12-07 12:00 */
function fmtTime(v) {
  if (!v) return "—";
  return String(v).replace("T", " ")
    .replace(/(:\d{2}):\d{2}([+-]\d{2}:\d{2})?$/, "$1")
    .replace(/[+-]\d{2}:\d{2}$/, "");
}

/* 卡片左侧大号时刻始终取「下次执行时间」的时:分；每小时任务到点后会自动变成下一整点。
   没有 next_run_at（已结束/已停用）时回退到任务配置的执行时刻。 */
function nextClock(t) {
  const s = fmtTime(t && t.next_run_at);
  return s !== "—" ? s.slice(-5) : ((t && t.time_of_day) || "—");
}

/* 轻量轮询：只就地更新时刻文本，不重绘卡片，避免打断拖拽与弹窗操作 */
async function refreshTaskClocks() {
  try {
    const data = await api("/api/tasks");
    state.tasks = data.items;
    const byId = new Map(data.items.map((t) => [t.id, t]));
    $$("#taskGrid .task-row[data-id]").forEach((row) => {
      const t = byId.get(row.dataset.id);
      if (!t) return;
      const clock = nextClock(t);
      const num = row.querySelector(".tr-time-num");
      if (num && num.textContent !== clock) {
        num.textContent = clock;
        num.classList.remove("clock-flash");
        void num.offsetWidth;
        num.classList.add("clock-flash");
      }
      const box = row.querySelector(".tr-time");
      if (box) {
        box.setAttribute("aria-label", "下次执行时刻 " + clock);
        box.title = "下次执行 " + fmtTime(t.next_run_at);
      }
      const meta = row.querySelector(".tr-meta-item b");
      if (meta) meta.textContent = fmtTime(t.next_run_at);
    });
  } catch (_) { /* 服务暂不可用时静默，下次轮询再试 */ }
}

/* ---------- 导航 ---------- */
function activateTab(name, remember = true) {
  const wanted = name === "databases" ? "tasks" : name;
  const tab = $$(".tab").find((t) => t.dataset.tab === wanted) || $$(".tab")[0];
  const key = tab.dataset.tab;
  $$(".tab").forEach((t) => t.classList.remove("active"));
  $$(".view").forEach((v) => v.classList.remove("active"));
  tab.classList.add("active");
  $("#view-" + key).classList.add("active");
  setPageChrome(key);
  moveSegPill(true);
  if (remember) history.replaceState(null, "", "#" + key);
  if (key === "tasks") loadTasks();
  if (key === "archive") loadArchive();
  if (key === "records") loadRecords(0);
  if (key === "stats") loadStats();
}

$$(".tab").forEach((tab) => tab.addEventListener("click", () => activateTab(tab.dataset.tab)));
window.addEventListener("hashchange", () => activateTab(location.hash.slice(1), false));

/* ---------- 元数据 ---------- */
async function loadMeta() {
  state.meta = await api("/api/meta");
  const sel = $("#taskType");
  sel.innerHTML = Object.entries(state.meta.templates)
    .map(([k, v]) => `<option value="${k}">${v.label}</option>`).join("");
  const today = new Date().toISOString().slice(0, 10);
  const nextYear = new Date(Date.now() + 365 * 86400000).toISOString().slice(0, 10);
  $$('input[name="start_date"]').forEach((e) => e.value = today);
  $$('input[name="end_date"]').forEach((e) => e.value = nextYear);
  setTemplateDefaults();
}
$("#taskType").addEventListener("change", setTemplateDefaults);
function setTemplateDefaults() {
  const t = state.meta?.templates?.[$("#taskType").value];
  if (!t) return;
  $$('input[name="time_of_day"]').forEach((e) => e.value = t.default_time);
}

/* ---------- 任务 ---------- */
function isWordStudyTask(t) {
  return t && t.type === "english" && t.name === "英语单词";
}
function isWeeklyQuizTask(t) {
  return t && t.type === "english" && t.name === "英语单词周测";
}
function isExchangeTask(t) {
  return t && t.type === "exchange";
}
function isSportsTask(t) {
  return t && t.type === "sports";
}
function isTodoReminderTask(t) {
  return t && t.type === "todo";
}

const TASK_ORDER_KEY = "task_card_order_v1";
function getTaskOrder() {
  try {
    const raw = JSON.parse(localStorage.getItem(TASK_ORDER_KEY) || "[]");
    return Array.isArray(raw) ? raw.filter((x) => typeof x === "string") : [];
  } catch (_) { return []; }
}
function sortTasksForView(items) {
  const order = getTaskOrder();
  const rank = new Map(order.map((id, i) => [id, i]));
  return [...items].sort((a, b) => {
    const ra = rank.has(a.id) ? rank.get(a.id) : Number.MAX_SAFE_INTEGER;
    const rb = rank.has(b.id) ? rank.get(b.id) : Number.MAX_SAFE_INTEGER;
    return ra - rb;
  });
}
function saveTaskOrder(grid) {
  const ids = $$("#taskGrid .task-row[data-id]").map((r) => r.dataset.id);
  try { localStorage.setItem(TASK_ORDER_KEY, JSON.stringify(ids)); } catch (_) {}
}

async function loadTasks() {
  const [data, dbData] = await Promise.all([api("/api/tasks"), api("/api/databases")]);
  state.tasks = data.items;
  const orderedTasks = sortTasksForView(data.items);
  const dbItems = dbData.items || [];
  const dbByTask = new Map(dbItems.map((it) => [it.task_id, it]));
  let bankInfo = null;
  try { bankInfo = await api("/api/wordstudy/banks"); } catch (_) {}
  const selectedBank = bankInfo?.profile?.bank_table || "";

  // 时间账本式排版：左列大号时刻，中列任务与状态，右列归档与操作
  $("#taskGrid").innerHTML = data.items.length ? `
    <div class="task-list-head">
      <span>任务 · 调度</span><span>Access 归档库 · 操作</span>
    </div>
    ${orderedTasks.map((t) => {
      const study = isWordStudyTask(t);
      const weekly = isWeeklyQuizTask(t);
      const todo = isTodoReminderTask(t);
      const db = dbByTask.get(t.id) || {};
      const enabled = t.status === "enabled";
      return `
      <div class="task-row ${study || weekly ? "study-card" : ""} ${todo ? "todo-card" : ""}" data-id="${esc(t.id)}" draggable="true" title="按住卡片拖动可调整顺序">
        <div class="tr-head">
          <div class="tr-title">
            <h3>${esc(t.name)}</h3>
            <span class="badge type">${typeLabel(t.type)}</span>
            ${study ? `<span class="badge study">${selectedBank ? "词库：" + esc(selectedBank) : "待选词库"}</span>` : ""}
            ${weekly ? `<span class="badge study">${selectedBank ? "词库：" + esc(selectedBank) : "本周词库"}</span>` : ""}
            ${todo ? `<span class="badge study">微信 · 钉钉 · QQ 只读技能</span>` : ""}
          </div>
          <button class="task-edit" type="button" data-act="edit" data-id="${esc(t.id)}" title="编辑任务" aria-label="编辑任务：${esc(t.name)}"><svg class="ic"><use href="#ic-edit"/></svg></button>
        </div>
        <div class="tr-body">
          <div class="tr-time" aria-label="下次执行时刻 ${esc(nextClock(t))}" title="下次执行 ${esc(fmtTime(t.next_run_at))}">
            <span class="tr-time-num">${esc(nextClock(t))}</span>
            <span class="tr-time-repeat">${esc(repeatLabel(t.repeat_type))}</span>
          </div>
          <div class="tr-meta">
            <span class="tr-state status ${statusClass(t.last_status || "")}"><i aria-hidden="true"></i>${esc(t.last_status ? statusLabel(t.last_status) : "暂无记录")}</span>
            <span class="tr-enabled ${enabled ? "on" : "off"}"><i aria-hidden="true"></i>${enabled ? "运行中" : esc(t.status || "已停用")}</span>
            <span class="tr-meta-item"><em>下次执行</em><b>${esc(fmtTime(t.next_run_at))}</b></span>
          </div>
        </div>
        <div class="tr-side">
          <div class="tr-db">
            <span class="db-state ${db.exists ? "ok" : "none"}">${db.exists ? "已生成" : "未生成"}</span>
            <code title="${esc(db.filename || "")}">${esc(db.filename || "—")}</code>
          </div>
          <div class="tr-actions">
            <button class="btn small key" data-act="run" data-id="${t.id}">立即执行</button>
            <button class="btn small ${db.exists ? "" : "key"}" data-build="${esc(t.id)}">${db.exists ? "重新生成" : "生成"}</button>
            <button class="btn small" data-view="${esc(t.id)}" ${db.exists ? "" : "disabled"}>获取详情</button>
            <button class="btn small danger" data-act="delete" data-id="${t.id}">删除</button>
            ${weekly ? `<button class="btn small" data-act="run" data-id="${t.id}">开始周测</button>` : ""}
            ${todo ? `<button class="btn small" data-act="open-todo" data-id="${t.id}">待办清单</button>` : ""}
          </div>
        </div>
      </div>`;
    }).join("")}
  ` : `<div class="empty">还没有任务，点击“新建任务”开始配置。</div>`;

  const dir = dbData.dir || "";
  const dn = $("#dbDirNote");
  if (dn) dn.textContent = "Access 归档库目录：" + (dir || "—");
  const meta = $("#taskMeta");
  if (meta) {
    const on = data.items.filter((t) => t.status === "enabled").length;
    const ready = dbItems.filter((i) => i.exists).length;
    meta.textContent = `共 ${data.items.length} 个任务 · ${on} 个启用 · ${ready}/${dbItems.length} 个归档库已生成`;
  }
  $$("#taskGrid [data-act]").forEach((btn) => btn.addEventListener("click", () => taskAction(btn.dataset.act, btn.dataset.id, btn)));
  $$("#taskGrid [data-build]").forEach((b) => b.addEventListener("click", () => buildDatabase(b.dataset.build)));
  $$("#taskGrid [data-view]").forEach((b) => b.addEventListener("click", () => viewDatabase(b.dataset.view)));
}

let draggedTaskRow = null;
function clearTaskDragHints() {
  $$("#taskGrid .task-row").forEach((r) => r.classList.remove("dragging", "drag-over-top", "drag-over-bottom"));
}
(function initTaskDragSort() {
  const grid = $("#taskGrid");
  if (!grid) return;
  grid.addEventListener("pointerdown", (e) => {
    const row = e.target.closest(".task-row");
    if (!row || !grid.contains(row)) return;
    row.draggable = !e.target.closest("button, a, input, select, textarea");
  });
  grid.addEventListener("dragstart", (e) => {
    const row = e.target.closest(".task-row");
    if (!row || !grid.contains(row) || !row.draggable) { e.preventDefault(); return; }
    draggedTaskRow = row;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", row.dataset.id);
    requestAnimationFrame(() => row.classList.add("dragging"));
  });
  grid.addEventListener("dragover", (e) => {
    if (!draggedTaskRow) return;
    const target = e.target.closest(".task-row");
    if (!target || target === draggedTaskRow) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    const rect = target.getBoundingClientRect();
    const after = e.clientY > rect.top + rect.height / 2;
    $$("#taskGrid .task-row").forEach((r) => r.classList.remove("drag-over-top", "drag-over-bottom"));
    target.classList.add(after ? "drag-over-bottom" : "drag-over-top");
  });
  grid.addEventListener("drop", (e) => {
    if (!draggedTaskRow) return;
    const target = e.target.closest(".task-row");
    if (target && target !== draggedTaskRow) {
      e.preventDefault();
      const rect = target.getBoundingClientRect();
      const after = e.clientY > rect.top + rect.height / 2;
      target.parentNode.insertBefore(draggedTaskRow, after ? target.nextSibling : target);
      saveTaskOrder(grid);
      toast("任务顺序已保存");
    }
    clearTaskDragHints();
    draggedTaskRow = null;
  });
  grid.addEventListener("dragend", () => {
    clearTaskDragHints();
    draggedTaskRow = null;
  });
})();

async function taskAction(act, id, anchor) {
  try {
    const task = state.tasks.find((t) => t.id === id);
    if (act === "edit") return openTaskModal(task);
    if (act === "open-todo") {
      if (anchor) launchDroplet(anchor);
      return openTodoReminder(task, anchor, { run: false });
    }
    if (act === "delete") {
      if (!confirm("删除后停止后续触发，但保留历史结果。确认删除？")) return;
      await api(`/api/tasks/${id}`, { method: "DELETE" });
    } else if (act === "run") {
      if (isWordStudyTask(task)) {
        if (anchor) launchDroplet(anchor);
        return openWordPractice(task, anchor);
      }
      if (isWeeklyQuizTask(task)) {
        if (anchor) launchDroplet(anchor);
        return openWeeklyQuiz(task, anchor);
      }
      if (isExchangeTask(task)) {
        if (anchor) launchDroplet(anchor);
        return openExchangeModal(task, anchor);
      }
      if (isSportsTask(task)) {
        if (anchor) launchDroplet(anchor);
        return openSportsModal(task, anchor);
      }
      if (anchor) launchDroplet(anchor);
      return openTaskRunModal(task, anchor);
    } else {
      await api(`/api/tasks/${id}/status?status=${act}`, { method: "POST" });
    }
    loadTasks();
  } catch (e) { toast(e.message); }
}

const EXCHANGE_CURRENCIES = [
  ["USD", "美元"], ["EUR", "欧元"], ["JPY", "日元"], ["GBP", "英镑"], ["HKD", "港元"],
  ["AUD", "澳元"], ["CAD", "加元"], ["CHF", "瑞士法郎"], ["SGD", "新加坡元"], ["KRW", "韩元"],
  ["NZD", "新西兰元"], ["SEK", "瑞典克朗"], ["NOK", "挪威克朗"], ["DKK", "丹麦克朗"],
  ["PLN", "波兰兹罗提"], ["CZK", "捷克克朗"], ["HUF", "匈牙利福林"], ["TRY", "土耳其里拉"],
  ["BRL", "巴西雷亚尔"], ["MXN", "墨西哥比索"], ["ZAR", "南非兰特"], ["INR", "印度卢比"],
  ["IDR", "印尼盾"], ["MYR", "马来西亚林吉特"], ["PHP", "菲律宾比索"], ["THB", "泰铢"],
  ["ILS", "以色列新谢克尔"], ["ISK", "冰岛克朗"], ["RON", "罗马尼亚列伊"],
];
const EXCHANGE_COMMON = ["USD", "EUR", "JPY", "GBP", "HKD", "AUD", "CAD", "CHF", "SGD", "KRW"];
let exchangeState = { task: null, selected: [], showAll: false, anchor: null };

function closeExchangeModal() {
  $("#exchangeModal").classList.remove("show");
  const card = $("#exchangeModalCard");
  if (card) card.classList.remove("in-place");
}
$("#closeExchangeModal").addEventListener("click", closeExchangeModal);
$("#exchangeModal").addEventListener("click", (e) => { if (e.target.id === "exchangeModal") closeExchangeModal(); });

function renderExchangeModal() {
  const list = exchangeState.showAll ? EXCHANGE_CURRENCIES : EXCHANGE_CURRENCIES.filter(([code]) => EXCHANGE_COMMON.includes(code));
  const selected = exchangeState.selected;
  $("#exchangeModalBody").innerHTML = `
    <div class="exchange-base">
      <span class="badge type">基准货币</span>
      <b>人民币 CNY</b>
      <span class="base-lock">固定不可变</span>
    </div>
    <div class="exchange-head-row">
      <span>目标币种（可多选切换，已选 ${selected.length} 个）</span>
      <button class="btn small ghost" id="exToggleMore">${exchangeState.showAll ? "收起更多" : "显示更多"}</button>
    </div>
    <div class="exchange-grid">
      ${list.map(([code, name]) => `
        <button type="button" class="exchange-chip ${selected.includes(code) ? "selected" : ""}" data-currency="${code}">
          <span><span class="code">${code}</span> · ${name}</span>
          <span class="check">${selected.includes(code) ? "✓" : ""}</span>
        </button>`).join("")}
    </div>
    <div class="run-actions">
      <button class="btn small" id="exSaveOnly">仅保存选择</button>
      <button class="btn small primary" id="exSaveRun">保存并立即执行</button>
    </div>`;
  $$("#exchangeModalBody [data-currency]").forEach((chip) => chip.addEventListener("click", () => {
    const code = chip.dataset.currency;
    if (code === "CNY") { toast("人民币 CNY 为固定基准，不可切换"); return; }
    const idx = exchangeState.selected.indexOf(code);
    if (idx >= 0) exchangeState.selected.splice(idx, 1);
    else exchangeState.selected.push(code);
    renderExchangeModal();
  }));
  $("#exToggleMore").addEventListener("click", () => {
    exchangeState.showAll = !exchangeState.showAll;
    renderExchangeModal();
  });
  $("#exSaveOnly").addEventListener("click", () => saveExchangeSelection(false));
  $("#exSaveRun").addEventListener("click", () => saveExchangeSelection(true));
}

async function saveExchangeSelection(shouldRun) {
  const task = exchangeState.task;
  if (!task) return;
  if (!exchangeState.selected.length) { toast("至少选择一个目标币种"); return; }
  const cfg = Object.assign({}, task.source_config || {}, {
    source: "https://api.frankfurter.dev/v1/latest",
    base: "CNY",
    symbols: [...exchangeState.selected],
  });
  try {
    const updated = await api(`/api/tasks/${encodeURIComponent(task.id)}`, {
      method: "PUT",
      body: JSON.stringify({ source_config: cfg }),
    });
    closeExchangeModal();
    toast("目标币种已保存（基准 CNY 固定）");
    loadTasks().catch(() => {});
    if (shouldRun) {
      if (exchangeState.anchor) launchDroplet(exchangeState.anchor);
      return openTaskRunModal(updated, exchangeState.anchor);
    }
  } catch (e) { toast("保存失败：" + e.message); }
}

function openExchangeModal(task, anchor) {
  exchangeState.task = task;
  exchangeState.anchor = anchor || null;
  exchangeState.showAll = false;
  const cfg = task.source_config || {};
  const symbols = Array.isArray(cfg.symbols)
    ? cfg.symbols.filter((c) => c && c !== "CNY")
    : ["USD", "EUR", "JPY", "GBP", "HKD"];
  exchangeState.selected = symbols.length ? [...symbols] : ["USD", "EUR", "JPY", "GBP", "HKD"];
  renderExchangeModal();
  revealSheet("exchangeModal", "exchangeModalCard", anchor, $("#exchangeModalBody"));
}

const SPORTS_LEAGUES = [
  ["eng.1", "英超", "英格兰足球超级联赛"],
  ["esp.1", "西甲", "西班牙足球甲级联赛"],
  ["nba", "NBA", "美国职业篮球联赛"],
  ["chn.1", "中超", "中国足球协会超级联赛"],
];
let sportsState = { task: null, selected: [], anchor: null };

function closeSportsModal() {
  $("#sportsModal").classList.remove("show");
  const card = $("#sportsModalCard");
  if (card) card.classList.remove("in-place");
}
$("#closeSportsModal").addEventListener("click", closeSportsModal);
$("#sportsModal").addEventListener("click", (e) => { if (e.target.id === "sportsModal") closeSportsModal(); });

function renderSportsModal() {
  const selected = sportsState.selected;
  $("#sportsModalBody").innerHTML = `
    <div class="exchange-base">
      <span class="badge type">数据源</span>
      <b>ESPN 公开 Scoreboard</b>
      <span class="base-lock">真实赛程与比分</span>
    </div>
    <div class="exchange-head-row">
      <span>查询联赛（可多选切换，已选 ${selected.length} 个）</span>
    </div>
    <div class="exchange-grid">
      ${SPORTS_LEAGUES.map(([code, name, full]) => `
        <button type="button" class="exchange-chip ${selected.includes(code) ? "selected" : ""}" data-league="${code}">
          <span><span class="code">${name}</span> · ${full}</span>
          <span class="check">${selected.includes(code) ? "✓" : ""}</span>
        </button>`).join("")}
    </div>
    <div class="run-actions">
      <button class="btn small" id="spSaveOnly">仅保存选择</button>
      <button class="btn small primary" id="spSaveRun">保存并立即执行</button>
    </div>`;
  $$("#sportsModalBody [data-league]").forEach((chip) => chip.addEventListener("click", () => {
    const code = chip.dataset.league;
    const idx = sportsState.selected.indexOf(code);
    if (idx >= 0) sportsState.selected.splice(idx, 1);
    else sportsState.selected.push(code);
    renderSportsModal();
  }));
  $("#spSaveOnly").addEventListener("click", () => saveSportsSelection(false));
  $("#spSaveRun").addEventListener("click", () => saveSportsSelection(true));
}

async function saveSportsSelection(shouldRun) {
  const task = sportsState.task;
  if (!task) return;
  if (!sportsState.selected.length) { toast("至少选择一个联赛"); return; }
  const cfg = Object.assign({}, task.source_config || {}, {
    source: "https://site.api.espn.com/apis/site/v2/sports",
    leagues: SPORTS_LEAGUES.filter(([code]) => sportsState.selected.includes(code)).map(([code]) => code),
  });
  try {
    const updated = await api(`/api/tasks/${encodeURIComponent(task.id)}`, {
      method: "PUT",
      body: JSON.stringify({ source_config: cfg }),
    });
    closeSportsModal();
    toast("查询联赛已保存");
    loadTasks().catch(() => {});
    if (shouldRun) {
      if (sportsState.anchor) launchDroplet(sportsState.anchor);
      return openTaskRunModal(updated, sportsState.anchor);
    }
  } catch (e) { toast("保存失败：" + e.message); }
}

function openSportsModal(task, anchor) {
  sportsState.task = task;
  sportsState.anchor = anchor || null;
  const cfg = task.source_config || {};
  const valid = SPORTS_LEAGUES.map(([code]) => code);
  const leagues = Array.isArray(cfg.leagues)
    ? cfg.leagues.filter((c) => valid.includes(c))
    : valid;
  sportsState.selected = leagues.length ? [...leagues] : [...valid];
  renderSportsModal();
  revealSheet("sportsModal", "sportsModalCard", anchor, $("#sportsModalBody"));
}

/* ---------- 每日待办提醒：只读技能采集结果 + 可勾选持久化待办界面 ---------- */
const TODO_CHANNEL_STATUS = { ok: "已读取", blocked: "未接入/待授权", stale: "导出已过期", error: "读取失败" };
const TODO_KIND_LABELS = { todo: "待办", deadline: "截止提醒", homework: "作业", notice: "通知", other: "消息" };
let todoState = { task: null, anchor: null, board: null, filter: "all", running: false, updating: "", error: "", loading: false };
let todoPoll = null;

function closeTodoModal() {
  $("#todoModal")?.classList.remove("show");
  const card = $("#todoModalCard");
  if (card) card.classList.remove("in-place");
}
$("#closeTodoModal").addEventListener("click", closeTodoModal);
$("#todoModal").addEventListener("click", (e) => { if (e.target.id === "todoModal") closeTodoModal(); });
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && $("#todoModal").classList.contains("show")) closeTodoModal();
});

async function openTodoReminder(task, anchor, options = {}) {
  if (todoPoll) { clearTimeout(todoPoll); todoPoll = null; }
  todoState = { task, anchor, board: null, filter: "all", running: false, updating: "", error: "", loading: true };
  $("#todoModalTitle").textContent = "每日待办提醒";
  $("#todoModalSubtitle").textContent = "微信 · 钉钉 · QQ 只读总结，整理今天需要完成的事情";
  $("#todoModalBody").innerHTML = `<div class="run-status-card"><span class="run-spinner"></span><b>正在读取待办清单…</b></div>`;
  revealSheet("todoModal", "todoModalCard", anchor, $("#todoModalBody"));
  try {
    await loadTodoBoard();
  } catch (e) {
    todoState.loading = false;
    todoState.error = e.message || String(e);
    renderTodoModal();
    return;
  }
  if (options.run) await runTodoScan();
}

async function loadTodoBoard() {
  if (!todoState.task) return;
  todoState.board = await api(`/api/todo/board?task_id=${encodeURIComponent(todoState.task.id)}`);
  todoState.error = "";
  todoState.loading = false;
  renderTodoModal();
}

async function runTodoScan() {
  if (!todoState.task || todoState.running) return;
  if (todoPoll) { clearTimeout(todoPoll); todoPoll = null; }
  todoState.running = true;
  todoState.error = "";
  renderTodoModal();
  let started;
  try {
    started = await api(`/api/tasks/${encodeURIComponent(todoState.task.id)}/run`, { method: "POST" });
  } catch (e) {
    todoState.running = false;
    todoState.error = `提交采集失败：${e.message || e}`;
    renderTodoModal();
    return;
  }
  let attempts = 0;
  const poll = async () => {
    try {
      const list = await api(`/api/executions?task_id=${encodeURIComponent(todoState.task.id)}&limit=30`);
      const cur = list.items.find((it) => it.id === started.id) || started;
      if (cur.status === "success") {
        todoState.running = false;
        await loadTodoBoard();
        loadTasks().catch(() => {});
        toast("待办采集已完成");
        return;
      }
      if (cur.status === "failed") {
        todoState.running = false;
        todoState.error = cur.error || "执行失败";
        await loadTodoBoard();
        loadTasks().catch(() => {});
        return;
      }
      if (attempts++ < 130) todoPoll = setTimeout(poll, 600);
      else { todoState.running = false; todoState.error = "等待采集结果超时，可稍后点击「刷新状态」。"; renderTodoModal(); }
    } catch (e) {
      if (attempts++ < 130) todoPoll = setTimeout(poll, 800);
      else { todoState.running = false; todoState.error = `读取执行状态失败：${e.message || e}`; renderTodoModal(); }
    }
  };
  poll();
}

function renderTodoModal() {
  const body = $("#todoModalBody");
  if (!body) return;
  const b = todoState.board;
  if (!b) {
    body.innerHTML = todoState.error
      ? `<div class="todo-scan-banner failed">${esc(todoState.error)}</div>`
      : `<div class="run-status-card"><span class="run-spinner"></span><b>正在读取待办清单…</b></div>`;
    return;
  }
  const items = b.items || [];
  const channels = b.channels || [];
  const pending = items.filter((it) => it.status === "pending");
  const done = items.filter((it) => it.status === "done");
  const progress = items.length ? Math.round((done.length / items.length) * 100) : 0;
  const filter = todoState.filter;
  const visible = filter === "all" ? items : items.filter((it) => it.app === filter);
  const activeChannel = filter === "all" ? null : channels.find((ch) => ch.app === filter);
  const statusText = (st) => TODO_CHANNEL_STATUS[st] || st || "未知";
  const scannedAt = b.scanned_at ? fmtTime(b.scanned_at) : "";
  let subtitle = "微信 · 钉钉 · QQ 只读总结，整理今天需要完成的事情";
  if (!b.latest_execution) subtitle = "尚未采集 · 只读技能结果将在这里变成可勾选的待办清单";
  else if (b.reminder_date || scannedAt) subtitle = `提醒日期 ${b.reminder_date || "—"} · 技能导出 ${scannedAt || "时间未知"} · 只读，不发送/不确认/不下载`;
  $("#todoModalSubtitle").textContent = subtitle;

  const channelCards = channels.map((ch) => {
    const st = ch.status || "blocked";
    const left = items.filter((it) => it.app === ch.app && it.status === "pending").length;
    let detail = ch.reason || "";
    if (st === "ok") detail = `${ch.count ?? left} 条待办${ch.scope ? " · " + ch.scope : ""}${ch.account && ch.account !== "未核实" ? " · 账号 " + ch.account : ""}`;
    return `<div class="todo-channel">
      <span class="ch-dot ${esc(st)}" aria-hidden="true"></span>
      <div class="todo-channel-copy"><b>${esc(ch.label || ch.app)} · ${esc(statusText(st))}</b><span>${esc(detail || "暂无说明")}</span></div>
    </div>`;
  }).join("");

  const filterButtons = [`<button type="button" class="todo-filter ${filter === "all" ? "active" : ""}" role="tab" aria-selected="${filter === "all"}" data-todo-filter="all">全部 <i>${pending.length}</i></button>`]
    .concat(channels.map((ch) => {
      const count = items.filter((it) => it.app === ch.app && it.status === "pending").length;
      return `<button type="button" class="todo-filter ${filter === ch.app ? "active" : ""}" role="tab" aria-selected="${filter === ch.app}" data-todo-filter="${esc(ch.app)}"><span class="ch-dot ${esc(ch.status || "blocked")}" aria-hidden="true"></span>${esc(ch.label || ch.app)} <i>${count}</i></button>`;
    })).join("");

  const rows = visible.map((it) => {
    const checked = it.status === "done";
    const busy = todoState.updating === it.id;
    const kind = it.kind || "todo";
    return `<article class="todo-item ${checked ? "done" : ""}" data-todo-id="${esc(it.id)}">
      <button type="button" class="todo-check" role="checkbox" aria-checked="${checked}" aria-label="${checked ? "取消完成" : "标记完成"}：${esc(it.content)}" data-todo-toggle="${esc(it.id)}" ${busy ? "disabled" : ""}>${checked ? "✓" : ""}</button>
      <div class="todo-item-main">
        <div class="todo-item-head">
          <span class="todo-pill ${esc(it.app)}">${esc(it.app_label || it.app)}</span>
          <span class="todo-pill kind">${esc(TODO_KIND_LABELS[kind] || kind)}</span>
          ${it.is_current_scan === false ? `<span class="todo-pill carry">往期遗留</span>` : `<span class="todo-pill newitem">本次采集</span>`}
          ${checked ? `<span class="todo-pill">已完成</span>` : ""}
        </div>
        <div class="todo-item-text">${esc(it.content)}</div>
        <div class="todo-item-meta">
          <span class="due-hot">截止 <b>${esc(it.due || "未提供")}</b></span>
          ${it.sender ? `<span>发送者 <b>${esc(it.sender)}</b></span>` : ""}
          ${it.message_timestamp ? `<span>消息时间 <b>${esc(fmtTime(it.message_timestamp))}</b></span>` : ""}
          ${it.scope ? `<span>范围 <b>${esc(it.scope)}</b></span>` : ""}
        </div>
      </div>
    </article>`;
  }).join("");

  const warnings = b.warnings || [];
  const notice = warnings.length ? `<div class="todo-notice"><strong>采集说明与边界</strong><ul>${warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul></div>` : "";
  let empty = "";
  if (!visible.length) {
    if (filter !== "all" && activeChannel && activeChannel.status !== "ok") {
      empty = `<div class="todo-empty"><strong>${esc(activeChannel.label || filter)} 本次不可用</strong>${esc(activeChannel.reason || "该通道未接入或导出已过期")}</div>`;
    } else if (!b.latest_execution) {
      empty = `<div class="todo-empty"><strong>还没有待办采集记录</strong>点击下方「立即采集」，由只读技能导出结果生成待办清单。</div>`;
    } else if (pending.length === 0 && done.length > 0) {
      empty = `<div class="todo-empty"><strong>本次清单已全部完成</strong>可以重新采集，或等待下一个定时周期。</div>`;
    } else {
      empty = `<div class="todo-empty"><strong>本次没有可展示的待办</strong>上方通道状态与采集说明是本次执行的真实结果。</div>`;
    }
  }
  const runningBanner = todoState.running
    ? `<div class="todo-scan-banner" role="status" aria-live="polite"><span class="run-spinner"></span><b>正在通过只读技能导出采集三端待办，完成后清单会自动刷新…</b></div>` : "";
  const errorBanner = todoState.error ? `<div class="todo-scan-banner failed" role="alert">${esc(todoState.error)}</div>` : "";
  const latest = b.latest_execution;

  body.innerHTML = `
    <div class="todo-hero">
      <div class="todo-hero-icon" aria-hidden="true">✓</div>
      <div class="todo-hero-copy">
        <strong>${b.latest_execution ? "今日待办清单" : "等待采集"}</strong>
        <p>${b.latest_execution ? `技能：${esc(b.skill || "wechat-conversation-review")} · 本次执行 ${esc(fmtTime(latest.scheduled_at))} · 界面可勾选完成，状态实时持久化` : "只读查看 QQ、微信、钉钉，不发送消息、不点业务按钮。"}</p>
      </div>
      <div class="todo-stats" aria-label="待办统计">
        <div class="todo-stat pending"><b>${pending.length}</b><span>待处理</span></div>
        <div class="todo-stat done"><b>${done.length}</b><span>已完成</span></div>
        <div class="todo-stat"><b>${items.length}</b><span>全部</span></div>
      </div>
    </div>
    ${runningBanner}${errorBanner}
    ${channels.length ? `<div class="todo-channels">${channelCards}</div>` : ""}
    ${items.length ? `<div class="todo-progress"><span>完成进度 ${done.length}/${items.length}</span><div class="todo-progress-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${progress}"><i style="width:${progress}%"></i></div><b>${progress}%</b></div>` : ""}
    <div class="todo-filters" role="tablist" aria-label="按来源筛选">${filterButtons}</div>
    ${notice}
    ${rows ? `<div class="todo-list">${rows}</div>` : empty}
    <div class="todo-foot">
      <span class="todo-foot-note">勾选状态保存到项目数据库；同一条聊天消息下次再被采集时不会丢失已完成标记。</span>
      <button type="button" class="btn small" id="todoRefreshBtn" ${todoState.running ? "disabled" : ""}>刷新状态</button>
      ${latest ? `<button type="button" class="btn small ghost" id="todoRecordBtn">查看执行记录</button>` : ""}
      <button type="button" class="btn small ghost" id="todoDbBtn">查看归档内容</button>
      <button type="button" class="btn small primary" id="todoRunBtn" ${todoState.running ? "disabled" : ""}>${todoState.running ? "正在采集…" : "立即采集"}</button>
    </div>`;

  $$("#todoModalBody [data-todo-filter]").forEach((btn) => btn.addEventListener("click", () => {
    todoState.filter = btn.dataset.todoFilter || "all";
    renderTodoModal();
  }));
  $$("#todoModalBody [data-todo-toggle]").forEach((btn) => btn.addEventListener("click", () => toggleTodoItem(btn.dataset.todoToggle)));
  $("#todoRunBtn")?.addEventListener("click", runTodoScan);
  $("#todoRefreshBtn")?.addEventListener("click", async () => {
    try { await loadTodoBoard(); toast("待办状态已刷新"); } catch (e) { toast(e.message || String(e)); }
  });
  $("#todoRecordBtn")?.addEventListener("click", () => {
    if (!latest) return;
    closeTodoModal();
    openRecordDetail(latest.id, todoState.anchor);
  });
  $("#todoDbBtn")?.addEventListener("click", () => {
    const task = todoState.task;
    closeTodoModal();
    if (task) viewDatabase(task.id);
  });
}

async function toggleTodoItem(todoId) {
  const board = todoState.board;
  if (!board || todoState.updating) return;
  const item = (board.items || []).find((it) => it.id === todoId);
  if (!item) return;
  const nextDone = item.status !== "done";
  todoState.updating = todoId;
  renderTodoModal();
  try {
    const updated = await api(`/api/todo/items/${encodeURIComponent(todoId)}`, { method: "PATCH", body: JSON.stringify({ done: nextDone }) });
    Object.assign(item, updated);
    todoState.updating = "";
    renderTodoModal();
    toast(nextDone ? "已标记完成" : "已恢复为待处理");
  } catch (e) {
    todoState.updating = "";
    renderTodoModal();
    toast(`更新失败：${e.message || e}`);
  }
}

let runModalPoll = null;
function closeTaskRunModal() {
  if (runModalPoll) { clearTimeout(runModalPoll); runModalPoll = null; }
  $("#runModal").classList.remove("show");
  const card = $("#runModalCard");
  if (card) card.classList.remove("in-place");
}
$("#closeRunModal").addEventListener("click", closeTaskRunModal);
$("#runModal").addEventListener("click", (e) => { if (e.target.id === "runModal") closeTaskRunModal(); });
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && $("#runModal").classList.contains("show")) closeTaskRunModal();
});

function renderTaskRunModal(ex, task, record, anchor, timeout = false) {
  const st = timeout ? "timeout" : (ex?.status || "queued");
  const done = st === "success" || st === "failed" || timeout;
  const label = timeout ? "等待超时" : statusLabel(st);
  const out = record?.output || {};
  $("#runModalBody").innerHTML = `
    <div class="run-status-card">
      ${done
        ? `<span class="badge ${st === "success" ? "" : "off"}">${esc(label)}</span>`
        : `<span class="run-spinner"></span><b>${esc(label)}</b>`}
      <div class="run-meta">
        <span>执行实例：${esc(ex?.id ? ex.id.slice(-8) : "—")}</span>
        <span>计划时刻：${esc(fmtTime(ex?.scheduled_at))}</span>
        ${ex?.duration_ms != null ? `<span>耗时：${esc(ex.duration_ms)} ms</span>` : ""}
      </div>
    </div>
    <div class="run-steps">
      <span class="run-step done">① 已提交</span>
      <span class="run-step ${st === "queued" ? "" : "done"}">② 调度执行</span>
      <span class="run-step ${done ? "done" : ""}">③ ${done ? esc(label) : "等待结果"}</span>
    </div>
    ${!done ? `<div class="note">任务已加入执行队列，结果与归档内容会自动刷新…</div>` : ""}
    ${timeout ? `<div class="note">等待结果超时，可在「执行记录」或「归档」中稍后查看。</div>` : ""}
    ${record ? `
      ${record.auto_summary || record.summary ? `<h4>自动总结</h4><div class="muted">${esc(record.auto_summary || record.summary)}</div>` : ""}
      ${out.message ? `<h4>对话投递内容</h4><div class="record-msg">${renderMarkdown(out.message)}</div>` : ""}
      <div class="run-meta" style="margin-top:12px">
        <span>来源：${esc(record.source_count ?? 0)}</span>
        <span>结果：${esc(record.result_count ?? 0)}</span>
        ${record.learning_count ? `<span>学习记录：${esc(record.learning_count)}</span>` : ""}
      </div>` : ""}
    ${record?.error_message || ex?.error ? `<h4>错误信息</h4><div class="note">${esc(record?.error_type ? record.error_type + "：" : "")}${esc(record?.error_message || ex.error)}</div>` : ""}
    <div class="run-actions">
      <button class="btn small" id="runAgainBtn">再次执行</button>
      ${record ? `<button class="btn small" id="runDetailBtn">查看执行记录</button>` : ""}
      <button class="btn small primary" id="runDbBtn">查看归档内容</button>
    </div>`;
  $("#runAgainBtn")?.addEventListener("click", () => openTaskRunModal(task, anchor));
  $("#runDetailBtn")?.addEventListener("click", () => {
    closeTaskRunModal();
    openRecordDetail(record.id, anchor);
  });
  $("#runDbBtn")?.addEventListener("click", () => {
    closeTaskRunModal();
    viewDatabase(task.id);
  });
}

async function openTaskRunModal(task, anchor) {
  if (runModalPoll) { clearTimeout(runModalPoll); runModalPoll = null; }
  $("#runModalTitle").textContent = "立即执行 · " + task.name;
  $("#runModalSubtitle").textContent = `${typeLabel(task.type)} · ${repeatLabel(task.repeat_type)} · ${task.time_of_day || ""}`;
  $("#runModalBody").innerHTML = `<div class="run-status-card"><span class="run-spinner"></span><b>正在提交执行请求…</b></div>`;
  revealSheet("runModal", "runModalCard", anchor, $("#runModalBody"));
  let ex;
  try {
    ex = await api(`/api/tasks/${encodeURIComponent(task.id)}/run`, { method: "POST" });
  } catch (e) {
    $("#runModalBody").innerHTML = `<div class="note">提交执行失败：${esc(e.message)}</div>
      <div class="run-actions"><button class="btn small" id="runAgainBtn">重试</button></div>`;
    $("#runAgainBtn")?.addEventListener("click", () => openTaskRunModal(task, anchor));
    return;
  }
  let attempts = 0;
  const poll = async () => {
    if (!$("#runModal").classList.contains("show")) return;
    try {
      const list = await api(`/api/executions?task_id=${encodeURIComponent(task.id)}&limit=200`);
      const cur = list.items.find((it) => it.id === ex.id) || ex;
      const done = cur.status === "success" || cur.status === "failed";
      let record = null;
      if (done) {
        try { record = await api(`/api/records/by-execution/${encodeURIComponent(ex.id)}`); } catch (_) {}
      }
      if (!$("#runModal").classList.contains("show")) return;
      renderTaskRunModal(cur, task, record, anchor);
      if (done) {
        loadTasks().catch(() => {});
        return;
      }
      if (attempts++ < 120) runModalPoll = setTimeout(poll, 500);
      else renderTaskRunModal(cur, task, null, anchor, true);
    } catch (e) {
      if ($("#runModal").classList.contains("show")) {
        renderTaskRunModal(ex, task, null, anchor, true);
      }
    }
  };
  poll();
}

function openTaskModal(task) {
  $("#taskModal").classList.add("show");
  $("#taskModalTitle").textContent = task ? "编辑任务" : "新建任务";
  $("#taskId").value = task?.id || "";
  const f = $("#taskForm");
  f.reset();
  setTemplateDefaults();
  if (task) {
    for (const [k, v] of Object.entries(task)) {
      const el = f.elements[k];
      if (!el) continue;
      el.value = v ?? "";
    }
  }
}
$("#addTaskBtn").addEventListener("click", () => openTaskModal(null));
$("#closeTaskModal").addEventListener("click", () => $("#taskModal").classList.remove("show"));
$("#cancelTask").addEventListener("click", () => $("#taskModal").classList.remove("show"));

$("#taskForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  const payload = {};
  new FormData(f).forEach((v, k) => payload[k] = v);
  payload.month_day = Number(payload.month_day || 1);
  payload.timeout_seconds = Number(payload.timeout_seconds || 30);
  payload.max_retries = Number(payload.max_retries || 2);
  try {
    const id = $("#taskId").value;
    if (id) await api(`/api/tasks/${id}`, { method: "PUT", body: JSON.stringify(payload) });
    else await api("/api/tasks", { method: "POST", body: JSON.stringify(payload) });
    $("#taskModal").classList.remove("show");
    toast("任务已保存");
    loadTasks();
  } catch (err) { toast(err.message); }
});

/* ---------- 归档 ---------- */
async function loadArchive() {
  const params = new URLSearchParams();
  if ($("#filterTask").value) params.set("task_id", $("#filterTask").value);
  if ($("#filterStatus").value) params.set("status", $("#filterStatus").value);
  if ($("#filterFrom").value) params.set("date_from", $("#filterFrom").value);
  if ($("#filterTo").value) params.set("date_to", $("#filterTo").value + "T23:59:59+08:00");
  const data = await api("/api/executions?" + params);
  const taskMap = Object.fromEntries(state.tasks.map((t) => [t.id, t]));
  $("#archiveBody").innerHTML = data.items.length ? data.items.map((ex) => `
    <tr>
      <td>${esc(taskMap[ex.task_id]?.name || ex.task_id)}</td>
      <td>${esc(fmtTime(ex.scheduled_at))}</td>
      <td class="status ${statusClass(ex.status)}">${
        ex.status === "success" && ex.finished_at
          ? `<span class="done-stamp">${esc(statusLabel(ex.status))} · 完成于 ${esc(fmtTime(ex.finished_at).slice(-5))}</span>`
          : esc(statusLabel(ex.status))
      }</td>
      <td>${esc(typeLabel(taskMap[ex.task_id]?.type || ""))}</td>
      <td>${ex.attempt}</td>
      <td>${sourceCount(ex.sources_json)}</td>
      <td>${esc(ex.error || (ex.result_json ? JSON.parse(ex.result_json).summary || "" : ""))}</td>
      <td><button class="btn small" data-ex="${ex.id}">预览</button></td>
    </tr>`).join("") : `<tr><td colspan="8" class="empty">没有符合条件的执行记录</td></tr>`;
  $$("#archiveBody [data-ex]").forEach((btn) => btn.addEventListener("click", () => previewResult(btn.dataset.ex)));
  const am = $("#archiveMeta");
  if (am) am.textContent = `最近 ${data.items.length} 条执行记录`;
  if (!state.tasks.length) state.tasks = (await api("/api/tasks")).items;
  const sel = $("#filterTask");
  sel.innerHTML = `<option value="">全部任务</option>` + state.tasks.map((t) => `<option value="${t.id}">${esc(t.name)}</option>`).join("");
}
$("#filterBtn").addEventListener("click", loadArchive);

async function previewResult(id) {
  const data = await api("/api/results");
  const row = data.items.find((r) => r.execution_id === id);
  const exList = await api("/api/executions?limit=500");
  const ex = exList.items.find((e) => e.id === id);
  $("#resultModalTitle").textContent = ex ? `${fmtTime(ex.scheduled_at)} · ${statusLabel(ex.status)}` : "执行结果";
  const body = $("#resultModalBody");
  if (!row) {
    body.innerHTML = `<div class="note">该执行暂无成功结果。${ex?.error ? "错误：" + esc(ex.error) : ""}</div>`;
  } else {
    body.innerHTML = renderMarkdown("## " + (row.payload.title || "执行结果") + "\n\n" + (row.payload.summary || "")) +
      `<h3>结构化数据</h3><pre>${esc(JSON.stringify(row.payload.data || {}, null, 2))}</pre>` + (row.payload.missing_fields?.length ? `<div class="note">数据不足：${row.payload.missing_fields.map(esc).join("；")}</div>` : "");
  }
  $("#resultModal").classList.add("show");
}
$("#closeResultModal").addEventListener("click", () => $("#resultModal").classList.remove("show"));

/* ---------- 统计 ---------- */
async function loadStats() {
  const s = await api("/api/stats");
  const cards = [
    ["任务总数", s.total_tasks], ["累计调度", s.total_executions], ["成功执行", s.success_executions],
    ["成功率", (s.success_rate * 100).toFixed(1) + "%"], ["归档完整率", (s.archive_completeness * 100).toFixed(1) + "%"],
    ["失败执行", s.failed_executions],
  ];
  $("#statCards").innerHTML = cards.map(([k, v]) => {
    const hero = k === "成功率" ? " hero-ok" : k === "归档完整率" ? " hero-accent" : "";
    const plain = String(v);
    return `<div class="stat-card${hero}"><strong data-value="${esc(plain)}">${esc(plain)}</strong><span>${esc(k)}</span></div>`;
  }).join("");
  $$("#statCards strong").forEach((el) => rollNumber(el, el.dataset.value));
  const sm = $("#statMeta");
  if (sm) sm.textContent = "数据实时读取 /api/stats";
  const logs = await api("/api/logs?limit=40");
  $("#logList").innerHTML = logs.items.map((l) => {
    let stamped = l.created_at;
    if (!stamped) { try { stamped = JSON.parse(l.payload_json || "{}").now || ""; } catch (_) { stamped = ""; } }
    return `<div class="log-row"><time>${esc(fmtTime(stamped))}</time><span class="log-kind">${esc(logKindLabel(l.kind))}</span><span>${esc(logMessage(l.message))}</span></div>`;
  }).join("");
}

/* ---------- 数据库可视化（与任务合并为同一视图） ---------- */
async function loadDatabases() {
  try { await loadTasks(); }
  catch (e) { toast("加载数据库失败：" + e.message); }
}

async function buildDatabase(taskId) {
  try {
    toast("正在生成 Access 库…");
    const r = await api("/api/databases/build", { method: "POST", body: JSON.stringify({ task_id: taskId }) });
    toast("生成完成，共写入 " + (r.built?.[0]?.total_rows ?? 0) + " 行");
    await loadDatabases();
  } catch (e) { toast("生成失败：" + e.message); }
}

async function viewDatabase(taskId, master = false) {
  try {
    const d = await api(master ? "/api/databases/master/view" : "/api/databases/view/" + taskId);
    $("#resultModalTitle").textContent = "数据库 · " + d.task_name;
    $("#resultModalBody").innerHTML = `
      <div class="db-tabs">
        <button class="db-tab active" data-dbtab="business" type="button">内容视图</button>
      </div>
      <div class="db-pane" id="dbPane-business"><div class="empty">加载中…</div></div>`;
    $("#resultModal").classList.add("show");
    if (!master) await loadBusinessView(taskId);
    else $("#dbPane-business").innerHTML = `<div class="empty">总汇总库暂无内容视图</div>`;
  } catch (e) { toast(e.message); }
}

async function loadBusinessView(taskId) {
  try {
    const b = await api("/api/databases/business/" + taskId);
    const pane = $("#dbPane-business");
    if (!b.groups || !b.groups.length || b.groups.every((g) => !g.items.length)) {
      pane.innerHTML = `<div class="empty">暂无内容数据</div>`;
      return;
    }
    pane.innerHTML = b.groups.map((g) => renderBusinessGroup(b.task_type, g)).join("");
    refreshBizFoldButtons(pane);
  } catch (e) {
    $("#dbPane-business").innerHTML = `<div class="muted">加载内容失败：${esc(e.message)}</div>`;
  }
}

function renderBizDetail(detail) {
  const text = String(detail || "");
  if (!text) return "";
  return `<div class="biz-detail is-folded">${esc(text)}</div>
          <button type="button" class="btn small primary biz-fold-btn" data-fold-toggle style="display:none">展开全文</button>`;
}
function refreshBizFoldButtons(root) {
  (root || document).querySelectorAll(".biz-detail.is-folded").forEach((box) => {
    const btn = box.parentElement.querySelector(".biz-fold-btn");
    if (btn) btn.style.display = box.scrollHeight > box.clientHeight + 1 ? "" : "none";
  });
}
document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-fold-toggle]");
  if (!btn) return;
  const box = btn.parentElement.querySelector(".biz-detail");
  if (!box) return;
  const expanded = !box.classList.contains("is-expanded");
  box.classList.toggle("is-expanded", expanded);
  box.classList.toggle("is-folded", !expanded);
  btn.textContent = expanded ? "收起全文" : "展开全文";
});

function renderBusinessGroup(taskType, g) {
  const label = g.label || g.date || "";
  const itemsHtml = g.items.map((it) => {
    const rendered = (() => {
    if (taskType === "history") {
      return `
        <div class="biz-item">
          <div class="biz-item-head">
            <span class="biz-year">${esc(it.year)}</span>
            <span class="biz-title">${esc(it.title)}</span>
            ${it.category ? `<span class="badge type">${esc(it.category)}</span>` : ""}
          </div>
          ${renderBizDetail(it.detail)}
        </div>`;
    }
    if (taskType === "news") {
      return `
        <div class="biz-item">
          <div class="biz-item-head">
            <span class="biz-title">${esc(it.title)}</span>
          </div>
          <div class="biz-meta">${esc(it.publisher || "")} · ${esc(_shortTime(it.published_at))}</div>
        </div>`;
    }
    if (taskType === "weather") {
      const realtime = it.realtime || (it.temperature !== null && it.temperature !== undefined);
      const stamp = String(it.scheduled_time || it.time || "");
      if (realtime) {
        const observed = _shortTime(it.update_time);
        const hasRange = it.temp_max !== null && it.temp_max !== undefined && it.temp_min !== null && it.temp_min !== undefined;
        const range = hasRange ? `最高 ${it.temp_max}℃ ~ 最低 ${it.temp_min}℃` : "";
        const rain = it.rain_text || ((Number(it.precipitation_mm) || 0) > 0 ? "有雨" : "");
        const apparent = it.apparent_temperature !== null && it.apparent_temperature !== undefined
          ? ` · 体感 ${it.apparent_temperature}℃` : "";
        const meta = [
          range,
          rain,
          `观测 ${observed}`,
          `当前 ${it.temperature}℃${apparent}`,
          `湿度 ${it.humidity ?? "—"}%`,
          it.wind || "",
        ].filter(Boolean).join(" · ");
        return `
          <div class="biz-item">
            <div class="biz-item-head">
              ${stamp ? `<span class="biz-year">${esc(stamp)}</span>` : ""}
              <span class="biz-title">${esc(it.city || "")} ${esc(it.condition || "")}</span>
            </div>
            <div class="biz-meta">${esc(meta)}</div>
          </div>`;
      }
      const timeText = stamp || (it.update_time ? String(it.update_time).slice(11, 16) : "");
      const rain = it.rain_text ? ` · ${esc(it.rain_text)}` : "";
      return `
        <div class="biz-item">
          <div class="biz-item-head">
            ${timeText ? `<span class="biz-year">${esc(timeText)}</span>` : ""}
            <span class="biz-title">${esc(it.city || "")} ${esc(it.condition || "")} 最高 ${it.temp_max ?? "—"}℃ ~ 最低 ${it.temp_min ?? "—"}℃</span>
          </div>
          <div class="biz-meta">湿度 ${it.humidity}% · ${esc(it.wind || "")} · 降水 ${it.precipitation_mm}mm${rain}</div>
        </div>`;
    }
    if (taskType === "english") {
      return `
        <div class="biz-item">
          <div class="biz-item-head">
            <span class="biz-title"><b>${esc(it.word)}</b> ${esc(it.meaning || "")}</span>
          </div>
          ${renderBizDetail(it.example)}
        </div>`;
    }
    if (taskType === "homework" || taskType === "todo") {
      return `
        <div class="biz-item">
          <div class="biz-item-head">
            <span class="biz-title">${esc(it.course || it.title || "")}</span>
            ${it.deadline ? `<span class="badge warn">截止 ${esc(it.deadline)}</span>` : ""}
            ${it.category ? `<span class="badge type">${esc(it.category)}</span>` : ""}
          </div>
          ${it.sender ? `<div class="biz-meta">${esc(it.sender)}</div>` : ""}
          ${renderBizDetail(it.detail)}
        </div>`;
    }
    // science / trivia / 默认
    return `
      <div class="biz-item">
        <div class="biz-item-head">
          <span class="biz-title">${esc(it.title || "")}</span>
          ${it.category ? `<span class="badge type">${esc(it.category)}</span>` : ""}
        </div>
        ${renderBizDetail(it.detail)}
      </div>`;
    })();
    return it.stale ? rendered.replace('class="biz-item"', 'class="biz-item is-stale"') : rendered;
  }).join("");

  return `
    <div class="biz-group">
      <div class="biz-date">${esc(label)}</div>
      <div class="biz-items">${itemsHtml}</div>
    </div>`;
}

function _shortTime(v) {
  if (!v) return "";
  const s = String(v);
  return s.replace("T", " ").slice(0, 16);
}

$("#buildAllDbBtn").addEventListener("click", async () => {
  try {
    toast("正在为全部任务生成 Access 库…");
    const r = await api("/api/databases/build", { method: "POST", body: JSON.stringify({}) });
    if (r.ok) toast("全部生成完成：" + r.built.length + " 个任务库");
    else toast("部分失败：" + (r.errors?.length ?? 0) + " 个，请查看日志");
    await loadDatabases();
  } catch (e) { toast("生成失败：" + e.message); }
});

/* ---------- 时钟 ---------- */
function tick() {
  const now = new Date();
  $("#clock").textContent = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" }).format(now);
  $("#clock").title = "Asia/Shanghai";
  const dateEl = $("#clockDate");
  if (dateEl) dateEl.textContent = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", month: "long", day: "numeric", weekday: "long" }).format(now);
}
setInterval(tick, 1000);
tick();

/* ---------- 执行记录：检索 / 详情 / 标注 ---------- */
let recState = { items: [], total: 0, offset: 0, limit: 20, detailId: null };
let currentRecord = null;

function recordQuery(extra = {}) {
  const p = new URLSearchParams();
  const set = (k, v) => { if (v) p.set(k, v); };
  set("q", $("#recQ").value.trim());
  set("status", $("#recStatus").value);
  set("task_id", $("#recTask").value);
  set("tags", $("#recTag").value);
  set("tag_mode", $("#recTagMode").value);
  set("summary_source", $("#recSummarySource").value);
  set("date_from", $("#recFrom").value);
  set("date_to", $("#recTo").value);
  set("sort", $("#recSort").value);
  Object.entries(extra).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== "") p.set(k, v); });
  return p;
}

function refreshRecordExportLinks() {
  const q = recordQuery().toString();
  $("#exportRecordsCsv").href = "/api/records/export?format=csv&" + q;
  $("#exportRecordsJson").href = "/api/records/export?format=json&" + q;
}

async function loadRecordTaskOptions() {
  if (!state.tasks.length) state.tasks = (await api("/api/tasks")).items;
  const cur = $("#recTask").value;
  $("#recTask").innerHTML = `<option value="">全部任务</option>` + state.tasks
    .map((t) => `<option value="${esc(t.id)}">${esc(t.name)}</option>`).join("");
  $("#recTask").value = cur;
}

async function loadRecordTagOptions() {
  const data = await api("/api/records/tags");
  const cur = $("#recTag").value;
  $("#recTag").innerHTML = `<option value="">全部标签</option>` + data.items
    .map((t) => `<option value="${esc(t.name)}">${esc(t.name)}（${t.usage_count}）</option>`).join("");
  $("#recTag").value = cur;
}

async function loadRecordFacets() {
  const f = await api("/api/records/facets");
  $("#recordFacets").innerHTML = f.by_status.map((s) => `
    <button class="facet-chip ${$("#recStatus").value === s.value ? "active" : ""}" data-status="${esc(s.value)}">
      ${esc(statusLabel(s.value))}<strong>${s.count}</strong></button>`).join("")
    + `<span class="facet-note">共 ${f.total} 条 · 人工总结 ${f.annotated} 条 · 有备注 ${f.with_notes} 条</span>`;
  $$(".facet-chip[data-status]").forEach((c) => c.addEventListener("click", () => {
    $("#recStatus").value = c.dataset.status;
    $("#recStatus").dispatchEvent(new Event("change", { bubbles: true }));
    loadRecords(0);
  }));
}

function renderRecordTable() {
  const rows = recState.items;
  $("#recordBody").innerHTML = rows.length ? rows.map((r) => `
    <tr>
      <td>${esc(fmtTime(r.scheduled_at))}</td>
      <td>${esc(r.task_name)}<br/><span class="muted">${esc(r.task_type)} · 第 ${r.attempt} 次</span></td>
      <td class="status ${statusClass(r.status)}">${esc(statusLabel(r.status))}</td>
      <td>${esc(triggerLabel(r.trigger_source))}</td>
      <td>${r.duration_ms ?? "—"}</td>
      <td>${esc((r.summary || "").slice(0, 64))}${(r.summary || "").length > 64 ? "…" : ""}
        ${r.summary_source === "manual" ? '<span class="muted">（人工）</span>' : ""}</td>
      <td>${(r.tags || []).map((t) => `<span class="record-tag">${esc(t)}</span>`).join("")}</td>
      <td>${esc((r.notes || "").slice(0, 40))}</td>
      <td><button class="btn small" data-rec="${esc(r.id)}">详情 / 编辑</button></td>
    </tr>`).join("") : `<tr><td colspan="9" class="empty">没有符合条件的执行记录，可点击「回填历史」生成记录</td></tr>`;
  $$("#recordBody [data-rec]").forEach((b) => b.addEventListener("click", () => openRecordDetail(b.dataset.rec, b)));
}

async function loadRecords(offset = 0) {
  try {
    const p = recordQuery({ limit: recState.limit, offset });
    const data = await api("/api/records?" + p);
    recState.items = data.items;
    recState.total = data.total;
    recState.offset = data.offset;
    recState.limit = data.limit;
    renderRecordTable();
    const pages = Math.max(1, Math.ceil(data.total / data.limit));
    $("#recPageInfo").textContent = `共 ${data.total} 条 · 第 ${Math.floor(data.offset / data.limit) + 1} / ${pages} 页`;
    const rm = $("#recordMeta");
    if (rm) rm.textContent = `命中 ${data.total} 条`;
    $("#recPrev").disabled = data.offset <= 0;
    $("#recNext").disabled = !data.has_more;
    refreshRecordExportLinks();
    await Promise.all([loadRecordFacets(), loadRecordTagOptions(), loadRecordTaskOptions()]);
  } catch (e) { toast("加载执行记录失败：" + e.message); }
}

$("#recSearchBtn").addEventListener("click", () => loadRecords(0));
$("#recQ").addEventListener("keydown", (e) => { if (e.key === "Enter") loadRecords(0); });
$("#recResetBtn").addEventListener("click", () => {
  ["recQ", "recFrom", "recTo"].forEach((id) => $("#" + id).value = "");
  ["recStatus", "recTask", "recTag", "recSummarySource"].forEach((id) => $("#" + id).value = "");
  $("#recTagMode").value = "any";
  $("#recSort").value = "scheduled_at";
  /* 程序赋值不会触发 change，主动派发一次让玻璃筛选卡片同步回默认文案 */
  ["recFrom", "recTo", "recStatus", "recTask", "recTag", "recTagMode", "recSummarySource", "recSort"]
    .forEach((id) => $("#" + id).dispatchEvent(new Event("change", { bubbles: true })));
  loadRecords(0);
});
$("#recPrev").addEventListener("click", () => loadRecords(Math.max(0, recState.offset - recState.limit)));
$("#recNext").addEventListener("click", () => loadRecords(recState.offset + recState.limit));
const recMoreBtn = $("#recMoreBtn");
if (recMoreBtn) {
  recMoreBtn.addEventListener("click", () => {
    const panel = recMoreBtn.closest(".filters");
    const open = panel.classList.toggle("adv-open");
    recMoreBtn.setAttribute("aria-expanded", String(open));
    recMoreBtn.textContent = open ? "收起筛选" : "更多筛选";
  });
}
$("#syncRecordsBtn").addEventListener("click", async () => {
  try {
    const r = await api("/api/records/sync", { method: "POST" });
    toast(`已回填 ${r.synced} 条执行记录`);
    loadRecords(0);
  } catch (e) { toast(e.message); }
});

async function openRecordDetail(id, anchor) {
  try {
    const r = await api("/api/records/" + encodeURIComponent(id));
    currentRecord = r;
    recState.detailId = id;
    $("#recordModalTitle").textContent = `${r.task_name} · ${fmtTime(r.scheduled_at)}`;
    const kv = [
      ["记录 ID", r.id], ["执行实例 ID", r.execution_id],
      ["状态", statusLabel(r.status)], ["触发方式", triggerLabel(r.trigger_source)],
      ["计划时刻", fmtTime(r.scheduled_at)], ["开始时刻", fmtTime(r.started_at)],
      ["完成时刻", fmtTime(r.finished_at)], ["耗时(ms)", r.duration_ms ?? "—"],
      ["任务类型", typeLabel(r.task_type)], ["重试次数", r.attempt],
      ["内容引擎", engineLabel(r.engine)], ["来源 / 结果 / 学习", `${r.source_count} / ${r.result_count} / ${r.learning_count}`],
      ["自动总结", r.auto_summary || "—"], ["标注时间", fmtTime(r.annotated_at)],
    ];
    const history = r.history.length ? r.history.map((h) => `
      <div class="history-row"><time>${esc(fmtTime(h.created_at))}</time><span class="hfield">${esc(h.field)}</span>
      <span class="hval">${esc(h.old_value || "（空）")} → ${esc(h.new_value || "（空）")} · ${esc(h.operator)}</span></div>`).join("")
      : `<div class="empty" style="padding:18px">暂无编辑历史</div>`;
    $("#recordModalBody").innerHTML = `
      <dl class="record-kv">${kv.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>
      <h4>输入内容 / 参数（执行时快照）</h4>
      <pre>${esc(JSON.stringify(r.input || {}, null, 2))}</pre>
      <h4>输出结果（结构化）</h4>
      <pre>${esc(JSON.stringify(r.output || {}, null, 2))}</pre>
      ${r.output?.message ? `<h4>对话投递内容</h4><div class="record-msg">${renderMarkdown(r.output.message)}</div>` : ""}
      ${r.error_message ? `<h4>错误信息</h4><div class="note">${esc(r.error_type ? r.error_type + "：" : "")}${esc(r.error_message)}</div>${r.error_traceback ? `<pre>${esc(r.error_traceback)}</pre>` : ""}` : ""}
      <h4>编辑重要部分总结 / 备注 / 标签</h4>
      <div class="record-edit">
        <label>重要部分总结<textarea id="recSummary" rows="3">${esc(r.summary || "")}</textarea></label>
        <label>备注<textarea id="recNotes" rows="2">${esc(r.notes || "")}</textarea></label>
        <label>标签（逗号分隔，保存时自动创建标签）<input id="recTags" value="${esc((r.tags || []).join(","))}" /></label>
        <div class="modal-actions">
          <button class="btn ghost" id="recUseAuto">恢复自动总结</button>
          <button class="btn primary" id="recSave">保存标注</button>
        </div>
      </div>
      <h4>标注编辑历史</h4>
      <div class="history-list">${history}</div>`;
    $("#recUseAuto").addEventListener("click", () => { $("#recSummary").value = currentRecord.auto_summary || ""; });
    $("#recSave").addEventListener("click", async () => {
      const tags = $("#recTags").value.split(/[,，]/).map((s) => s.trim()).filter(Boolean);
      try {
        await api("/api/records/" + encodeURIComponent(id), {
          method: "PATCH",
          body: JSON.stringify({ summary: $("#recSummary").value, notes: $("#recNotes").value, tags }),
        });
        toast("标注已保存");
        await openRecordDetail(id);
        await loadRecords(recState.offset);
      } catch (e) { toast("保存失败：" + e.message); }
    });
    revealSheet("recordModal", "recordModalCard", anchor, $("#recordModalBody"));
  } catch (e) { toast("加载详情失败：" + e.message); }
}
$("#closeRecordModal").addEventListener("click", () => {
  $("#recordModal").classList.remove("show");
  const card = $("#recordModalCard");
  if (card) card.classList.remove("in-place");
});

/* ============================================================
   App Craft Pro V3.0 · 空间液态光学交互层
   水滴张力导航 / 0.20s 原位缩放 / 飞珠轨迹 / 星花完成礼 / 等宽滚轮 / 棱镜开屏
   ============================================================ */

const PAGE_CHROME = {
  tasks: ["任务与数据库", "每行一个任务，集中查看调度状态与 Access 归档库"],
  archive: ["归档", "按任务、日期与状态筛选，可预览与导出"],
  records: ["执行记录", "输入、输出、状态与错误留痕，可编辑总结与标签"],
  stats: ["统计", "调度成功率、归档完整率与消息规模"],
};

function setPageChrome(key) {
  const pair = PAGE_CHROME[key] || PAGE_CHROME.tasks;
  const title = $("#pageTitle");
  const subtitle = $("#pageSubtitle");
  if (title) title.textContent = pair[0];
  if (subtitle) subtitle.textContent = pair[1];
}

/* 水滴表面张力：滑块沿运动方向拉长变扁，落位欠阻尼回弹 */
function moveSegPill(animate) {
  const nav = $("#railNav");
  const pill = $("#segPill");
  if (!nav || !pill || getComputedStyle(pill).display === "none") return;
  const active = nav.querySelector(".tab.active");
  if (!active) return;
  const navRect = nav.getBoundingClientRect();
  const tabRect = active.getBoundingClientRect();
  const offset = tabRect.top - navRect.top;
  pill.style.height = tabRect.height + "px";
  if (!animate) {
    pill.style.transform = `translateY(${offset}px)`;
    return;
  }
  pill.style.transition = "transform 0.13s cubic-bezier(0.3, 1.4, 0.5, 1)";
  pill.style.transform = `translateY(${offset}px) scaleX(1.06) scaleY(0.92)`;
  setTimeout(() => {
    pill.style.transition = "transform 0.24s cubic-bezier(0.22, 1, 0.36, 1)";
    pill.style.transform = `translateY(${offset}px) scaleX(1) scaleY(1)`;
  }, 130);
}

window.addEventListener("resize", () => moveSegPill(false));

/* 原位缩放：从被点的那一行原地展开，返回缩回该行，新旧文字零重影 */
function revealSheet(maskId, cardId, anchor, bodyEl) {
  const mask = document.getElementById(maskId);
  const card = document.getElementById(cardId);
  if (!mask || !card) return;

  const source = anchor ? anchor.getBoundingClientRect() : null;
  if (source && source.width) {
    card.classList.add("in-place");
    mask.classList.add("show");
    const target = card.getBoundingClientRect();
    if (target.width) {
      const dx = source.left - target.left;
      const dy = source.top - target.top;
      const sx = Math.max(0.18, source.width / target.width);
      const sy = Math.max(0.18, source.height / target.height);
      card.style.transform = `translate(${dx}px, ${dy}px) scale(${sx}, ${sy})`;
      card.style.opacity = "0.42";
      void card.offsetWidth;
      card.style.transform = "translate(0px, 0px) scale(1, 1)";
      card.style.opacity = "1";
      setTimeout(() => {
        card.style.transform = "";
        card.style.opacity = "";
      }, 240);
    }
  } else {
    card.classList.remove("in-place");
    mask.classList.add("show");
  }

  if (bodyEl) {
    bodyEl.classList.remove("is-revealed");
    bodyEl.classList.add("is-waiting");
    setTimeout(() => {
      bodyEl.classList.remove("is-waiting");
      bodyEl.classList.add("is-revealed");
    }, 100);
  }
}

/* 跨区域飞珠：点击后沿抛物线撞进顶栏，再绽开星花 */
function launchDroplet(anchor) {
  const layer = $("#dropletLayer");
  const target = document.querySelector(".top-meta") || document.querySelector(".topbar");
  if (!layer || !anchor || !target) return;
  const from = anchor.getBoundingClientRect();
  const to = target.getBoundingClientRect();
  const drop = document.createElement("span");
  drop.className = "droplet";
  drop.style.left = from.left + from.width / 2 + "px";
  drop.style.top = from.top + from.height / 2 + "px";
  layer.appendChild(drop);

  const dx = to.left + to.width / 2 - (from.left + from.width / 2);
  const dy = to.top + to.height / 2 - (from.top + from.height / 2);
  const flight = drop.animate(
    [
      { transform: "translate(0px, 0px) scale(1)", opacity: 1 },
      { transform: `translate(${dx * 0.55}px, ${dy * 0.55 - 76}px) scale(0.92)`, opacity: 1, offset: 0.55 },
      { transform: `translate(${dx}px, ${dy}px) scale(0.42)`, opacity: 0 },
    ],
    { duration: 620, easing: "cubic-bezier(0.32, 0.72, 0.36, 1)" }
  );
  flight.onfinish = () => {
    drop.remove();
    sparkleAt(target);
  };
}

/* 翡翠星花：完成礼的微光，取代删除横线 */
function sparkleAt(anchor) {
  const layer = $("#dropletLayer");
  if (!layer || !anchor) return;
  const rect = anchor.getBoundingClientRect();
  for (let i = 0; i < 8; i += 1) {
    const shard = document.createElement("span");
    shard.className = "sparkle";
    const angle = (Math.PI * 2 * i) / 8 + Math.random() * 0.4;
    const dist = 22 + Math.random() * 16;
    shard.style.left = rect.left + rect.width / 2 + "px";
    shard.style.top = rect.top + rect.height / 2 + "px";
    shard.style.setProperty("--dx", `${Math.cos(angle) * dist}px`);
    shard.style.setProperty("--dy", `${Math.sin(angle) * dist}px`);
    shard.style.animationDelay = `${i * 12}ms`;
    layer.appendChild(shard);
    setTimeout(() => shard.remove(), 900);
  }
}

/* 等宽滚轮：数字变化时先轻虚焦再合焦，位宽锁死不左右晃 */
function rollNumber(el, raw) {
  const target = parseFloat(String(raw).replace(/[^\d.]/g, ""));
  if (!Number.isFinite(target)) {
    el.textContent = raw;
    return;
  }
  const suffix = String(raw).replace(/[\d.]/g, "");
  const decimals = (String(raw).split(".")[1] || "").replace(/\D/g, "").length;
  const started = performance.now();
  const duration = 520;
  el.style.filter = "blur(2.4px)";
  function step(now) {
    const p = Math.min(1, (now - started) / duration);
    const eased = 1 - Math.pow(1 - p, 3);
    el.textContent = (target * eased).toFixed(decimals) + suffix;
    if (p < 1) {
      requestAnimationFrame(step);
    } else {
      el.textContent = raw;
      el.style.filter = "";
    }
  }
  requestAnimationFrame(step);
}

/* 日光 / 暗夜双模式 */
const THEME_KEY = "grad-theme";

function applyTheme(mode) {
  document.documentElement.dataset.theme = mode;
  const label = document.querySelector(".theme-label");
  if (label) label.textContent = mode === "dark" ? "暗夜" : "日光";
  try { localStorage.setItem(THEME_KEY, mode); } catch (_) { /* 隐私模式下忽略 */ }
}

function initTheme() {
  let saved = null;
  try { saved = localStorage.getItem(THEME_KEY); } catch (_) { /* ignore */ }
  const fromUrl = new URLSearchParams(location.search).get("theme");
  const mode = fromUrl === "dark" || fromUrl === "light" ? fromUrl : (saved === "dark" ? "dark" : "light");
  applyTheme(mode);
}

const themeToggle = $("#themeToggle");
if (themeToggle) {
  themeToggle.addEventListener("click", () => {
    applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
    moveSegPill(false);
  });
}

/* 0.85s 棱镜聚光开屏 */
function launchSplash() {
  const splash = $("#splash");
  if (!splash) return;
  const hide = () => {
    splash.classList.add("is-gone");
    setTimeout(() => splash.remove(), 260);
  };
  if (document.readyState === "complete") setTimeout(hide, 720);
  else window.addEventListener("load", () => setTimeout(hide, 720), { once: true });
}

/* ============================================================
   「英语单词」交互练习：首次选择词库 → 新学 / 复习 / 释义测验
   ============================================================ */
const ws = {
  taskId: null, profile: null, banks: [], session: null,
  view: "select", // select | study | quiz | browse | settings | done
  queue: [], index: 0, revealed: false,
  totalNew: 0, totalReview: 0, doneNew: 0, doneReview: 0,
  known: 0, unknown: 0, studiedWords: [],
  relearn: [], relearnDone: false,
  quizQueue: [], quizIndex: 0, quizPicked: null,
  browseScope: "bank", browseQ: "", browseOffset: 0,
  selectedBank: "", resetProgress: false,
  archived: false,
};

const WS_ACCENTS = { blue: "#2f6fed", teal: "#0d9488", green: "#0f9d68", amber: "#d97706", purple: "#7c3aed", rose: "#e11d48" };

function wsSpeak(word) {
  try {
    if (!window.speechSynthesis) return;
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(word);
    u.lang = "en-US";
    u.rate = 0.85;
    window.speechSynthesis.speak(u);
  } catch (_) {}
}

function wsSetHead(title, subtitle, showStudyActions = false) {
  $("#wsTitle").textContent = title;
  $("#wsSubtitle").textContent = subtitle;
  $("#wsSwitchBank").style.display = showStudyActions ? "" : "none";
  $("#wsSettingsBtn").style.display = showStudyActions ? "" : "none";
}

async function openWordPractice(task, anchor = null) {
  ws.taskId = task?.id || (state.tasks.find((t) => isWordStudyTask(t)) || {}).id;
  if (!ws.taskId) { toast("未找到「英语单词」任务"); return; }
  ws.archived = false;
  const body = $("#wordStudyBody");
  body.innerHTML = `<div class="empty">正在加载本地词库…</div>`;
  wsSetHead("英语单词", "正在读取本地词库", false);
  revealSheet("wordStudyModal", "wordStudyCard", anchor, body);
  try {
    const data = await api(`/api/wordstudy/banks?task_id=${encodeURIComponent(ws.taskId)}`);
    ws.banks = data.banks || [];
    ws.profile = data.profile || null;
    ws.selectedBank = ws.profile?.bank_table || ws.banks.find((b) => b.available)?.table || "";
    if (data.needs_selection || !ws.profile) {
      ws.view = "select";
      renderBankSelect(data);
    } else {
      await wsLoadSession();
    }
  } catch (e) {
    body.innerHTML = `<div class="note">加载词库失败：${esc(e.message)}</div>`;
  }
}

function closeWordPractice() {
  $("#wordStudyModal").classList.remove("show");
  const card = $("#wordStudyCard");
  if (card) card.classList.remove("in-place");
  document.removeEventListener("keydown", wsKeyHandler);
}

$("#closeWordStudy").addEventListener("click", closeWordPractice);
$("#wordStudyModal").addEventListener("click", (e) => { if (e.target.id === "wordStudyModal") closeWordPractice(); });
$("#wsSwitchBank").addEventListener("click", async () => {
  const data = await api(`/api/wordstudy/banks?task_id=${encodeURIComponent(ws.taskId)}`);
  ws.banks = data.banks || [];
  ws.selectedBank = ws.profile?.bank_table || "";
  ws.resetProgress = false;
  ws.view = "select";
  renderBankSelect(data);
});
$("#wsSettingsBtn").addEventListener("click", () => renderSettings());

function renderBankSelect(data) {
  ws.view = "select";
  wsSetHead("选择单词词库", "首次使用需选定本地词库，之后将按该词库进行新学与复习", false);
  const total = ws.banks.reduce((s, b) => s + b.count, 0);
  const body = $("#wordStudyBody");
  body.innerHTML = `
    <div class="ws-intro">
      <div class="ws-intro-icon"><svg class="ic"><use href="#ic-book"/></svg></div>
      <div>
        <strong>本地 Access 词库 · 6 张表</strong>
        <p>已就绪 ${ws.banks.filter((b) => b.available).length} 本词库，共 ${total.toLocaleString()} 条词条。选择后自动记住，下次执行「英语单词」直接进入练习。</p>
      </div>
    </div>
    <div class="ws-bank-grid">
      ${ws.banks.map((b) => {
        const color = WS_ACCENTS[b.accent] || "var(--accent)";
        const on = ws.selectedBank === b.table;
        return `<button type="button" class="ws-bank-card ${on ? "selected" : ""} ${b.available ? "" : "disabled"}" data-bank="${esc(b.table)}" style="--bank-color:${color}" ${b.available ? "" : "disabled"}>
          <span class="ws-bank-top">
            <span class="ws-bank-short">${esc(b.short)}</span>
            <span class="ws-bank-count">${b.count.toLocaleString()} 词</span>
          </span>
          <strong>${esc(b.label)}</strong>
          <span class="ws-bank-desc">${esc(b.description || b.error || "词库不可用")}</span>
          <span class="ws-bank-src">来源：${esc(b.source || "—")}</span>
          <span class="ws-bank-check"><svg class="ic"><use href="#ic-check"/></svg></span>
        </button>`;
      }).join("")}
    </div>
    <div class="ws-select-foot">
      <label class="ws-check"><input type="checkbox" id="wsResetProgress" /> 清空已有学习进度，从所选词库重新开始</label>
      <button class="btn primary tap-target" id="wsStartBtn" ${ws.selectedBank ? "" : "disabled"}>选定并开始学习</button>
    </div>`;
  $$(".ws-bank-card").forEach((card) => card.addEventListener("click", () => {
    if (card.disabled) return;
    ws.selectedBank = card.dataset.bank;
    $$(".ws-bank-card").forEach((c) => c.classList.toggle("selected", c === card));
    $("#wsStartBtn").disabled = false;
  }));
  $("#wsStartBtn").addEventListener("click", async () => {
    const btn = $("#wsStartBtn");
    btn.disabled = true;
    btn.textContent = "正在载入词库…";
    try {
      const res = await api("/api/wordstudy/select", {
        method: "POST",
        body: JSON.stringify({
          task_id: ws.taskId, bank_table: ws.selectedBank,
          reset_progress: $("#wsResetProgress").checked,
        }),
      });
      ws.profile = res.profile;
      loadTasks();
      await wsLoadSession();
      toast(`已选择「${ws.selectedBank}」`);
    } catch (e) { toast("选择失败：" + e.message); btn.disabled = false; btn.textContent = "选定并开始学习"; }
  });
}

async function wsLoadSession() {
  const session = await api(`/api/wordstudy/session?task_id=${encodeURIComponent(ws.taskId)}`);
  ws.session = session;
  ws.profile = session.profile;
  if (session.needs_selection) {
    const data = await api(`/api/wordstudy/banks?task_id=${encodeURIComponent(ws.taskId)}`);
    ws.banks = data.banks || [];
    return renderBankSelect(data);
  }
  const newWords = session.new_words || [];
  const reviewWords = session.review_words || [];
  const relearn = (session.relearn_words || []).filter((it) => !newWords.some((n) => n.word === it.word) && !reviewWords.some((r) => r.word === it.word));
  ws.queue = [...newWords.map((w) => ({ ...w, mode: "new" })), ...reviewWords.map((w) => ({ ...w, mode: "review" }))];
  ws.relearn = relearn.map((w) => ({ ...w, mode: "relearn" }));
  ws.totalNew = newWords.length;
  ws.totalReview = reviewWords.length;
  ws.doneNew = 0; ws.doneReview = 0;
  ws.known = 0; ws.unknown = 0; ws.studiedWords = [];
  ws.relearnDone = false;
  ws.index = 0; ws.revealed = false;
  ws.view = "study";
  wsBindKeys();
  renderStudyCard();
}

function wsBindKeys() {
  document.removeEventListener("keydown", wsKeyHandler);
  document.addEventListener("keydown", wsKeyHandler);
}

function wsKeyHandler(e) {
  if (!$("#wordStudyModal").classList.contains("show")) return;
  if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
  if (e.key === "Escape") { closeWordPractice(); return; }
  if (ws.view === "study") {
    if (e.code === "Space" || e.key === "Enter") { e.preventDefault(); wsReveal(); }
    if (e.key === "ArrowLeft") { e.preventDefault(); wsAnswer("unknown"); }
    if (e.key === "ArrowRight") { e.preventDefault(); wsAnswer("know"); }
  }
}

function wsProgressHtml() {
  const s = ws.session?.stats || {};
  const done = ws.doneNew + ws.doneReview;
  const total = ws.totalNew + ws.totalReview;
  const pct = total ? Math.round(done / total * 100) : 100;
  return `<div class="ws-progress">
      <div class="ws-progress-top">
        <span>今日进度 <b>${done} / ${total}</b></span>
        <span>新学 ${ws.doneNew}/${ws.totalNew} · 复习 ${ws.doneReview}/${ws.totalReview}</span>
      </div>
      <div class="ws-bar"><i style="width:${pct}%"></i></div>
      <div class="ws-mini-stats">
        <span>词库 <b>${esc(ws.profile?.bank_label || "")}</b>（${(s.bank_total || 0).toLocaleString()} 词）</span>
        <span>已学 <b>${s.learned_total || 0}</b> · 已掌握 <b>${s.mastered_total || 0}</b></span>
        <span>待复习 <b>${s.due_total || 0}</b> · 连续打卡 <b>${s.streak_days || 0}</b> 天</span>
      </div>
    </div>`;
}

function wsNavHtml() {
  return `<div class="ws-nav">
      <button type="button" class="ws-nav-btn ${ws.view === "study" ? "active" : ""}" data-wsnav="study">记忆卡片</button>
      <button type="button" class="ws-nav-btn ${ws.view === "quiz" ? "active" : ""}" data-wsnav="quiz">释义测验</button>
      <button type="button" class="ws-nav-btn ${ws.view === "browse" ? "active" : ""}" data-wsnav="browse">词库浏览</button>
    </div>`;
}

function renderStudyCard() {
  ws.view = "study";
  wsSetHead(`${ws.profile?.bank_label || "英语单词"} · 今日学习`, `${ws.profile?.bank_table || ""} · 认识 / 不认识自动安排艾宾浩斯复习`, true);
  const body = $("#wordStudyBody");
  if (ws.index >= ws.queue.length) {
    if (ws.relearn.length && !ws.relearnDone) return renderRelearnPrompt();
    return renderDone();
  }
  const item = ws.queue[ws.index];
  const modeLabel = item.mode === "new" ? "新学" : "复习";
  const modeCls = item.mode === "new" ? "new" : "review";
  body.innerHTML = `
    ${wsProgressHtml()}
    ${wsNavHtml()}
    <div class="ws-card ${ws.revealed ? "revealed" : ""}" id="wsCard">
      <div class="ws-card-head">
        <span class="ws-mode ${modeCls}">${modeLabel}</span>
        ${item.stage_label ? `<span class="ws-stage">${esc(item.stage_label)}</span>` : ""}
        ${item.late_days > 0 ? `<span class="ws-stage warn">逾期 ${item.late_days} 天</span>` : ""}
        <span class="ws-card-idx">${ws.index + 1} / ${ws.queue.length}</span>
      </div>
      <div class="ws-word-row">
        <h2 class="ws-word">${esc(item.word)}</h2>
        <button type="button" class="ws-speak" id="wsSpeak" title="朗读单词"><svg class="ic"><use href="#ic-volume"/></svg></button>
      </div>
      ${item.phonetic ? `<div class="ws-phonetic">${esc(item.phonetic)}</div>` : ""}
      ${item.pos ? `<div class="ws-pos">${esc(item.pos)}</div>` : ""}
      <div class="ws-meaning-box">
        ${ws.revealed
          ? `<div class="ws-meaning">${esc(item.meaning || "（暂无释义）")}</div>
             ${item.example ? `<div class="ws-example">${esc(item.example)}</div>` : ""}
             ${item.example_translation ? `<div class="ws-example-tr">${esc(item.example_translation)}</div>` : ""}
             ${item.note ? `<div class="ws-note">${esc(item.note)}</div>` : ""}`
          : `<div class="ws-hint">点击卡片或按 <kbd>空格</kbd> 查看释义</div>
             <div class="ws-meaning-blur">${esc(item.meaning || "")}</div>`}
      </div>
    </div>
    <div class="ws-actions">
      <button type="button" class="ws-btn unknown" id="wsUnknown">不认识 <kbd>←</kbd></button>
      <button type="button" class="ws-btn reveal" id="wsReveal">显示释义</button>
      <button type="button" class="ws-btn know" id="wsKnow">认识 <kbd>→</kbd></button>
    </div>`;
  $("#wsCard").addEventListener("click", (e) => { if (e.target.closest("#wsSpeak")) return; wsReveal(); });
  $("#wsSpeak").addEventListener("click", (e) => { e.stopPropagation(); wsSpeak(item.word); });
  $("#wsReveal").addEventListener("click", wsReveal);
  $("#wsUnknown").addEventListener("click", () => wsAnswer("unknown"));
  $("#wsKnow").addEventListener("click", () => wsAnswer("know"));
  $$("[data-wsnav]").forEach((b) => b.addEventListener("click", () => wsSwitchView(b.dataset.wsnav)));
}

function wsReveal() {
  if (ws.revealed || ws.view !== "study" || ws.index >= ws.queue.length) return;
  ws.revealed = true;
  const item = ws.queue[ws.index];
  wsSpeak(item.word);
  renderStudyCard();
}

async function wsAnswer(result) {
  if (ws.view !== "study" || ws.index >= ws.queue.length) return;
  const item = ws.queue[ws.index];
  const btn = result === "know" ? $("#wsKnow") : $("#wsUnknown");
  if (btn) btn.disabled = true;
  try {
    const r = await api("/api/wordstudy/feedback", {
      method: "POST",
      body: JSON.stringify({ task_id: ws.taskId, word: item.word, result, mode: item.mode }),
    });
    if (result === "know") ws.known += 1; else ws.unknown += 1;
    if (item.mode === "new") ws.doneNew += 1; else ws.doneReview += 1;
    ws.studiedWords.push(item.word);
    if (result === "unknown" && !ws.relearn.some((x) => x.word === item.word)) {
      ws.relearn.push({ ...item, mode: "relearn" });
    }
    if (ws.session?.stats) {
      ws.session.stats = r.stats;
    }
    ws.index += 1;
    ws.revealed = false;
    renderStudyCard();
  } catch (e) {
    toast("提交失败：" + e.message);
    if (btn) btn.disabled = false;
  }
}

function renderRelearnPrompt() {
  ws.view = "done";
  wsSetHead("今日学习完成", "还有不认识的词，可以再巩固一轮", true);
  const body = $("#wordStudyBody");
  const words = ws.relearn.map((w) => esc(w.word)).join("、");
  body.innerHTML = `
    <div class="ws-done">
      <div class="ws-done-badge">${ws.known + ws.unknown}</div>
      <h2>本轮已完成</h2>
      <p>认识 <b>${ws.known}</b> 次 · 不认识 <b>${ws.unknown}</b> 次</p>
      <div class="ws-done-note">待巩固：${words}</div>
      <div class="ws-done-actions">
        <button class="btn primary" id="wsRelearnBtn">再巩固 ${ws.relearn.length} 词</button>
        <button class="btn ghost" id="wsFinishBtn">完成并归档</button>
      </div>
    </div>`;
  $("#wsRelearnBtn").addEventListener("click", () => {
    ws.queue = ws.relearn.slice();
    ws.relearn = [];
    ws.relearnDone = true;
    ws.index = 0; ws.revealed = false;
    ws.view = "study";
    renderStudyCard();
  });
  $("#wsFinishBtn").addEventListener("click", wsArchiveAndDone);
}

function wsSwitchView(view) {
  if (view === "study") { ws.view = "study"; wsBindKeys(); return renderStudyCard(); }
  if (view === "quiz") return renderQuiz();
  if (view === "browse") return renderBrowse();
}

/* ---------- 释义四选一测验 ---------- */
function renderQuiz() {
  ws.view = "quiz";
  document.removeEventListener("keydown", wsKeyHandler);
  wsSetHead(`${ws.profile?.bank_label || "英语单词"} · 释义测验`, "四选一检验记忆效果，作答后自动同步复习计划", true);
  const body = $("#wordStudyBody");
  if (!ws.quizQueue.length) {
    ws.quizQueue = (ws.session?.new_words || []).map((w) => ({ ...w, mode: "new" }))
      .concat((ws.session?.review_words || []).map((w) => ({ ...w, mode: "review" })))
      .filter((w) => w.quiz && w.quiz.options?.length === 4);
  }
  if (ws.quizIndex >= ws.quizQueue.length) {
    body.innerHTML = `<div class="ws-done"><div class="ws-done-badge">✓</div><h2>今日测验已完成</h2>
      <p>共测验 ${ws.quizQueue.length} 词，测验结果已计入今日学习统计。</p>
      <div class="ws-done-actions"><button class="btn primary" id="wsBackStudy">返回学习卡片</button><button class="btn ghost" id="wsFinishBtn2">完成并归档</button></div></div>`;
    $("#wsBackStudy").addEventListener("click", () => wsSwitchView("study"));
    $("#wsFinishBtn2").addEventListener("click", wsArchiveAndDone);
    return;
  }
  const item = ws.quizQueue[ws.quizIndex];
  const chosen = ws.quizPicked;
  body.innerHTML = `
    ${wsProgressHtml()}
    ${wsNavHtml()}
    <div class="ws-quiz">
      <div class="ws-card-head"><span class="ws-mode ${item.mode}">${item.mode === "new" ? "新学测验" : "复习测验"}</span>
        <span class="ws-card-idx">${ws.quizIndex + 1} / ${ws.quizQueue.length}</span></div>
      <div class="ws-word-row"><h2 class="ws-word">${esc(item.word)}</h2>
        <button type="button" class="ws-speak" id="wsQuizSpeak"><svg class="ic"><use href="#ic-volume"/></svg></button></div>
      ${item.phonetic ? `<div class="ws-phonetic">${esc(item.phonetic)}</div>` : ""}
      <div class="ws-quiz-title">${esc(item.quiz.question)}</div>
      <div class="ws-options">
        ${item.quiz.options.map((opt, i) => {
          const isAnswer = opt === item.quiz.answer;
          const cls = chosen === null ? "" : isAnswer ? "correct" : (chosen === i ? "wrong" : "");
          return `<button type="button" class="ws-option ${cls}" data-opt="${i}" ${chosen !== null ? "disabled" : ""}>
            <span class="ws-opt-key">${"ABCD"[i]}</span><span>${esc(opt)}</span></button>`;
        }).join("")}
      </div>
      ${chosen !== null ? `<div class="ws-quiz-foot"><span>${chosen !== null && item.quiz.options[chosen] === item.quiz.answer ? "回答正确，已安排下次复习" : "回答错误，已加入巩固队列"}</span>
        <button class="btn primary small" id="wsQuizNext">下一题</button></div>` : ""}
    </div>`;
  $("#wsQuizSpeak").addEventListener("click", () => wsSpeak(item.word));
  $$("[data-wsnav]").forEach((b) => b.addEventListener("click", () => wsSwitchView(b.dataset.wsnav)));
  $$(".ws-option").forEach((btn) => btn.addEventListener("click", async () => {
    if (ws.quizPicked !== null) return;
    const i = Number(btn.dataset.opt);
    ws.quizPicked = i;
    const ok = item.quiz.options[i] === item.quiz.answer;
    renderQuiz();
    try {
      const r = await api("/api/wordstudy/feedback", {
        method: "POST",
        body: JSON.stringify({ task_id: ws.taskId, word: item.word, result: ok ? "know" : "unknown", mode: item.mode }),
      });
      if (ws.session?.stats) ws.session.stats = r.stats;
      if (ok) ws.known += 1; else ws.unknown += 1;
      ws.studiedWords.push(item.word);
    } catch (e) { toast("同步失败：" + e.message); }
  }));
  $("#wsQuizNext")?.addEventListener("click", () => { ws.quizIndex += 1; ws.quizPicked = null; renderQuiz(); });
}

/* ---------- 词库浏览 ---------- */
async function renderBrowse() {
  ws.view = "browse";
  document.removeEventListener("keydown", wsKeyHandler);
  wsSetHead(`${ws.profile?.bank_label || "英语单词"} · 词库浏览`, "本地 Access 词库词条与学习状态", true);
  const body = $("#wordStudyBody");
  body.innerHTML = `<div class="ws-browse-bar">
      <input id="wsBrowseQ" placeholder="搜索单词或中文释义" value="${esc(ws.browseQ)}" />
      <select id="wsBrowseScope">
        <option value="bank">全部词条</option><option value="unlearned">待学</option>
        <option value="learning">已学</option><option value="due">今日待复习</option>
      </select>
      <button class="btn small primary" id="wsBrowseSearch">搜索</button>
    </div><div id="wsBrowseList" class="ws-browse-list"><div class="empty">加载中…</div></div>`;
  $("#wsBrowseScope").value = ws.browseScope;
  $("#wsBrowseSearch").addEventListener("click", () => { ws.browseQ = $("#wsBrowseQ").value.trim(); ws.browseOffset = 0; loadBrowseList(); });
  $("#wsBrowseQ").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#wsBrowseSearch").click(); });
  $("#wsBrowseScope").addEventListener("change", () => { ws.browseScope = $("#wsBrowseScope").value; ws.browseOffset = 0; loadBrowseList(); });
  await loadBrowseList();
}

async function loadBrowseList() {
  const box = $("#wsBrowseList");
  if (!box) return;
  try {
    const p = new URLSearchParams({ task_id: ws.taskId, q: ws.browseQ, scope: ws.browseScope, limit: "40", offset: String(ws.browseOffset) });
    const d = await api("/api/wordstudy/words?" + p);
    box.innerHTML = `
      <div class="ws-browse-meta">共 ${d.total} 条 · 显示 ${d.rows.length} 条（点击单词可朗读）</div>
      <table class="data-table ws-table"><thead><tr><th>单词</th><th>音标</th><th>释义</th><th>状态</th></tr></thead><tbody>
        ${d.rows.map((r) => `<tr>
          <td><button type="button" class="ws-word-link" data-speak="${esc(r.word)}">${esc(r.word)}</button></td>
          <td class="muted small">${esc(r.phonetic)}</td>
          <td>${esc(r.meaning)}</td>
          <td>${r.due ? '<span class="badge warn">待复习</span>' : r.status === "done" ? '<span class="badge ok">已掌握</span>' : r.learned ? `<span class="badge type">第 ${r.stage} 阶段</span>` : '<span class="badge off">未学</span>'}</td>
        </tr>`).join("") || `<tr><td colspan="4" class="empty">没有符合条件的词条</td></tr>`}
      </tbody></table>
      <div class="ws-pager">
        <button class="btn small" id="wsPrev" ${ws.browseOffset <= 0 ? "disabled" : ""}>上一页</button>
        <span class="muted small">第 ${Math.floor(ws.browseOffset / 40) + 1} 页</span>
        <button class="btn small" id="wsNext" ${d.rows.length < 40 ? "disabled" : ""}>下一页</button>
      </div>`;
    $$("[data-speak]").forEach((b) => b.addEventListener("click", () => wsSpeak(b.dataset.speak)));
    $("#wsPrev")?.addEventListener("click", () => { ws.browseOffset = Math.max(0, ws.browseOffset - 40); loadBrowseList(); });
    $("#wsNext")?.addEventListener("click", () => { ws.browseOffset += 40; loadBrowseList(); });
  } catch (e) { box.innerHTML = `<div class="note">加载失败：${esc(e.message)}</div>`; }
}

/* ---------- 学习计划设置 ---------- */
function renderSettings() {
  ws.view = "settings";
  document.removeEventListener("keydown", wsKeyHandler);
  wsSetHead("学习计划", "调整每日新学与复习上限，或重新选择词库", true);
  const p = ws.profile || {};
  $("#wordStudyBody").innerHTML = `
    <div class="ws-settings">
      <div class="ws-settings-row"><span>当前词库</span><b>${esc(p.bank_label || "")}（${(p.bank_count || 0).toLocaleString()} 词）</b></div>
      <div class="ws-settings-row"><span>艾宾浩斯间隔</span><b>${(p.intervals || [1,2,4,7,15,30]).join(" / ")} 天</b></div>
      <label class="ws-field">每日新学词数<input type="number" id="wsDailyNew" min="1" max="200" value="${p.daily_new_count || 10}" /></label>
      <label class="ws-field">每日复习上限<input type="number" id="wsDailyReview" min="1" max="500" value="${p.daily_review_limit || 120}" /></label>
      <div class="ws-done-actions">
        <button class="btn primary" id="wsSaveSettings">保存计划</button>
        <button class="btn ghost" id="wsReselect">切换词库</button>
      </div>
    </div>`;
  $("#wsSaveSettings").addEventListener("click", async () => {
    try {
      const r = await api("/api/wordstudy/settings", {
        method: "POST",
        body: JSON.stringify({ task_id: ws.taskId, daily_new_count: Number($("#wsDailyNew").value), daily_review_limit: Number($("#wsDailyReview").value) }),
      });
      ws.profile = r.profile;
      toast("学习计划已保存");
      await wsLoadSession();
    } catch (e) { toast("保存失败：" + e.message); }
  });
  $("#wsReselect").addEventListener("click", () => $("#wsSwitchBank").click());
}

/* ---------- 完成与归档 ---------- */
function renderDone() {
  ws.view = "done";
  wsSetHead("今日学习完成", `${ws.profile?.bank_label || ""} · 已按艾宾浩斯曲线更新复习计划`, true);
  const s = ws.session?.stats || {};
  $("#wordStudyBody").innerHTML = `
    <div class="ws-done">
      <div class="ws-done-badge">✓</div>
      <h2>今日单词已学完</h2>
      <p>新学 <b>${ws.doneNew}</b> 词 · 复习 <b>${ws.doneReview}</b> 词 · 认识 <b>${ws.known}</b> 次 · 需巩固 <b>${ws.unknown}</b> 次</p>
      <div class="ws-done-stats">
        <span>词库累计已学 <b>${s.learned_total || 0}</b> / ${(s.bank_total || 0).toLocaleString()}</span>
        <span>已掌握 <b>${s.mastered_total || 0}</b></span>
        <span>待复习 <b>${s.due_total || 0}</b></span>
        <span>连续打卡 <b>${s.streak_days || 0}</b> 天</span>
      </div>
      <div class="ws-done-actions">
        <button class="btn primary" id="wsBrowseDone">浏览词库</button>
        <button class="btn ghost" id="wsFinishBtn">完成并归档</button>
      </div>
    </div>`;
  $("#wsBrowseDone").addEventListener("click", () => renderBrowse());
  $("#wsFinishBtn").addEventListener("click", wsArchiveAndDone);
}

async function wsArchiveAndDone() {
  if (ws.archived) { closeWordPractice(); return; }
  try {
    await api("/api/wordstudy/finish", {
      method: "POST",
      body: JSON.stringify({
        task_id: ws.taskId, new_count: ws.doneNew, review_count: ws.doneReview,
        known_count: ws.known, unknown_count: ws.unknown, words: ws.studiedWords,
      }),
    });
    ws.archived = true;
    toast("本次学习已写入执行归档");
    loadTasks();
    closeWordPractice();
  } catch (e) { toast("归档失败：" + e.message); }
}

/* ============================================================
   「英语单词周测」交互测验：汇总「英语单词」本周新学 / 复习单词
   ============================================================ */
const wq = {
  taskId: null, weekOffset: 0, session: null, view: "quiz",
  queue: [], index: 0, picked: null, onlyWrong: false,
  listQ: "", listWrongOnly: false, revealed: false, archived: false,
};

function wqSetHead(title, subtitle, showArchive = true) {
  $("#wqTitle").textContent = title;
  $("#wqSubtitle").textContent = subtitle;
  $("#wqFinishTop").style.display = showArchive ? "" : "none";
}

function closeWeeklyQuiz() {
  $("#weeklyQuizModal").classList.remove("show");
  const card = $("#weeklyQuizCard");
  if (card) card.classList.remove("in-place");
  document.removeEventListener("keydown", wqKeyHandler);
}

$("#closeWeeklyQuiz").addEventListener("click", closeWeeklyQuiz);
$("#weeklyQuizModal").addEventListener("click", (e) => { if (e.target.id === "weeklyQuizModal") closeWeeklyQuiz(); });
$("#wqFinishTop").addEventListener("click", wqArchive);

function wqKeyHandler(e) {
  if (!$("#weeklyQuizModal").classList.contains("show")) return;
  if (e.key === "Escape") { closeWeeklyQuiz(); return; }
  if (wq.view === "cards" && e.code === "Space") {
    e.preventDefault();
    if (!wq.revealed) { wq.revealed = true; wqRenderCards(); }
    else $("#wqCardKnow")?.click();
  }
}

async function openWeeklyQuiz(task, anchor = null) {
  wq.taskId = task?.id || (state.tasks.find((t) => isWeeklyQuizTask(t)) || {}).id;
  if (!wq.taskId) { toast("未找到「英语单词周测」任务"); return; }
  wq.weekOffset = 0; wq.view = "quiz"; wq.index = 0; wq.picked = null;
  wq.onlyWrong = false; wq.archived = false; wq.revealed = false;
  const body = $("#weeklyQuizBody");
  body.innerHTML = `<div class="empty">正在汇总本周新学与复习单词…</div>`;
  wqSetHead("英语单词周测", "汇总「英语单词」本周所有新学与复习单词", false);
  revealSheet("weeklyQuizModal", "weeklyQuizCard", anchor, body);
  document.addEventListener("keydown", wqKeyHandler);
  await wqLoadSession();
}

async function wqLoadSession() {
  const body = $("#weeklyQuizBody");
  try {
    const p = new URLSearchParams({ week_offset: String(wq.weekOffset) });
    if (wq.taskId) p.set("task_id", wq.taskId);
    wq.session = await api("/api/wordquiz/session?" + p);
    wq.queue = wq.onlyWrong && wq.session.wrong_words.length
      ? wq.session.wrong_words.slice() : wq.session.words.slice();
    wq.index = 0; wq.picked = null; wq.revealed = false;
    wqRender();
  } catch (e) {
    body.innerHTML = `<div class="note">加载周测失败：${esc(e.message)}</div>`;
  }
}

function wqHeroHtml() {
  const s = wq.session?.stats || {};
  const q = wq.session || {};
  const acc = s.quiz_answered ? Math.round(s.quiz_correct / s.quiz_answered * 100) : 0;
  return `<div class="wq-hero">
    <div class="wq-hero-top">
      <div>
        <strong>${esc(q.week_start || "")} ~ ${esc(q.week_end || "")}</strong>
        <span class="wq-week-label">${wq.weekOffset === 0 ? "本周" : wq.weekOffset < 0 ? `${-wq.weekOffset} 周前` : `${wq.weekOffset} 周后`}</span>
      </div>
      <div class="wq-week-nav">
        <button type="button" class="btn small ghost" id="wqPrevWeek">← 上一周</button>
        <button type="button" class="btn small ghost" id="wqThisWeek" ${wq.weekOffset === 0 ? "disabled" : ""}>本周</button>
        <button type="button" class="btn small ghost" id="wqNextWeek" ${wq.weekOffset >= 0 ? "disabled" : ""}>下一周 →</button>
      </div>
    </div>
    <div class="wq-stat-grid">
      <div class="wq-stat"><b>${s.new_count || 0}</b><span>本周新学</span></div>
      <div class="wq-stat"><b>${s.review_count || 0}</b><span>本周复习</span></div>
      <div class="wq-stat"><b>${s.total || 0}</b><span>去重总词数</span></div>
      <div class="wq-stat"><b>${s.wrong_count || 0}</b><span>需巩固词</span></div>
      <div class="wq-stat"><b>${s.quiz_answered || 0}/${s.total || 0}</b><span>测验进度</span></div>
      <div class="wq-stat"><b>${acc}%</b><span>正确率</span></div>
    </div>
    <div class="wq-source">来源：「${esc(q.study_task_name || "英语单词")}」· ${esc(q.bank_label || "本地 Access 词库")}${s.both_count ? ` · 其中 ${s.both_count} 词既新学又复习` : ""}</div>
  </div>`;
}

function wqNavHtml() {
  return `<div class="ws-nav">
    <button type="button" class="ws-nav-btn ${wq.view === "quiz" ? "active" : ""}" data-wqnav="quiz">释义测验</button>
    <button type="button" class="ws-nav-btn ${wq.view === "cards" ? "active" : ""}" data-wqnav="cards">卡片复习</button>
    <button type="button" class="ws-nav-btn ${wq.view === "list" ? "active" : ""}" data-wqnav="list">本周词表</button>
  </div>`;
}

function wqBindCommon() {
  wqSetHead("英语单词周测", `${wq.session?.week_start || ""} ~ ${wq.session?.week_end || ""} · 共 ${wq.session?.stats?.total || 0} 词`, true);
  $("#wqPrevWeek")?.addEventListener("click", () => { wq.weekOffset -= 1; wq.onlyWrong = false; wqLoadSession(); });
  $("#wqThisWeek")?.addEventListener("click", () => { wq.weekOffset = 0; wq.onlyWrong = false; wqLoadSession(); });
  $("#wqNextWeek")?.addEventListener("click", () => { if (wq.weekOffset < 0) { wq.weekOffset += 1; wq.onlyWrong = false; wqLoadSession(); } });
  $$("[data-wqnav]").forEach((b) => b.addEventListener("click", () => {
    wq.view = b.dataset.wqnav;
    if (wq.view === "quiz") { wq.index = 0; wq.picked = null; }
    if (wq.view === "cards") { wq.revealed = false; }
    wqRender();
  }));
}

function wqRoleHtml(item) {
  const roles = (item.roles || []).map((r) => `<span class="wq-role ${r}">${r === "new" ? "新学" : "复习"}</span>`).join("");
  const dates = [];
  if (item.new_dates?.length) dates.push("新学 " + item.new_dates.join("、"));
  if (item.review_dates?.length) dates.push("复习 " + item.review_dates.join("、"));
  return `<div class="wq-roles">${roles}${dates.length ? `<span class="wq-dates">${esc(dates.join(" · "))}</span>` : ""}</div>`;
}

function wqRender() {
  const body = $("#weeklyQuizBody");
  const s = wq.session?.stats || {};
  if (!s.total) {
    wqSetHead("英语单词周测", "本周暂无可测单词", false);
    body.innerHTML = `${wqHeroHtml()}
      <div class="ws-done"><div class="ws-done-badge">0</div>
        <h2>本周还没有新学或复习单词</h2>
        <p>请先在「英语单词」任务中完成每日新学与复习，周测会自动汇总本周的全部单词。</p>
        <div class="ws-done-actions"><button class="btn primary" id="wqGoStudy">去学习单词</button></div>
      </div>`;
    $("#wqGoStudy")?.addEventListener("click", () => {
      closeWeeklyQuiz();
      const t = state.tasks.find((x) => isWordStudyTask(x));
      if (t) openWordPractice(t);
    });
    $("#wqPrevWeek")?.addEventListener("click", () => { wq.weekOffset -= 1; wqLoadSession(); });
    $("#wqThisWeek")?.addEventListener("click", () => { wq.weekOffset = 0; wqLoadSession(); });
    return;
  }
  if (wq.view === "quiz") return wqRenderQuiz();
  if (wq.view === "cards") return wqRenderCards();
  return wqRenderList();
}

function wqRenderQuiz() {
  const body = $("#weeklyQuizBody");
  wqBindCommon();
  const wrongOnly = wq.onlyWrong;
  const extra = `<div class="wq-filter-bar">
    <span>共 ${wq.queue.length} 题${wrongOnly ? "（仅错题）" : ""}</span>
    <label class="ws-check"><input type="checkbox" id="wqOnlyWrong" ${wrongOnly ? "checked" : ""} /> 只测本周错题（${wq.session.wrong_words.length}）</label>
  </div>`;
  $("#wqOnlyWrong")?.addEventListener("change", (e) => {
    wq.onlyWrong = e.target.checked;
    wq.queue = wq.onlyWrong && wq.session.wrong_words.length ? wq.session.wrong_words.slice() : wq.session.words.slice();
    wq.index = 0; wq.picked = null; wqRender();
  });

  if (wq.index >= wq.queue.length) {
    const st = wq.session.stats;
    const acc = st.quiz_answered ? Math.round(st.quiz_correct / st.quiz_answered * 100) : 0;
    body.innerHTML = `${wqHeroHtml()}${wqNavHtml()}${extra}
      <div class="ws-done"><div class="ws-done-badge">${acc}%</div>
        <h2>本周测验完成</h2>
        <p>本周新学 <b>${st.new_count}</b> 词 · 复习 <b>${st.review_count}</b> 词 · 已测 <b>${st.quiz_answered}</b> 题，答对 <b>${st.quiz_correct}</b> 题。</p>
        ${st.wrong_count ? `<div class="ws-done-note">本周需巩固：${wq.session.wrong_words.slice(0, 12).map((w) => esc(w.word)).join("、")}${st.wrong_count > 12 ? " 等" : ""}</div>` : ""}
        <div class="ws-done-actions">
          ${st.wrong_count ? '<button class="btn primary" id="wqRetryWrong">重测错题</button>' : ""}
          <button class="btn ghost" id="wqRetryAll">重新测验</button>
          <button class="btn ghost" id="wqFinishDone">完成并归档</button>
        </div>
      </div>`;
    $("#wqRetryWrong")?.addEventListener("click", () => { wq.onlyWrong = true; wq.queue = wq.session.wrong_words.slice(); wq.index = 0; wq.picked = null; wqRender(); });
    $("#wqRetryAll")?.addEventListener("click", async () => {
      try { await api("/api/wordquiz/reset", { method: "POST", body: JSON.stringify({ task_id: wq.taskId, week_start: wq.session.week_start }) }); } catch (_) {}
      await wqLoadSession();
    });
    $("#wqFinishDone")?.addEventListener("click", wqArchive);
    return;
  }

  const item = wq.queue[wq.index];
  const quiz = item.quiz || {};
  const isChoice = quiz.options && quiz.options.length === 4;
  const chosen = wq.picked;
  const answeredMap = wq.session.answered || {};
  const wasCorrect = Object.prototype.hasOwnProperty.call(answeredMap, item.word) ? answeredMap[item.word] : null;
  body.innerHTML = `${wqHeroHtml()}${wqNavHtml()}${extra}
    <div class="ws-progress"><div class="ws-progress-top"><span>测验进度</span><b>${wq.index + 1} / ${wq.queue.length}</b></div>
      <div class="ws-bar"><i style="width:${Math.round((wq.index + (chosen !== null ? 1 : 0)) / wq.queue.length * 100)}%"></i></div></div>
    <div class="ws-quiz">
      <div class="ws-card-head">${wqRoleHtml(item)}<span class="ws-card-idx">${wq.index + 1} / ${wq.queue.length}</span></div>
      <div class="ws-word-row"><h2 class="ws-word">${esc(item.word)}</h2>
        <button type="button" class="ws-speak" id="wqSpeak"><svg class="ic"><use href="#ic-volume"/></svg></button></div>
      ${item.phonetic ? `<div class="ws-phonetic">${esc(item.phonetic)}</div>` : ""}
      ${isChoice ? `<div class="ws-quiz-title">${esc(quiz.question || "请选择正确释义：")}</div>
        <div class="ws-options">
          ${quiz.options.map((opt, i) => {
            const isAnswer = opt === quiz.answer;
            const cls = chosen === null ? "" : isAnswer ? "correct" : (chosen === i ? "wrong" : "");
            return `<button type="button" class="ws-option ${cls}" data-opt="${i}" ${chosen !== null ? "disabled" : ""}>
              <span class="ws-opt-key">${"ABCD"[i]}</span><span>${esc(opt)}</span></button>`;
          }).join("")}
        </div>`
        : `<div class="ws-quiz-title">回忆「${esc(item.word)}」的释义，然后自我判定：</div>
        <div class="ws-actions">
          <button type="button" class="ws-btn unknown" data-self="0">不认识</button>
          <button type="button" class="ws-btn know" data-self="1">认识</button>
        </div>`}
      ${chosen !== null ? `<div class="wq-answer-box">
          <div class="ws-meaning">${esc(item.meaning || "（暂无释义）")}</div>
          ${item.example ? `<div class="ws-example">${esc(item.example)}</div>` : ""}
          ${item.example_translation ? `<div class="ws-example-tr">${esc(item.example_translation)}</div>` : ""}
          ${wqRoleHtml(item)}
        </div>
        <div class="ws-quiz-foot"><span>${chosen ? "回答正确，已记录" : "回答错误，已加入错题巩固"}${wasCorrect !== null && !isChoice ? " · 可点卡片复习" : ""}</span>
          <button class="btn primary small" id="wqNext">${wq.index + 1 >= wq.queue.length ? "查看结果" : "下一题"}</button></div>` : ""}
    </div>`;

  $("#wqSpeak")?.addEventListener("click", () => wsSpeak(item.word));
  $$(".ws-option").forEach((btn) => btn.addEventListener("click", async () => {
    if (wq.picked !== null) return;
    const i = Number(btn.dataset.opt);
    wq.picked = i;
    const ok = quiz.options[i] === quiz.answer;
    wqRender();
    await wqSubmitAnswer(item, ok);
  }));
  $$("[data-self]").forEach((btn) => btn.addEventListener("click", async () => {
    if (wq.picked !== null) return;
    wq.picked = Number(btn.dataset.self);
    wqRender();
    await wqSubmitAnswer(item, wq.picked === 1);
  }));
  $("#wqNext")?.addEventListener("click", () => { wq.index += 1; wq.picked = null; wqRender(); });
}

async function wqSubmitAnswer(item, ok) {
  try {
    const r = await api("/api/wordquiz/answer", {
      method: "POST",
      body: JSON.stringify({ task_id: wq.taskId, word: item.word, correct: ok, week_start: wq.session.week_start }),
    });
    if (wq.session) { wq.session.stats = r.stats; wq.session.answered = r.answered; }
  } catch (e) { toast("作答同步失败：" + e.message); }
}

function wqRenderCards() {
  const body = $("#weeklyQuizBody");
  wqBindCommon();
  if (wq.index >= wq.queue.length) {
    body.innerHTML = `${wqHeroHtml()}${wqNavHtml()}
      <div class="ws-done"><div class="ws-done-badge">✓</div><h2>本周卡片已复习完</h2>
        <p>共浏览 ${wq.queue.length} 张单词卡片。</p>
        <div class="ws-done-actions"><button class="btn primary" id="wqCardAgain">再复习一轮</button><button class="btn ghost" id="wqCardToQuiz">去做释义测验</button></div></div>`;
    $("#wqCardAgain").addEventListener("click", () => { wq.index = 0; wq.revealed = false; wqRender(); });
    $("#wqCardToQuiz").addEventListener("click", () => { wq.view = "quiz"; wq.index = 0; wq.picked = null; wqRender(); });
    return;
  }
  const item = wq.queue[wq.index];
  body.innerHTML = `${wqHeroHtml()}${wqNavHtml()}
    <div class="ws-progress"><div class="ws-progress-top"><span>卡片进度</span><b>${wq.index + 1} / ${wq.queue.length}</b></div>
      <div class="ws-bar"><i style="width:${Math.round((wq.index + (wq.revealed ? 1 : 0)) / wq.queue.length * 100)}%"></i></div></div>
    <div class="ws-card ${wq.revealed ? "revealed" : ""}" id="wqCard">
      <div class="ws-card-head">${wqRoleHtml(item)}<span class="ws-card-idx">${wq.index + 1} / ${wq.queue.length}</span></div>
      <div class="ws-word-row"><h2 class="ws-word">${esc(item.word)}</h2>
        <button type="button" class="ws-speak" id="wqCardSpeak"><svg class="ic"><use href="#ic-volume"/></svg></button></div>
      ${item.phonetic ? `<div class="ws-phonetic">${esc(item.phonetic)}</div>` : ""}
      ${item.pos ? `<div class="ws-pos">${esc(item.pos)}</div>` : ""}
      <div class="ws-meaning-box">
        ${wq.revealed ? `<div class="ws-meaning">${esc(item.meaning || "（暂无释义）")}</div>
          ${item.example ? `<div class="ws-example">${esc(item.example)}</div>` : ""}
          ${item.example_translation ? `<div class="ws-example-tr">${esc(item.example_translation)}</div>` : ""}
          ${wqRoleHtml(item)}`
          : `<div class="ws-hint">点击卡片或按 <kbd>空格</kbd> 查看释义</div>
             <div class="ws-meaning-blur">${esc(item.meaning || "")}</div>`}
      </div>
    </div>
    <div class="ws-actions">
      <button type="button" class="ws-btn unknown" id="wqCardUnknown">不认识</button>
      <button type="button" class="ws-btn reveal" id="wqCardReveal">翻看释义</button>
      <button type="button" class="ws-btn know" id="wqCardKnow">认识</button>
    </div>`;
  $("#wqCardSpeak")?.addEventListener("click", (e) => { e.stopPropagation(); wsSpeak(item.word); });
  $("#wqCard").addEventListener("click", () => { wq.revealed = true; wqRenderCards(); });
  $("#wqCardReveal").addEventListener("click", () => { wq.revealed = true; wqRenderCards(); });
  const nextCard = async (ok) => {
    await wqSubmitAnswer(item, ok);
    wq.index += 1; wq.revealed = false; wqRender();
  };
  $("#wqCardUnknown").addEventListener("click", () => nextCard(false));
  $("#wqCardKnow").addEventListener("click", () => nextCard(true));
}

async function wqRenderList() {
  const body = $("#weeklyQuizBody");
  wqBindCommon();
  body.innerHTML = `${wqHeroHtml()}${wqNavHtml()}
    <div class="ws-browse-bar">
      <input id="wqListQ" placeholder="搜索本周单词或释义" value="${esc(wq.listQ)}" />
      <select id="wqListScope">
        <option value="all">全部</option><option value="new">仅新学</option>
        <option value="review">仅复习</option><option value="wrong">仅错题</option>
      </select>
      <button class="btn small primary" id="wqListSearch">筛选</button>
    </div><div id="wqListBox"></div>`;
  $("#wqListScope").value = wq.listWrongOnly ? "wrong" : "all";
  const load = () => {
    const kw = wq.listQ.trim().toLowerCase();
    const scope = $("#wqListScope").value;
    wq.listWrongOnly = scope === "wrong";
    const rows = (wq.session?.words || []).filter((w) => {
      if (kw && !w.word.toLowerCase().includes(kw) && !(w.meaning || "").toLowerCase().includes(kw)) return false;
      if (scope === "new" && !w.roles.includes("new")) return false;
      if (scope === "review" && !w.roles.includes("review")) return false;
      if (scope === "wrong" && !w.wrong_in_week) return false;
      return true;
    });
    const ans = wq.session?.answered || {};
    $("#wqListBox").innerHTML = `
      <div class="ws-browse-meta">共 ${rows.length} 词 · 点击单词可朗读</div>
      <table class="data-table ws-table"><thead><tr><th>单词</th><th>音标</th><th>释义</th><th>类别</th><th>学习日期</th><th>周测</th></tr></thead><tbody>
        ${rows.map((r) => `<tr>
          <td><button type="button" class="ws-word-link" data-speak="${esc(r.word)}">${esc(r.word)}</button></td>
          <td class="muted small">${esc(r.phonetic)}</td>
          <td>${esc(r.meaning)}</td>
          <td>${(r.roles || []).map((x) => `<span class="wq-role ${x}">${x === "new" ? "新学" : "复习"}</span>`).join("")}</td>
          <td class="muted small">${esc([...(r.new_dates || []), ...(r.review_dates || [])].filter((v, i, a) => a.indexOf(v) === i).join("、"))}</td>
          <td>${Object.prototype.hasOwnProperty.call(ans, r.word) ? (ans[r.word] ? '<span class="badge ok">答对</span>' : '<span class="badge warn">答错</span>') : '<span class="badge off">未测</span>'}</td>
        </tr>`).join("") || `<tr><td colspan="6" class="empty">没有符合条件的单词</td></tr>`}
      </tbody></table>`;
    $$("[data-speak]").forEach((b) => b.addEventListener("click", () => wsSpeak(b.dataset.speak)));
  };
  $("#wqListSearch").addEventListener("click", () => { wq.listQ = $("#wqListQ").value.trim(); load(); });
  $("#wqListQ").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#wqListSearch").click(); });
  $("#wqListScope").addEventListener("change", load);
  load();
}

async function wqArchive() {
  if (wq.archived || !wq.session) { closeWeeklyQuiz(); return; }
  try {
    const r = await api("/api/wordquiz/finish", {
      method: "POST",
      body: JSON.stringify({ task_id: wq.taskId, week_start: wq.session.week_start }),
    });
    wq.archived = true;
    toast("周测结果已写入执行归档");
    loadTasks();
    closeWeeklyQuiz();
  } catch (e) { toast("归档失败：" + e.message); }
}

(async function init() {
  initTheme();
  launchSplash();
  try {
    await loadMeta();
    await loadTasks();
    refreshRecordExportLinks();
    const initial = location.hash.slice(1);
    if (["tasks", "archive", "records", "stats", "databases"].includes(initial)) activateTab(initial, false);
    else { setPageChrome("tasks"); moveSegPill(false); }
  } catch (e) { toast("初始化失败：" + e.message); }
  // 每 20 秒同步一次下次执行时刻，让每小时任务的卡片时间随调度自动变化
  setInterval(refreshTaskClocks, 20000);
})();

/* ============================================================
   归档筛选栏：自定义下拉与日历弹层（统一玻璃质感，替代原生弹层）
   ============================================================ */
(function initProFilters() {
  const bars = [...document.querySelectorAll(".filters-pro")];
  const layer = document.getElementById("proPopLayer");
  if (!bars.length || !layer) return;
  let active = null;
  const pad = (n) => String(n).padStart(2, "0");
  const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

  function labelOf(field) {
    return (field.querySelector(":scope > span")?.textContent || "").trim() || "筛选";
  }
  function textOf(native) {
    if (native.tagName === "SELECT") {
      const opt = native.options[native.selectedIndex];
      return opt ? opt.textContent : "";
    }
    return native.value ? native.value.replaceAll("-", " / ") : "年 / 月 / 日";
  }
  function sync(trigger, native) {
    const val = trigger.querySelector(".pro-val");
    if (!val) return;
    val.textContent = textOf(native);
    val.classList.toggle("placeholder", !native.value);
  }
  function close() {
    if (!active) return;
    active.pop.remove();
    active.field.classList.remove("pro-open");
    active = null;
  }
  function place(pop, trigger) {
    const r = trigger.getBoundingClientRect();
    const w = pop.offsetWidth || 220;
    const h = pop.offsetHeight || 240;
    let left = r.left;
    let top = r.bottom + 8;
    if (left + w > window.innerWidth - 12) left = window.innerWidth - w - 12;
    if (top + h > window.innerHeight - 12) top = Math.max(12, r.top - h - 8);
    pop.style.left = Math.max(12, left) + "px";
    pop.style.top = top + "px";
  }
  function makePop(title, icon) {
    const pop = document.createElement("div");
    pop.className = "pro-pop";
    pop.addEventListener("click", (e) => e.stopPropagation());
    const head = document.createElement("div");
    head.className = "pro-pop-title";
    head.innerHTML = `<svg class="ic"><use href="#${icon}"/></svg>${esc(title)}`;
    pop.appendChild(head);
    return pop;
  }
  function buildOptions(native, trigger) {
    const pop = makePop(labelOf(trigger.closest(".field")), "ic-stack");
    const box = document.createElement("div");
    box.className = "pro-options";
    [...native.options].forEach((o) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "pro-option" + (o.value === native.value ? " selected" : "");
      b.innerHTML = `<i class="pro-dot"></i><span>${esc(o.textContent)}</span><svg class="ic pro-tick"><use href="#ic-check"/></svg>`;
      b.addEventListener("click", (e) => {
        e.stopPropagation();
        native.value = o.value;
        native.dispatchEvent(new Event("change", { bubbles: true }));
        sync(trigger, native);
        close();
      });
      box.appendChild(b);
    });
    pop.appendChild(box);
    return pop;
  }
  function buildCalendar(native, trigger) {
    const pop = makePop(labelOf(trigger.closest(".field")), "ic-calendar");
    let cur = native.value ? new Date(native.value + "T00:00:00") : new Date();
    cur = new Date(cur.getFullYear(), cur.getMonth(), 1);
    const commit = (value) => {
      native.value = value;
      native.dispatchEvent(new Event("change", { bubbles: true }));
      sync(trigger, native);
      close();
    };
    function render() {
      const y = cur.getFullYear(), m = cur.getMonth();
      const startDow = (new Date(y, m, 1).getDay() + 6) % 7;
      const days = new Date(y, m + 1, 0).getDate();
      const prevDays = new Date(y, m, 0).getDate();
      const today = iso(new Date());
      let cells = "";
      for (let i = 0; i < startDow; i += 1) {
        cells += `<button class="pro-cal-day outside" disabled>${prevDays - startDow + 1 + i}</button>`;
      }
      for (let d = 1; d <= days; d += 1) {
        const v = `${y}-${pad(m + 1)}-${pad(d)}`;
        const cls = ["pro-cal-day"];
        if (v === today) cls.push("today");
        if (v === native.value) cls.push("selected");
        cells += `<button class="${cls.join(" ")}" data-v="${v}">${d}</button>`;
      }
      const rest = (7 - ((startDow + days) % 7)) % 7;
      for (let i = 1; i <= rest; i += 1) cells += `<button class="pro-cal-day outside" disabled>${i}</button>`;
      pop.querySelectorAll(".pro-cal, .pro-cal-foot").forEach((n) => n.remove());
      const cal = document.createElement("div");
      cal.className = "pro-cal";
      cal.innerHTML = `
        <div class="pro-cal-head">
          <span class="pro-cal-month">${y} 年 ${pad(m + 1)} 月</span>
          <div class="pro-cal-nav">
            <button type="button" data-step="-1" title="上个月"><svg class="ic" style="transform:rotate(180deg)"><use href="#ic-chevron"/></svg></button>
            <button type="button" data-step="1" title="下个月"><svg class="ic"><use href="#ic-chevron"/></svg></button>
          </div>
        </div>
        <div class="pro-cal-grid">
          ${["一", "二", "三", "四", "五", "六", "日"].map((d) => `<span class="pro-cal-dow">${d}</span>`).join("")}
          ${cells}
        </div>
        <div class="pro-cal-foot">
          <button type="button" data-act="clear">清除</button>
          <button type="button" data-act="today">今天</button>
        </div>`;
      pop.appendChild(cal);
      cal.querySelectorAll("[data-step]").forEach((b) => b.addEventListener("click", (e) => {
        e.stopPropagation();
        cur = new Date(cur.getFullYear(), cur.getMonth() + Number(b.dataset.step), 1);
        render();
        place(pop, trigger);
      }));
      cal.querySelectorAll(".pro-cal-day[data-v]").forEach((b) => b.addEventListener("click", (e) => {
        e.stopPropagation();
        commit(b.dataset.v);
      }));
      cal.querySelector('[data-act="clear"]').addEventListener("click", (e) => { e.stopPropagation(); commit(""); });
      cal.querySelector('[data-act="today"]').addEventListener("click", (e) => { e.stopPropagation(); commit(today); });
    }
    render();
    return pop;
  }
  function open(native, trigger) {
    if (active && active.native === native) { close(); return; }
    close();
    const field = trigger.closest(".field");
    const pop = native.type === "date" ? buildCalendar(native, trigger) : buildOptions(native, trigger);
    layer.appendChild(pop);
    active = { native, field, pop };
    field.classList.add("pro-open");
    place(pop, trigger);
  }

  bars.forEach((bar) => bar.querySelectorAll(".field select, .field input[type='date']").forEach((native) => {
    native.classList.add("pro-native");
    const trigger = document.createElement("button");
    trigger.type = "button";
    trigger.className = "pro-trigger";
    trigger.innerHTML = '<span class="pro-val"></span>';
    trigger.setAttribute("aria-label", labelOf(native.closest(".field")));
    native.parentNode.appendChild(trigger);
    sync(trigger, native);
    trigger.addEventListener("click", (e) => { e.stopPropagation(); open(native, trigger); });
    native.addEventListener("change", () => sync(trigger, native));
    new MutationObserver(() => sync(trigger, native)).observe(native, { childList: true });
  }));
  document.addEventListener("click", close);
  window.addEventListener("resize", close);
  window.addEventListener("scroll", close, true);
})();

/* ============================================================
   拖拽排序：不透明水滴影像 + 液态融合光晕（替代半透明重影）
   ============================================================ */
(function initMergeDrag() {
  const grid = document.getElementById("taskGrid");
  const layer = document.getElementById("dropletLayer");
  if (!grid || !layer) return;
  let blob = null;
  grid.addEventListener("dragstart", (e) => {
    const row = e.target.closest(".task-row");
    if (!row) return;
    const ghost = document.createElement("div");
    ghost.className = "drag-ghost";
    ghost.innerHTML = `<b>${esc(row.querySelector(".tr-title h3")?.textContent || "")}</b><span>下次执行 ${esc(row.querySelector(".tr-time-num")?.textContent || "")}</span>`;
    document.body.appendChild(ghost);
    try { e.dataTransfer.setDragImage(ghost, 40, 26); } catch (_) {}
    setTimeout(() => ghost.remove(), 80);
    blob = document.createElement("span");
    blob.className = "merge-blob";
    layer.appendChild(blob);
    const r = row.getBoundingClientRect();
    blob.style.left = (r.left + r.width / 2) + "px";
    blob.style.top = (r.top + r.height / 2) + "px";
  });
  grid.addEventListener("dragover", (e) => {
    const target = e.target.closest(".task-row");
    $$("#taskGrid .task-row").forEach((r) => r.classList.toggle("merge-target", r === target && r !== draggedTaskRow));
    if (!blob || !e.clientX) return;
    blob.style.left = e.clientX + "px";
    blob.style.top = e.clientY + "px";
    const stretch = target && target !== draggedTaskRow ? 0.42 : 0.12;
    blob.style.transform = `scale(${1 + stretch}, ${1 - stretch * 0.3})`;
  });
  function finish() {
    if (blob) {
      const b = blob;
      b.classList.add("fade");
      setTimeout(() => b.remove(), 280);
      blob = null;
    }
    $$("#taskGrid .task-row").forEach((r) => r.classList.remove("merge-target"));
  }
  grid.addEventListener("drop", finish);
  grid.addEventListener("dragend", finish);
})();
