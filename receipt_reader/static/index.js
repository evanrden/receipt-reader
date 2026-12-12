// The list page: upload, progress, totals, download.

const $ = (id) => document.getElementById(id);
let pollTimer = null;

async function load() {
  try {
    const { receipts } = await api("GET", "/api/receipts");
    render(receipts);
    const busy = receipts.some((r) => r.state === "waiting" || r.state === "reading");
    clearTimeout(pollTimer);
    if (busy) pollTimer = setTimeout(load, 2000);
  } catch (e) {
    showMessage($("messages"), `Can't load the receipts: ${e.message}`, "error");
  }
}

function render(receipts) {
  $("table").hidden = receipts.length === 0;
  $("summary").hidden = receipts.length === 0;
  $("empty").hidden = receipts.length > 0;

  const read = receipts.filter((r) => r.receipt);
  const toCheck = receipts.filter((r) => r.state === "check" || r.state === "failed").length;
  const waiting = receipts.filter((r) => r.state === "waiting" || r.state === "reading").length;
  $("count").textContent = receipts.length;
  $("to-check").textContent = toCheck;
  $("to-check-wrap").classList.toggle("alert", toCheck > 0);
  $("waiting").textContent = waiting;
  $("waiting-wrap").hidden = waiting === 0;
  $("grand-total").textContent = rupiah(read.reduce((sum, r) => sum + (r.receipt.total || 0), 0));
  $("download").classList.toggle("disabled", read.length === 0);

  $("rows").replaceChildren(...receipts.map(row));
}

function row(r) {
  const rec = r.receipt || {};
  const open = () => { location.href = `/receipts/${r.id}`; };
  const issue = r.state === "failed" ? r.error : r.issues.map((i) => i.message).join("\n");
  return el("tr", { class: `state-${r.state}` },
    el("td", { class: "muted" }, r.id),
    el("td", { class: "file", title: r.filename }, r.filename, pagesNote(r)),
    el("td", {}, rec.merchant || el("span", { class: "muted" }, "—")),
    el("td", {}, rec.date || el("span", { class: "muted" }, "—")),
    el("td", { class: "num" }, r.receipt ? rec.items.length : ""),
    el("td", { class: "num strong" }, rupiah(rec.total)),
    el("td", { title: issue || "" }, stateBadge(r.state),
      r.issues.length && r.state !== "reviewed" ? el("span", { class: "muted small" }, ` ${r.issues.length} issue${r.issues.length > 1 ? "s" : ""}`) : null),
    el("td", { class: "actions" },
      r.state === "failed"
        ? el("button", { type: "button", class: "secondary small", onclick: () => retry(r.id) }, "Try again")
        : el("button", { type: "button", class: "secondary small", disabled: !r.receipt, onclick: open },
            r.state === "check" ? "Review" : "Open"),
      el("button", { type: "button", class: "icon", title: "Delete", "aria-label": `Delete receipt ${r.id}`, onclick: () => remove(r) }, "🗑")));
}

function pagesNote(r) {
  if (r.pages <= 1) return null;
  const text = r.pages_read < r.pages ? ` (first ${r.pages_read} of ${r.pages} pages)` : ` (${r.pages} pages)`;
  return el("span", { class: `small ${r.pages_read < r.pages ? "warn" : "muted"}` }, text);
}

async function upload(fileList) {
  const files = [...fileList];
  if (!files.length) return;
  const form = new FormData();
  files.forEach((f) => form.append("files", f));
  $("drop").classList.add("busy");
  try {
    const { added, rejected } = await api("POST", "/api/receipts", form);
    if (added.length) showMessage($("messages"), `${added.length} receipt${added.length > 1 ? "s" : ""} added. Reading now…`);
    rejected.forEach((r) => showMessage($("messages"), `${r.filename}: ${r.reason}`, "error"));
  } catch (e) {
    showMessage($("messages"), `Upload failed: ${e.message}`, "error");
  } finally {
    $("drop").classList.remove("busy");
    $("files").value = "";
    load();
  }
}

async function retry(id) {
  try { await api("POST", `/api/receipts/${id}/retry`); } catch (e) { showMessage($("messages"), e.message, "error"); }
  load();
}

async function remove(r) {
  if (!confirm(`Delete receipt #${r.id} (${r.filename})?`)) return;
  try { await api("DELETE", `/api/receipts/${r.id}`); } catch (e) { showMessage($("messages"), e.message, "error"); }
  load();
}

async function loadSettings() {
  const { engine, engines } = await api("GET", "/api/settings");
  const select = $("engine");
  select.replaceChildren(...engines.map((e) =>
    el("option", { value: e.id, disabled: !e.available, selected: e.id === engine },
      e.label + (e.available ? "" : " (unavailable)"))));
  const hint = () => {
    const chosen = engines.find((e) => e.id === select.value);
    $("engine-hint").textContent = chosen ? chosen.hint : "";
  };
  hint();
  select.onchange = async () => {
    try {
      await api("PUT", "/api/settings", { engine: select.value });
      hint();
    } catch (e) {
      showMessage($("messages"), e.message, "error");
      select.value = engine;
    }
  };
}

// Upload by drag and drop, by click, or by keyboard
const drop = $("drop");
$("pick").onclick = () => $("files").click();
drop.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("files").click(); } };
$("files").onchange = (e) => upload(e.target.files);
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => upload(e.dataTransfer.files));
$("download").addEventListener("click", (e) => { if (e.currentTarget.classList.contains("disabled")) e.preventDefault(); });

loadSettings().catch((e) => showMessage($("messages"), `Settings: ${e.message}`, "error"));
load();
