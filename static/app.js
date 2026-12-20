"use strict";

const $ = (id) => document.getElementById(id);
const STATUS = { needs_review: "Needs review", ready: "Ready to approve", approved: "Approved", not_invoice: "Not an invoice" };
const TAB_EMPTY = {
  needs_review: "Nothing needs review. Invoices with a problem will show up here.",
  ready: "No invoices are waiting for approval.",
  approved: "No approved invoices yet.",
  all: "No invoices match your search.",
};

// ---------- helpers ----------
function workspace() {
  // A random id kept in this browser: invoices are only visible to the browser that uploaded them.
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
  const headers = { "X-Workspace": WS };
  if (opts.json) headers["Content-Type"] = "application/json";
  let r;
  try {
    r = await fetch(path, { method: opts.method || "GET", headers, body: opts.json ? JSON.stringify(opts.json) : opts.body });
  } catch {
    throw new Error("Can't reach the server. Check your internet connection and try again.");
  }
  let data = null;
  try { data = await r.json(); } catch { /* empty body */ }
  if (!r.ok) {
    const d = data && data.detail;
    throw new Error(typeof d === "string" ? d : r.status === 413 ? "That file is too large." : "Something went wrong. Try again.");
  }
  return data;
}

function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids) if (k !== null && k !== undefined && k !== false) e.append(k);
  return e;
}
const rupees = (v) => (v === null || v === undefined || v === "" ? "" :
  "₹" + Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const shortDate = (iso) => (iso ? new Date(iso + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "");
const money = (v) => Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const plural = (n, one, many) => `${n} ${n === 1 ? one : many || one + "s"}`;

function toast(text, kind = "") {
  const t = el("div", { class: "toast " + kind, text });
  $("toasts").append(t);
  setTimeout(() => t.remove(), kind === "err" ? 7000 : 4000);
}

function ask(title, text, ok) {
  const d = $("confirm");
  $("confirm-title").textContent = title;
  $("confirm-text").textContent = text;
  $("confirm-ok").textContent = ok;
  d.returnValue = "";
  d.showModal();
  return new Promise((res) => d.addEventListener("close", () => res(d.returnValue === "ok"), { once: true }));
}

// ---------- state ----------
let status = { ai: false, ttl_hours: 24, samples: {} };
let docs = [];
let tab = null;          // chosen on first load
let query = "";
let current = null;
let dirty = false;
let busy = false;

// ---------- list ----------
async function loadDocs() {
  docs = await api("/api/documents");
  if (!tab) tab = docs.some((d) => d.status === "needs_review") ? "needs_review" : docs.some((d) => d.status === "ready") ? "ready" : "all";
  renderList();
}

function matches(d) {
  if (!query) return true;
  const hay = [d.seller, d.buyer, d.invoice_number, d.filename, d.gstins, d.total != null ? String(d.total) : ""].join(" ").toLowerCase();
  return hay.includes(query);
}
function visible() {
  return docs.filter((d) => (tab === "all" || d.status === tab) && matches(d));
}

function renderList() {
  const counts = { needs_review: 0, ready: 0, approved: 0, all: docs.length };
  for (const d of docs) if (d.status in counts) counts[d.status]++;
  document.querySelectorAll("[data-tab]").forEach((b) => {
    const on = b.dataset.tab === tab;
    b.setAttribute("aria-selected", on);
    b.tabIndex = on ? 0 : -1;
    b.querySelector(".count").textContent = counts[b.dataset.tab] || "";
  });

  const empty = docs.length === 0;
  $("welcome").hidden = !empty;
  $("sheet").hidden = empty;
  document.querySelector(".list-head").hidden = empty;

  const ar = $("approve-ready");
  ar.hidden = counts.ready === 0;
  ar.textContent = `Approve all ready (${counts.ready})`;

  const exp = $("export");
  exp.textContent = counts.approved ? `Export approved (${counts.approved})` : "Export approved";
  exp.setAttribute("aria-disabled", counts.approved ? "false" : "true");
  exp.href = counts.approved ? `/api/export.csv?w=${encodeURIComponent(WS)}` : "#";

  const rows = visible();
  const tb = $("rows");
  tb.replaceChildren(...rows.map(row));
  $("table").hidden = rows.length === 0;
  const fe = $("filter-empty");
  fe.hidden = rows.length > 0;
  fe.textContent = query ? "No invoices match your search." : TAB_EMPTY[tab];
}

function row(d) {
  const link = el("a", { href: `#/doc/${d.id}`, class: "row-link" },
    el("span", { class: "cell-main", text: d.seller || (d.status === "not_invoice" ? "Not an invoice" : "Seller not found") }),
    el("span", { class: "cell-sub", text: d.filename }));
  const st = el("td", {}, el("span", { class: "status " + d.status, text: STATUS[d.status] }));
  if (d.status === "needs_review" && d.issues.length) st.append(el("span", { class: "issue-text", text: d.issues[0] + (d.issues.length > 1 ? ` and ${d.issues.length - 1} more` : "") }));
  const tr = el("tr", { class: d.status === "needs_review" ? "flag" : "" },
    el("td", {}, link),
    el("td", { text: d.invoice_number || "" }),
    el("td", { class: "muted", text: shortDate(d.invoice_date) }),
    el("td", { class: "num" }, el("span", { class: "amount", text: rupees(d.total) })),
    st);
  tr.addEventListener("click", (e) => { if (!e.target.closest("a")) location.hash = `#/doc/${d.id}`; });
  return tr;
}

document.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", () => { tab = b.dataset.tab; renderList(); }));
document.querySelector(".tabs").addEventListener("keydown", (e) => {
  if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
  const btns = [...document.querySelectorAll("[data-tab]")];
  const i = btns.findIndex((b) => b.dataset.tab === tab) + (e.key === "ArrowRight" ? 1 : -1);
  const next = btns[(i + btns.length) % btns.length];
  tab = next.dataset.tab;
  renderList();
  next.focus();
});
$("search").addEventListener("input", (e) => {
  query = e.target.value.trim().toLowerCase();
  if (query && tab !== "all") tab = "all";
  if (location.hash.startsWith("#/doc/")) location.hash = "#/";
  renderList();
});
$("export").addEventListener("click", (e) => {
  if ($("export").getAttribute("aria-disabled") === "true") { e.preventDefault(); toast("Approve an invoice first. Only approved invoices are exported."); }
});
$("approve-ready").addEventListener("click", async () => {
  const n = docs.filter((d) => d.status === "ready").length;
  if (!(await ask(`Approve ${plural(n, "invoice")}?`, "Every check passed on these invoices. They will be included in the export.", "Approve all"))) return;
  try {
    const r = await api("/api/documents/approve-ready", { method: "POST" });
    toast(`${plural(r.approved, "invoice")} approved.`);
    tab = "approved";
    await loadDocs();
  } catch (e) { toast(e.message, "err"); }
});

// ---------- upload ----------
async function upload(items) {
  if (busy) { toast("Still reading the last upload. Try again in a moment."); return; }
  busy = true;
  const bar = $("progress");
  bar.hidden = false;
  if (location.hash.startsWith("#/doc/")) location.hash = "#/";
  let last = null, failed = 0;
  const done = [];
  for (const [i, it] of items.entries()) {
    $("progress-text").textContent = `Reading ${it.label || it.name}${items.length > 1 ? ` (${i + 1} of ${items.length})` : ""}…`;
    try {
      if (it.sample) last = await api(`/api/samples/${encodeURIComponent(it.sample)}`, { method: "POST" });
      else {
        const fd = new FormData();
        fd.append("file", it);
        last = await api("/api/documents", { method: "POST", body: fd });
      }
      done.push(last);
    } catch (e) {
      failed++;
      toast(`${it.label || it.name}: ${e.message}`, "err");
    }
  }
  bar.hidden = true;
  busy = false;
  const review = done.filter((d) => d.status === "needs_review").length;
  tab = review ? "needs_review" : done.some((d) => d.status === "ready") ? "ready" : "all";
  await loadDocs();
  if (done.length === 1 && items.length === 1) location.hash = `#/doc/${last.id}`;
  else if (done.length) toast(`${plural(done.length, "invoice")} read${review ? `, ${review} need${review === 1 ? "s" : ""} review` : ""}.${failed ? ` ${failed} couldn't be read.` : ""}`);
}

$("file").addEventListener("change", (e) => { if (e.target.files.length) upload([...e.target.files]); e.target.value = ""; });
$("try-samples").addEventListener("click", () => upload(Object.entries(status.samples).map(([sample, label]) => ({ sample, label }))));

// Drop files anywhere on the page.
let dragDepth = 0;
const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
window.addEventListener("dragenter", (e) => { if (!hasFiles(e)) return; e.preventDefault(); dragDepth++; $("drop-overlay").hidden = false; });
window.addEventListener("dragover", (e) => { if (hasFiles(e)) e.preventDefault(); });
window.addEventListener("dragleave", (e) => { if (!hasFiles(e)) return; if (--dragDepth <= 0) { dragDepth = 0; $("drop-overlay").hidden = true; } });
window.addEventListener("drop", (e) => {
  if (!hasFiles(e)) return;
  e.preventDefault();
  dragDepth = 0;
  $("drop-overlay").hidden = true;
  if (e.dataTransfer.files.length) upload([...e.dataTransfer.files]);
});

// ---------- one invoice ----------
async function openDoc(id) {
  try {
    showDoc(await api(`/api/documents/${id}`));
  } catch (e) {
    toast(e.message, "err");
    location.hash = "#/";
  }
}

function neighbours(id) {
  let list = visible();
  if (!list.some((d) => d.id === id)) list = docs;
  const i = list.findIndex((d) => d.id === id);
  return { list, i };
}

function showDoc(d, pressed = false) {
  current = d;
  setDirty(false);
  $("list-view").hidden = true;
  $("doc-view").hidden = false;
  document.title = `${d.fields.seller_name.value || d.filename}: Document Intelligence`;

  // pager
  const { list, i } = neighbours(d.id);
  $("pager-text").textContent = i >= 0 ? `${i + 1} of ${list.length}` : "";
  $("prev").disabled = i <= 0;
  $("next").disabled = i < 0 || i >= list.length - 1;

  // document
  $("d-file").textContent = d.filename;
  const src = `/api/documents/${d.id}/file?w=${encodeURIComponent(WS)}`;
  $("view-file").replaceChildren(d.mime === "application/pdf"
    ? el("iframe", { src: src + "#view=FitH&toolbar=0", title: "The uploaded invoice" })
    : el("img", { src, alt: "The uploaded invoice" }));
  $("view-text").textContent = d.text || "No text could be read from this document.";
  showText(false);

  // stamp
  const stamp = $("stamp");
  stamp.hidden = d.status !== "approved";
  stamp.classList.remove("pressed");
  if (d.approved_at) $("stamp-date").textContent = new Date(d.approved_at).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
  if (pressed && !stamp.hidden) { void stamp.offsetWidth; stamp.classList.add("pressed"); }

  // title
  $("d-title").textContent = d.fields.seller_name.value || d.filename;
  $("d-summary").textContent = d.summary || "";
  $("d-summary").hidden = !d.summary;
  const st = $("d-status");
  st.className = "status " + d.status;
  st.textContent = STATUS[d.status] + (d.status === "approved" && d.approved_with_failures ? " with problems" : "");

  $("d-notes").replaceChildren(...[d.read_note, ...d.notes].filter(Boolean).map((n) => el("p", { class: "note", text: n })));
  renderIssues(d);

  $("doc-type").replaceChildren(...Object.entries(d.doc_types).map(([k, v]) => el("option", { value: k, text: v })));
  $("doc-type").value = d.doc_type;
  const isInvoice = d.doc_type === "invoice";
  $("invoice-fields").hidden = !isInvoice;

  renderFields(d);
  $("items").replaceChildren();
  for (const it of d.items) addItemRow(it);

  $("history").replaceChildren(...d.history.map((h) =>
    el("li", { text: `${new Date(h.at * 1000).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}: ${h.what}` })));

  // actions
  const approve = $("approve");
  approve.hidden = !isInvoice || d.status === "approved";
  approve.textContent = d.status === "needs_review" ? "Approve anyway" : "Approve";
  approve.classList.toggle("primary", d.status !== "needs_review");
  $("next-after").hidden = true;
  $("save-msg").textContent = "";
  $("save-msg").className = "save-msg";
  window.scrollTo(0, 0);
}

function renderIssues(d) {
  const box = $("issues");
  box.replaceChildren();
  if (d.doc_type !== "invoice") return;
  const fails = d.checks.filter((c) => c.status === "fail");
  const warns = d.checks.filter((c) => c.status === "warn");
  const passed = d.checks.filter((c) => c.status === "pass");
  const item = (c) => el("li", {}, el("button", { type: "button", onclick: () => focusCheck(c) },
    el("span", { class: "t", text: c.problem || c.title }), el("span", { class: "d", text: c.detail })));
  if (fails.length) {
    box.append(el("div", { class: "issues" }, el("h2", { text: fails.length === 1 ? "1 thing to check" : `${fails.length} things to check` }), el("ul", {}, ...fails.map(item))));
  }
  if (warns.length) {
    box.append(el("div", { class: "issues warn" }, el("h2", { text: "Worth a look" }), el("ul", {}, ...warns.map(item))));
  }
  if (!fails.length) {
    box.append(el("div", { class: "all-good" },
      el("span", { text: warns.length ? `${passed.length} other checks passed` : `All ${passed.length} checks passed` }),
      el("details", {}, el("summary", { text: "See what was checked" }),
        el("ul", { class: "check-list" }, ...passed.map((c) => el("li", {}, c.title, el("span", { class: "d", text: c.detail })))))));
  }
}

function focusCheck(c) {
  const key = (c.fields || [])[0];
  let target = key && document.querySelector(`#f-${key}:not([type=hidden])`);
  if (!target && ["lines", "subtotal"].includes(c.id)) target = document.querySelector("#items tr.bad input, #items input");
  if (!target && c.id === "grounded") target = document.querySelector(".field.bad input, #items tr.bad input");
  if (!target && c.id === "required") target = [...document.querySelectorAll("[data-fields] input[required]")].find((i) => !i.value);
  if (target) {
    target.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    target.focus({ preventScroll: true });
  }
}

function renderFields(d) {
  const failing = new Set(d.checks.filter((c) => c.status === "fail").flatMap((c) => c.fields || []));
  const defs = Object.fromEntries(d.field_defs.map((f) => [f.key, f]));
  document.querySelectorAll("[data-fields]").forEach((box) => {
    box.replaceChildren(...box.dataset.fields.split(" ").map((key) => {
      const def = defs[key], f = d.fields[key];
      // Hide the tax line the invoice doesn't use (CGST/SGST vs IGST), unless it has a value.
      if ((key === "igst" && f.value == null && (d.fields.cgst.value != null || d.fields.sgst.value != null)) ||
          ((key === "cgst" || key === "sgst") && f.value == null && d.fields.igst.value != null)) {
        return el("input", { type: "hidden", id: "f-" + key, name: key, value: "" });
      }
      const bad = failing.has(key) || f.found === false;
      const label = el("label", { for: "f-" + key }, def.label);
      if (def.required) label.append(el("span", { class: "req", "aria-hidden": "true", text: "*" }));
      if (f.source === "edited") label.append(el("span", { class: "tag edited", text: "Edited" }));
      if (f.found === false) label.append(el("span", { class: "tag missing", text: "Not on document" }));
      const value = f.value == null ? "" : def.kind === "money" ? money(f.value) : f.value;
      const input = el("input", {
        id: "f-" + key, name: key, value,
        type: def.kind === "date" ? "date" : "text",
        inputmode: def.kind === "money" ? "decimal" : undefined,
        spellcheck: def.kind === "text" ? undefined : "false",
        autocapitalize: def.kind === "gstin" ? "characters" : undefined,
        maxlength: def.kind === "gstin" ? "15" : undefined,
        "aria-invalid": bad ? "true" : undefined,
        required: def.required || undefined,
      });
      const wrap = el("div", { class: ["field", key === "total" ? "total" : "", bad ? "bad" : ""].join(" ").trim() }, label, input);
      input.addEventListener("input", () => { setDirty(true); wrap.classList.add("changed"); });
      if (f.evidence && f.source !== "edited") wrap.append(el("div", { class: "ev", title: f.evidence, text: `From “${f.evidence}”` }));
      return wrap;
    }));
  });
}

function addItemRow(it = {}) {
  const names = { description: "Description", quantity: "Quantity", rate: "Rate", amount: "Amount" };
  const cell = (k, num) => {
    const v = it[k] == null ? "" : num && k !== "quantity" ? money(it[k]) : it[k];
    const inp = el("input", { name: k, value: v, inputmode: num ? "decimal" : undefined, "aria-label": names[k] });
    inp.addEventListener("input", () => setDirty(true));
    return el("td", { class: num ? "num" : "" }, inp);
  };
  const tr = el("tr", { class: it.found === false ? "bad" : "" }, cell("description"), cell("quantity", true), cell("rate", true), cell("amount", true));
  tr.append(el("td", {}, el("button", { type: "button", class: "rm", "aria-label": "Remove this line", text: "×", onclick: () => { tr.remove(); setDirty(true); } })));
  $("items").append(tr);
  return tr;
}
$("add-item").addEventListener("click", () => { addItemRow().querySelector("input").focus(); setDirty(true); });
$("doc-type").addEventListener("change", () => setDirty(true));

function setDirty(on) {
  dirty = on;
  $("save").disabled = !on;
  if (on) { $("save-msg").textContent = "Unsaved changes"; $("save-msg").className = "save-msg"; }
}

function showText(on) {
  $("view-text").hidden = !on;
  $("view-file").hidden = on;
  $("toggle-text").textContent = on ? "Show document" : "Show text read";
  $("toggle-text").setAttribute("aria-pressed", on);
}
$("toggle-text").addEventListener("click", () => showText($("view-text").hidden));

function collect() {
  const fields = {};
  document.querySelectorAll("[data-fields] input").forEach((i) => { fields[i.name] = i.value.trim() || null; });
  const items = [...$("items").querySelectorAll("tr")].map((tr) => {
    const r = {};
    tr.querySelectorAll("input").forEach((i) => { r[i.name] = i.value.trim() || null; });
    return r;
  });
  return { doc_type: $("doc-type").value, fields, items };
}

async function save() {
  $("save-msg").textContent = "Saving…";
  $("save-msg").className = "save-msg";
  try {
    const d = await api(`/api/documents/${current.id}`, { method: "PUT", json: collect() });
    await loadDocs();
    showDoc(d);
    $("save-msg").textContent = d.doc_type !== "invoice" ? "Saved." : d.failed ? `Saved. ${plural(d.failed, "problem")} left.` : "Saved. Every check passes.";
    return d;
  } catch (e) {
    $("save-msg").textContent = e.message;
    $("save-msg").className = "save-msg err";
    return null;
  }
}
$("form").addEventListener("submit", (e) => { e.preventDefault(); if (dirty) save(); });

$("approve").addEventListener("click", async () => {
  let d = current;
  if (dirty) { d = await save(); if (!d) return; }
  if (d.doc_type !== "invoice" || d.status === "approved") return;
  let override = false;
  if (d.status === "needs_review") {
    const fails = d.checks.filter((c) => c.status === "fail").map((c) => c.problem || c.title);
    const ok = await ask("Approve with problems?", `${fails.join(". ")}. If you approve it anyway, the export will show it was approved with problems.`, "Approve anyway");
    if (!ok) return;
    override = true;
  }
  try {
    const done = await api(`/api/documents/${d.id}/approve`, { method: "POST", json: { override } });
    await loadDocs();
    showDoc(done, true);
    $("save-msg").textContent = "Approved. It will be in the export.";
    const next = docs.find((x) => x.id !== done.id && (x.status === "needs_review" || x.status === "ready"));
    const btn = $("next-after");
    btn.hidden = !next;
    if (next) { btn.dataset.id = next.id; btn.textContent = next.status === "needs_review" ? "Next to review" : "Next to approve"; btn.focus(); }
  } catch (e) {
    $("save-msg").textContent = e.message;
    $("save-msg").className = "save-msg err";
  }
});
$("next-after").addEventListener("click", () => { location.hash = `#/doc/${$("next-after").dataset.id}`; });

$("delete").addEventListener("click", async () => {
  const name = current.fields.seller_name.value ? `${current.fields.seller_name.value} (${current.filename})` : current.filename;
  if (!(await ask("Delete this invoice?", `${name} and everything filled in from it will be deleted. This can't be undone.`, "Delete"))) return;
  try {
    await api(`/api/documents/${current.id}`, { method: "DELETE" });
    toast("Invoice deleted.");
  } catch (e) { toast(e.message, "err"); }
  setDirty(false);
  current = null;
  await loadDocs();
  location.hash = "#/";
});

const go = (delta) => {
  const { list, i } = neighbours(current.id);
  const t = list[i + delta];
  if (t) location.hash = `#/doc/${t.id}`;
};
$("prev").addEventListener("click", () => go(-1));
$("next").addEventListener("click", () => go(1));

// ---------- routing ----------
let lastHash = location.hash;
async function route() {
  const m = location.hash.match(/^#\/doc\/([A-Za-z0-9_-]{16})$/);
  if (dirty && current && !(m && m[1] === current.id)) {
    if (!(await ask("Leave without saving?", "Your changes to this invoice haven't been saved.", "Leave"))) {
      history.replaceState(null, "", lastHash);
      return;
    }
    setDirty(false);
  }
  lastHash = location.hash;
  if (m) { await openDoc(m[1]); return; }
  current = null;
  $("doc-view").hidden = true;
  $("list-view").hidden = false;
  document.title = "Document Intelligence: invoice checking for accountants";
  renderList();
}
window.addEventListener("hashchange", route);
window.addEventListener("beforeunload", (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } });
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s" && current) { e.preventDefault(); if (dirty) save(); }
});

// ---------- privacy ----------
$("privacy-open").addEventListener("click", () => $("privacy").showModal());

// ---------- start ----------
(async () => {
  try {
    status = await api("/api/status");
    const h = status.ttl_hours;
    const span = h === 24 ? "24 hours" : h % 24 === 0 ? plural(h / 24, "day") : plural(h, "hour");
    $("ttl-note").textContent = `Invoices are deleted automatically after ${span}.`;
    document.querySelectorAll(".ttl").forEach((s) => { s.textContent = span; });
    $("privacy-ai").hidden = !status.ai;
  } catch (e) { toast(e.message, "err"); }
  try { await loadDocs(); } catch (e) { toast(e.message, "err"); }
  route();
})();
