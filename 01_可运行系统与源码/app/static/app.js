const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));

let state = { conversations: [], selectedConv: null, tasks: [], meta: null };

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

const REPEAT_LABELS = { daily: "每天", weekly: "每周", monthly: "每月", once: "一次性" };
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

/* ---------- 导航 ---------- */
function activateTab(name, remember = true) {
  const tab = $$(".tab").find((t) => t.dataset.tab === name) || $$(".tab")[0];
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
  $$('input[name="instruction"]').forEach((e) => e.value = t.default_instruction);
  $$('input[name="time_of_day"]').forEach((e) => e.value = t.default_time);
  $$('textarea[name="source_config"]').forEach((e) => e.value = JSON.stringify(t.default_source_config, null, 2));
}

/* ---------- 对话 ---------- */
async function loadConversations() {
  const data = await api("/api/conversations");
  state.conversations = data.items;
  const list = $("#convList");
  list.innerHTML = data.items.length ? data.items.map((c) => `
    <div class="conv-item ${c.id === state.selectedConv ? "active" : ""}" data-id="${c.id}">
      <strong>${esc(fmtTime(c.title))}</strong>
      <span>${c.mode === "fixed" ? "固定对话" : c.mode === "new" ? "单次执行" : "手动对话"} · ${c.message_count} 条消息</span>
    </div>`).join("") : `<div class="empty">暂无对话</div>`;
  $$(".conv-item").forEach((el) => el.addEventListener("click", () => selectConversation(el.dataset.id)));
  const convSel = $("#conversationSelect");
  convSel.innerHTML = `<option value="">自动创建固定对话</option>` + data.items
    .filter((c) => c.mode === "fixed")
    .map((c) => `<option value="${c.id}">${esc(fmtTime(c.title))}</option>`).join("");

  if (!state.selectedConv && data.items.length) await selectConversation(data.items[0].id);
}

async function selectConversation(id) {
  state.selectedConv = id;
  const conv = state.conversations.find((c) => c.id === id);
  $("#convTitle").textContent = fmtTime(conv?.title) || "对话";
  $("#convSubtitle").textContent = conv?.mode === "fixed" ? "多个任务可共用此对话，结果按任务与时刻标注" : "每次执行新建的独立对话";
  await Promise.all([loadMessages(id), loadConvTaskCards(id)]);
  loadConversations();
}

async function loadMessages(id) {
  const data = await api(`/api/conversations/${id}/messages?limit=200`);
  const box = $("#messages");
  box.innerHTML = data.items.length ? data.items.map((m) => {
    let meta = {};
    try { meta = JSON.parse(m.metadata_json || "{}"); } catch (_) {}
    return `<div class="msg ${m.role}">
      <div class="msg-meta">
        <span class="tag">${m.role === "assistant" ? esc(meta.task_name || "任务结果") : "我"}</span>
        ${meta.scheduled_at ? `<span class="tag">计划 ${esc(fmtTime(meta.scheduled_at))}</span>` : ""}
        <span>${esc(fmtTime(m.created_at))}</span>
      </div>
      <div>${m.role === "assistant" ? renderMarkdown(m.content) : esc(m.content)}</div>
    </div>`;
  }).join("") : `<div class="empty">该对话还没有消息。任务执行结果会自动投递到这里。</div>`;
  box.scrollTop = box.scrollHeight;
  const lastMsg = box.lastElementChild;
  if (lastMsg && lastMsg.offsetHeight > box.clientHeight - 24) {
    // 长结果从这条消息的顶部开始阅读；用视口矩形计算，避免 offsetParent 不是滚动容器时算错
    const boxRect = box.getBoundingClientRect();
    const msgRect = lastMsg.getBoundingClientRect();
    box.scrollTop += msgRect.top - boxRect.top - 8;
  }
}

async function loadConvTaskCards(id) {
  const data = await api("/api/tasks");
  state.tasks = data.items;
  const bound = data.items.filter((t) => t.conversation_id === id && t.conversation_mode === "fixed");
  $("#taskCardStrip").innerHTML = bound.length ? bound.map((t) => `
    <div class="mini-card">
      <h4>${esc(t.name)}</h4>
      <p><span class="status-dot" style="background:${t.status === "enabled" ? "var(--ok)" : "var(--line-strong)"}"></span>${t.status === "enabled" ? "已启用" : "已停用"}</p>
      <p>下次：${esc(fmtTime(t.next_run_at))}</p>
      <p>最近：${esc(t.last_status ? statusLabel(t.last_status) : "暂无")}</p>
    </div>`).join("") : `<div class="strip-empty">该对话未绑定固定任务</div>`;
}

$("#sendMessage").addEventListener("click", async () => {
  if (!state.selectedConv) return toast("请先选择对话");
  const input = $("#messageInput");
  if (!input.value.trim()) return;
  try {
    await api(`/api/conversations/${state.selectedConv}/messages`, { method: "POST", body: JSON.stringify({ content: input.value }) });
    input.value = "";
    loadMessages(state.selectedConv);
  } catch (e) { toast(e.message); }
});
$("#refreshConv").addEventListener("click", loadConversations);
$("#newConvBtn").addEventListener("click", async () => {
  const c = await api("/api/conversations", { method: "POST", body: JSON.stringify({ title: `手动对话-${new Date().toLocaleTimeString()}`, mode: "manual" }) });
  await loadConversations();
  selectConversation(c.id);
});

/* ---------- 任务 ---------- */
async function loadTasks() {
  const data = await api("/api/tasks");
  state.tasks = data.items;
  $("#taskGrid").innerHTML = data.items.length ? data.items.map((t) => `
    <div class="task-card">
      <h3>${esc(t.name)}</h3>
      <div>
        <span class="badge type">${typeLabel(t.type)}</span>
        <span class="badge">${esc(repeatLabel(t.repeat_type))}</span>
        <span class="badge ${t.status === "enabled" ? "" : "off"}">${t.status === "enabled" ? "运行中" : t.status}</span>
      </div>
      <dl>
        <dt>执行时刻</dt><dd>${esc(t.time_of_day)} · ${esc(t.timezone)}</dd>
        <dt>有效期</dt><dd>${esc(t.start_date)} ~ ${esc(t.end_date)}</dd>
        <dt>对话模式</dt><dd>${t.conversation_mode === "fixed" ? "持续使用指定对话" : "每次执行新建对话"}</dd>
        <dt>下次执行</dt><dd>${esc(fmtTime(t.next_run_at))}</dd>
        <dt>最近状态</dt><dd class="status ${statusClass(t.last_status || "")}">${esc(t.last_status ? statusLabel(t.last_status) : "暂无")}</dd>
      </dl>
      <div class="card-actions">
        ${t.status === "enabled"
          ? `<button class="btn small" data-act="disable" data-id="${t.id}">停用</button>`
          : `<button class="btn small" data-act="enable" data-id="${t.id}">启用</button>`}
        <button class="btn small" data-act="edit" data-id="${t.id}">编辑</button>
        <button class="btn small" data-act="run" data-id="${t.id}">立即执行</button>
        <button class="btn small danger" data-act="delete" data-id="${t.id}">删除</button>
      </div>
    </div>`).join("") : `<div class="empty">还没有任务，点击“新建任务”开始配置。</div>`;
  const meta = $("#taskMeta");
  if (meta) {
    const on = data.items.filter((t) => t.status === "enabled").length;
    meta.textContent = `共 ${data.items.length} 个任务 · ${on} 个启用`;
  }
  $$("#taskGrid [data-act]").forEach((btn) => btn.addEventListener("click", () => taskAction(btn.dataset.act, btn.dataset.id, btn)));
}

async function taskAction(act, id, anchor) {
  try {
    if (act === "edit") return openTaskModal(state.tasks.find((t) => t.id === id));
    if (act === "delete") {
      if (!confirm("删除后停止后续触发，但保留历史结果。确认删除？")) return;
      await api(`/api/tasks/${id}`, { method: "DELETE" });
    } else if (act === "run") {
      if (anchor) launchDroplet(anchor);
      await api(`/api/tasks/${id}/run`, { method: "POST" });
      toast("已加入执行队列");
      setTimeout(() => loadTasks(), 1200);
    } else {
      await api(`/api/tasks/${id}/status?status=${act}`, { method: "POST" });
    }
    loadTasks();
  } catch (e) { toast(e.message); }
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
      if (k === "source_config") el.value = JSON.stringify(v, null, 2);
      else el.value = v ?? "";
    }
  }
}
$("#addTaskBtn").addEventListener("click", () => openTaskModal(null));
$("#addTaskFromChat").addEventListener("click", () => openTaskModal(null));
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
    loadConversations();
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
      <td class="status ${statusClass(ex.status)}">${esc(statusLabel(ex.status))}
        ${ex.status === "success" && ex.finished_at ? `<br/><span class="done-stamp">完成于 ${esc(fmtTime(ex.finished_at).slice(-5))}</span>` : ""}</td>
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
    ["对话数", s.conversations], ["消息数", s.messages], ["失败执行", s.failed_executions],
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

/* ---------- 时钟 ---------- */
function tick() {
  $("#clock").textContent = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" }).format(new Date());
  $("#clock").title = "Asia/Shanghai";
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
  loadRecords(0);
});
$("#recPrev").addEventListener("click", () => loadRecords(Math.max(0, recState.offset - recState.limit)));
$("#recNext").addEventListener("click", () => loadRecords(recState.offset + recState.limit));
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
  chat: ["对话", "任务结果按任务名与计划时刻标注"],
  tasks: ["任务", "按时刻表管理任务的添加、启停与状态"],
  archive: ["归档", "按任务、日期与状态筛选，可预览与导出"],
  records: ["执行记录", "输入、输出、状态与错误留痕，可编辑总结与标签"],
  stats: ["统计", "调度成功率、归档完整率与消息规模"],
};

function setPageChrome(key) {
  const pair = PAGE_CHROME[key] || PAGE_CHROME.chat;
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

(async function init() {
  initTheme();
  launchSplash();
  try {
    await loadMeta();
    await loadConversations();
    await loadTasks();
    refreshRecordExportLinks();
    const initial = location.hash.slice(1);
    if (["tasks", "archive", "records", "stats"].includes(initial)) activateTab(initial, false);
    else { setPageChrome("chat"); moveSegPill(false); }
  } catch (e) { toast("初始化失败：" + e.message); }
})();
