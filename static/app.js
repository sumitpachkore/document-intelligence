"use strict";

const $ = (id) => document.getElementById(id);
const STATUS = { needs_review: "Needs review", ready: "Ready to approve", approved: "Approved", not_invoice: "Not an invoice" };
const SOURCE = { ai: ["ai", "AI"], rules: ["rules", "Rules"], edited: ["edited", "You"] };
const ICON = { pass: "✓", warn: "!", fail: "✕" };

// A random id kept in this browser: documents are only visible to the workspace that uploaded them.
function workspace() {
  let w = localStorage.getItem("docs.workspace");
  if (!w || !/^[A-Za-z0-9_-]{16,64}$/.test(w)) {
    const b = crypto.getRandomValues(new Uint8Array(18));
    w = btoa(String.fromCharCode(...b)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    localStorage.setItem("docs.workspace", w);
  }
  return w;
}
const WS = workspace();

async function api(path, opts = {}) {
  const headers = { "X-Workspace": WS, ...(opts.json ? { "Content-Type": "application/json" } : {}) };
  const r = await fetch(path, { method: opts.method || "GET", headers, body: opts.json ? JSON.stringify(opts.json) : opts.body });
  let data = null;
  try { data = await r.json(); } catch { /* no body */ }
  if (!r.ok) {
    const d = data && data.detail;
    throw new Error(typeof d === "string" ? d : Array.isArray(d) ? "Some values aren't valid." : `Request failed (${r.status}).`);
  }
  return data;
}

function rupees(v) {
  if (v === null || v === undefined || v === "") return "";
  const n = Number(v);
  const dp = Number.isInteger(n) ? 0 : 2;
  return "₹" + n.toLocaleString("en-IN", { minimumFractionDigits: dp, maximumFractionDigits: dp });
}
function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v; else if (k === "text") e.textContent = v; else if (v !== undefined && v !== null) e.setAttribute(k, v);
  }
  for (const k of kids) if (k !== null && k !== undefined) e.append(k);
  return e;
}
function ask(text, ok = "OK") {
  const d = $("confirm");
  $("confirm-text").textContent = text;
  $("confirm-ok").textContent = ok;
  d.showModal();
  return new Promise((res) => d.addEventListener("close", () => res(d.returnValue === "ok"), { once: true }));
}

let docs = [];
let current = null;
let filter = "all";
let dirty = false;

// ---- status, samples ----
async function loadStatus() {
  const s = await api("/api/status");
  const b = $("ai-badge");
  b.textContent = s.ai ? "AI on" : "AI off · fixed rules only";
  b.className = "badge " + (s.ai ? "on" : "off");
  b.title = s.ai ? "Documents are read with the AI, then checked with fixed rules." : "No API key is set. Text PDFs are still read and checked; scans and photos need the AI.";
  $("privacy").textContent = (s.ai
    ? "Files are sent to the AI model to be read. On a free key the provider may use them to improve its models, so use a paid key for real invoices. "
    : "Files stay on this server. ") + `Uploads are deleted after ${s.ttl_hours} hours, or when you delete them.`;
  const list = $("sample-list");
  for (const [name, label] of Object.entries(s.samples)) {
    const btn = el("button", { type: "button", class: "btn small", text: label });
    btn.addEventListener("click", () => upload([{ sample: name, label }]));
    list.append(btn);
  }
}

// ---- queue ----
async function loadQueue() {
  docs = await api("/api/documents");
  renderQueue();
}
function renderQueue() {
  const q = $("queue");
  q.replaceChildren();
  const shown = docs.filter((d) => filter === "all" || d.status === filter);
  for (const d of shown) {
    const sub = [d.seller, d.invoice_number, d.total != null ? rupees(d.total) : null].filter(Boolean).join(" · ") || "No fields read";
    const btn = el("button", { type: "button", class: current && current.id === d.id ? "sel" : "" },
      el("span", { class: "q-name", text: d.filename }),
      el("span", { class: "status " + d.status, text: d.status === "needs_review" ? `${d.failed} to fix` : STATUS[d.status] }),
      el("span", { class: "q-sub", text: sub }));
    btn.addEventListener("click", () => open(d.id));
    q.append(el("li", {}, btn));
  }
  $("queue-empty").hidden = shown.length > 0;
  $("queue-empty").textContent = docs.length ? "No documents with this status." : "Nothing here yet. Upload an invoice or try a sample.";
  const approved = docs.filter((d) => d.status === "approved").length;
  const exp = $("export");
  exp.textContent = `Export approved (${approved})`;
  exp.href = approved ? `/api/export.csv?w=${encodeURIComponent(WS)}` : "#";
  exp.setAttribute("aria-disabled", approved ? "false" : "true");
}
document.querySelectorAll("[data-filter]").forEach((b) => b.addEventListener("click", () => {
  filter = b.dataset.filter;
  document.querySelectorAll("[data-filter]").forEach((x) => x.classList.toggle("on", x === b));
  renderQueue();
}));
$("export").addEventListener("click", (e) => {
  if ($("export").getAttribute("aria-disabled") === "true") {
    e.preventDefault();
    $("upload-msg").className = "msg";
    $("upload-msg").textContent = "Approve at least one invoice first; only approved invoices are exported.";
  }
});

// ---- upload ----
async function upload(items) {
  const msg = $("upload-msg");
  msg.className = "msg";
  let last = null;
  for (const [i, it] of items.entries()) {
    msg.textContent = `Reading ${it.label || it.name}${items.length > 1 ? ` (${i + 1} of ${items.length})` : ""}… this can take a few seconds.`;
    try {
      if (it.sample) {
        last = await api(`/api/samples/${encodeURIComponent(it.sample)}`, { method: "POST" });
      } else {
        const fd = new FormData();
        fd.append("file", it);
        last = await api("/api/documents", { method: "POST", body: fd });
      }
    } catch (e) {
      msg.className = "msg err";
      msg.textContent = `${it.label || it.name}: ${e.message}`;
      await loadQueue();
      return;
    }
  }
  msg.textContent = items.length > 1 ? `${items.length} documents read.` : "";
  await loadQueue();
  if (last) show(last);
}
$("file").addEventListener("change", (e) => { if (e.target.files.length) upload([...e.target.files]); e.target.value = ""; });
const drop = $("drop");
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => { if (e.dataTransfer.files.length) upload([...e.dataTransfer.files]); });

// ---- detail ----
async function open(id) {
  if (dirty && !(await ask("You have changes that aren't saved. Leave them?", "Leave"))) return;
  try { show(await api(`/api/documents/${id}`)); } catch (e) { await loadQueue(); alert(e.message); }
}

function show(d) {
  current = d;
  dirty = false;
  $("welcome").hidden = true;
  $("detail").hidden = false;
  $("d-name").textContent = d.filename;
  const read = { "pdf-text": "text read from the PDF", "ai-ocr": "text read by AI from the image", none: "no text could be read" }[d.text_source];
  const by = d.classified_by === "ai" ? "fields by AI" : "fields by fixed rules";
  $("d-meta").textContent = `${read} · ${by} · deleted after ${new Date(d.expires).toLocaleString()}`;
  const st = $("d-status");
  st.className = "status " + d.status;
  st.textContent = STATUS[d.status] + (d.status === "approved" && d.approved_with_failures ? " (with failed checks)" : "");
  $("d-summary").textContent = d.summary || "";
  $("d-summary").hidden = !d.summary;
  const notes = $("d-notes");
  notes.replaceChildren(...[d.read_note, ...d.notes].filter(Boolean).map((n) => el("li", { text: n })));

  // Viewer
  const src = `/api/documents/${d.id}/file?w=${encodeURIComponent(WS)}`;
  const vf = $("view-file");
  vf.replaceChildren(d.mime === "application/pdf" ? el("iframe", { src, title: "The uploaded document" }) : el("img", { src, alt: "The uploaded document" }));
  $("view-text").textContent = d.text || "No text was read from this document.";
  setView("file");

  // Checks
  const cl = $("checks");
  cl.replaceChildren();
  if (!d.checks.length) cl.append(el("li", {}, el("span", { class: "d", text: "Checks run on invoices only." })));
  const row = (c) => el("li", { class: c.status },
    el("span", { class: "ic", "aria-label": c.status === "pass" ? "passed" : c.status === "warn" ? "warning" : "failed", text: ICON[c.status] }),
    el("span", { class: "t", text: c.title }),
    el("span", { class: "d", text: c.detail }));
  const flagged = d.checks.filter((c) => c.status !== "pass").sort((a, b) => (a.status === "fail" ? -1 : 1) - (b.status === "fail" ? -1 : 1));
  const passed = d.checks.filter((c) => c.status === "pass");
  for (const c of flagged) cl.append(row(c));
  if (passed.length) {
    const det = el("details", { class: "passed" }, el("summary", { text: `${flagged.length ? "" : "All "}${passed.length} check${passed.length > 1 ? "s" : ""} passed` }), el("ul", { class: "checks" }, ...passed.map(row)));
    if (!flagged.length) det.open = false;
    cl.append(el("li", { class: "wrap" }, det));
  }
  const failedFields = new Set(d.checks.filter((c) => c.status === "fail").flatMap((c) => c.fields || []));

  // Type
  const sel = $("doc-type");
  sel.replaceChildren(...Object.entries(d.doc_types).map(([k, v]) => el("option", { value: k, text: v })));
  sel.value = d.doc_type;

  // Fields
  const box = $("fields");
  box.replaceChildren();
  for (const def of d.field_defs) {
    const f = d.fields[def.key];
    const id = "f-" + def.key;
    const label = el("label", { for: id }, def.label);
    if (def.required) label.append(el("span", { class: "req", "aria-hidden": "true", text: "*" }));
    if (SOURCE[f.source]) label.append(el("span", { class: "src " + SOURCE[f.source][0], text: SOURCE[f.source][1] }));
    if (f.found === false) label.append(el("span", { class: "flag", text: "Not in document" }));
    else if (failedFields.has(def.key)) label.append(el("span", { class: "flag", text: "Check failed" }));
    const value = f.value === null || f.value === undefined ? "" : def.kind === "money" ? Number(f.value).toFixed(2) : f.value;
    const input = el("input", {
      id, name: def.key, value,
      type: def.kind === "date" ? "date" : "text",
      inputmode: def.kind === "money" ? "decimal" : undefined,
      placeholder: def.kind === "money" ? "0.00" : "",
    });
    input.addEventListener("input", () => { dirty = true; });
    const wrap = el("div", { class: "field" + (f.found === false || failedFields.has(def.key) ? " bad" : "") }, label, input);
    if (f.evidence) wrap.append(el("div", { class: "ev", title: f.evidence, text: "From: “" + f.evidence + "”" }));
    box.append(wrap);
  }

  // Items
  const tb = $("items");
  tb.replaceChildren();
  for (const it of d.items) addItemRow(it);

  // History, actions
  $("history").replaceChildren(...d.history.map((h) => el("li", { text: `${new Date(h.at * 1000).toLocaleString()}: ${h.what}` })));
  const isInvoice = d.doc_type === "invoice";
  $("approve").hidden = !isInvoice || d.status === "approved";
  $("approve").textContent = d.status === "needs_review" ? "Approve anyway…" : "Approve";
  $("save-msg").textContent = "";
  $("save-msg").className = "msg";
  renderQueue();
}

function addItemRow(it = {}) {
  const cell = (k, num) => {
    const v = it[k] === null || it[k] === undefined ? "" : (num && k !== "quantity") ? Number(it[k]).toFixed(2) : it[k];
    const inp = el("input", { name: k, value: v, inputmode: num ? "decimal" : undefined, "aria-label": k });
    inp.addEventListener("input", () => { dirty = true; });
    return el("td", { class: num ? "num" : "" }, inp);
  };
  const rm = el("button", { type: "button", class: "rm", "aria-label": "Remove line", text: "×" });
  const tr = el("tr", { class: it.found === false ? "bad" : "" }, cell("description"), cell("quantity", true), cell("rate", true), cell("amount", true), el("td", {}, rm));
  rm.addEventListener("click", () => { tr.remove(); dirty = true; });
  $("items").append(tr);
}
$("add-item").addEventListener("click", () => { addItemRow(); dirty = true; $("items").lastElementChild.querySelector("input").focus(); });
$("doc-type").addEventListener("change", () => { dirty = true; });

function setView(v) {
  document.querySelectorAll("[data-view]").forEach((t) => { const on = t.dataset.view === v; t.classList.toggle("on", on); t.setAttribute("aria-selected", on); });
  $("view-file").hidden = v !== "file";
  $("view-text").hidden = v !== "text";
}
document.querySelectorAll("[data-view]").forEach((t) => t.addEventListener("click", () => setView(t.dataset.view)));

function collect() {
  const fields = {};
  for (const inp of $("fields").querySelectorAll("input")) fields[inp.name] = inp.value.trim() || null;
  const items = [...$("items").querySelectorAll("tr")].map((tr) => {
    const row = {};
    tr.querySelectorAll("input").forEach((i) => { row[i.name] = i.value.trim() || null; });
    return row;
  });
  return { doc_type: $("doc-type").value, fields, items };
}

async function save() {
  const msg = $("save-msg");
  msg.className = "msg";
  msg.textContent = "Checking…";
  try {
    const d = await api(`/api/documents/${current.id}`, { method: "PUT", json: collect() });
    await loadQueue();
    show(d);
    $("save-msg").textContent = d.failed ? `Saved. ${d.failed} check${d.failed > 1 ? "s" : ""} still failing.` : "Saved. All checks pass.";
    return d;
  } catch (e) {
    msg.className = "msg err";
    msg.textContent = e.message;
    return null;
  }
}
$("fields-form").addEventListener("submit", (e) => { e.preventDefault(); save(); });

$("approve").addEventListener("click", async () => {
  let d = current;
  if (dirty) { d = await save(); if (!d) return; }
  if (d.doc_type !== "invoice" || d.status === "approved") return;
  let override = false;
  if (d.status === "needs_review") {
    const fails = d.checks.filter((c) => c.status === "fail").map((c) => c.title);
    if (!(await ask(`${fails.length} check${fails.length > 1 ? "s" : ""} failed: ${fails.join("; ")}. Approve anyway? The export will mark it as approved despite failed checks.`, "Approve anyway"))) return;
    override = true;
  }
  try {
    const done = await api(`/api/documents/${d.id}/approve`, { method: "POST", json: { override } });
    await loadQueue();
    show(done);
    $("save-msg").textContent = "Approved. It will be in the CSV export.";
  } catch (e) {
    $("save-msg").className = "msg err";
    $("save-msg").textContent = e.message;
  }
});

$("delete").addEventListener("click", async () => {
  if (!(await ask(`Delete “${current.filename}” and everything read from it? This can't be undone.`, "Delete"))) return;
  try {
    await api(`/api/documents/${current.id}`, { method: "DELETE" });
  } catch (e) { alert(e.message); }
  current = null;
  dirty = false;
  $("detail").hidden = true;
  $("welcome").hidden = false;
  await loadQueue();
});

window.addEventListener("beforeunload", (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } });

(async () => {
  try { await loadStatus(); } catch { $("ai-badge").textContent = "Server not reachable"; }
  await loadQueue();
})();
