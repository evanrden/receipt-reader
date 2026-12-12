// The review page: the photo next to what the AI read, editable, with the
// maths check re-run as you type.

const $ = (id) => document.getElementById(id);
const ID = Number(document.body.dataset.receiptId);
const form = $("form");
const MONEY = ["subtotal", "discount", "service_charge", "tax", "total", "paid", "change"];
let current = null;
let dirty = false;
let checkTimer = null;

async function load() {
  const r = await api("GET", `/api/receipts/${ID}`);
  current = r;
  $("filename").textContent = r.filename;
  showPages(r);
  if (!r.receipt) {
    form.hidden = true;
    const box = $("not-ready");
    box.hidden = false;
    box.replaceChildren(stateBadge(r.state),
      el("p", {}, r.state === "failed" ? `The AI couldn't read this receipt: ${r.error}` : "The AI is still reading this receipt…"),
      r.state === "failed" ? el("button", { type: "button", onclick: reread }, "Try again") : null);
    if (r.state !== "failed") setTimeout(load, 2000);
    return;
  }
  $("not-ready").hidden = true;
  form.hidden = false;
  fill(r.receipt);
  showIssues(r.issues, r.state);
  dirty = false;
}

function showPages(r) {
  const count = Math.max(1, r.pages_read || 1);
  $("pages").replaceChildren(...Array.from({ length: count }, (_, i) =>
    el("img", { src: `/api/receipts/${ID}/image?page=${i + 1}`, alt: `Page ${i + 1} of the uploaded receipt`, loading: "lazy" })));
  $("photo-note").textContent = (r.pages > count ? `Only the first ${count} of ${r.pages} pages were read. ` : "")
    + "Click the photo to zoom.";
}

function fill(rec) {
  for (const name of ["merchant", "date", "invoice_number"]) form.elements[name].value = rec[name] ?? "";
  for (const name of MONEY) form.elements[name].value = formatMoneyInput(rec[name]);
  $("items").replaceChildren(...rec.items.map(itemRow));
  $("summary-lines").replaceChildren(...(rec.summary_lines || []).map((l) =>
    el("li", {}, `${l.label}: ${l.amount === null ? "—" : rupiah(l.amount)}`)));
}

function itemRow(item = {}) {
  const tr = el("tr", {},
    el("td", {}, el("input", { name: "name", value: item.name ?? "", "aria-label": "Item name" })),
    el("td", { class: "num" }, el("input", { name: "quantity", class: "qty", inputmode: "decimal", value: item.quantity ?? "", "aria-label": "Quantity" })),
    el("td", { class: "num" }, el("input", { name: "unit_price", class: "money", inputmode: "numeric", value: formatMoneyInput(item.unit_price), "aria-label": "Unit price" })),
    el("td", { class: "num" }, el("input", { name: "total_price", class: "money", inputmode: "numeric", value: formatMoneyInput(item.total_price), "aria-label": "Line total" })),
    el("td", {}, el("button", { type: "button", class: "icon", title: "Remove item", "aria-label": "Remove item",
      onclick: () => { tr.remove(); changed(); } }, "×")));
  return tr;
}

// Read the form back into a Receipt; bad amounts are marked and stop the save.
function collect() {
  let bad = false;
  const money = (input) => {
    const v = parseMoney(input.value);
    const wrong = Number.isNaN(v);
    input.classList.toggle("invalid", wrong);
    bad = bad || wrong;
    return wrong ? null : v;
  };
  const text = (name) => form.elements[name].value.trim() || null;
  const items = [...$("items").rows].map((tr) => {
    const q = tr.querySelector("[name=quantity]");
    const qty = q.value.trim() === "" ? null : Number(q.value.replace(",", "."));
    q.classList.toggle("invalid", Number.isNaN(qty));
    bad = bad || Number.isNaN(qty);
    return {
      name: tr.querySelector("[name=name]").value.trim(),
      quantity: Number.isNaN(qty) ? null : qty,
      unit_price: money(tr.querySelector("[name=unit_price]")),
      total_price: money(tr.querySelector("[name=total_price]")),
    };
  }).filter((i) => i.name);
  const receipt = {
    merchant: text("merchant"), date: text("date"), invoice_number: text("invoice_number"),
    items, summary_lines: current.receipt.summary_lines || [],
  };
  for (const name of MONEY) receipt[name] = money(form.elements[name]);
  return { receipt, bad };
}

function showIssues(issues, state) {
  $("state").replaceChildren(stateBadge(state),
    el("span", { class: "muted" }, state === "reviewed" ? " Saved by you." : issues.length ? " Please check:" : " Everything adds up."));
  $("issues").replaceChildren(...issues.map((i) => el("li", {}, i.message)));
  form.querySelectorAll(".flag").forEach((n) => n.classList.remove("flag"));
  for (const issue of issues) {
    const m = /^item (\d+)$/.exec(issue.field);
    if (m) $("items").rows[Number(m[1]) - 1]?.classList.add("flag");
    else if (issue.field === "items") $("items").closest("table").classList.add("flag");
    else form.elements[issue.field]?.classList.add("flag");
  }
}

function changed() {
  dirty = true;
  $("saved").textContent = "";
  clearTimeout(checkTimer);
  checkTimer = setTimeout(async () => {
    const { receipt, bad } = collect();
    if (bad) return;
    try {
      const { issues } = await api("POST", `/api/receipts/${ID}/check`, receipt);
      showIssues(issues, issues.length ? "check" : "ok");
    } catch { /* shown on save */ }
  }, 400);
}

async function save(e) {
  e.preventDefault();
  const { receipt, bad } = collect();
  if (bad) { $("saved").textContent = "Fix the amounts marked in red first."; return; }
  try {
    const r = await api("PUT", `/api/receipts/${ID}`, receipt);
    current = r;
    dirty = false;
    showIssues(r.issues, r.state);
    $("saved").textContent = r.issues.length ? "Saved. It still doesn't add up; that's OK if the receipt itself is like that." : "Saved.";
  } catch (err) {
    $("saved").textContent = `Not saved: ${err.message}`;
  }
}

async function reread() {
  if (current?.receipt && !confirm("Read this receipt again with the AI? Your edits will be replaced.")) return;
  await api("POST", `/api/receipts/${ID}/retry`);
  load();
}

async function remove() {
  if (!confirm(`Delete receipt #${ID}?`)) return;
  await api("DELETE", `/api/receipts/${ID}`);
  location.href = "/";
}

async function setupNav() {
  const { receipts } = await api("GET", "/api/receipts");
  const ids = receipts.map((r) => r.id);
  const at = ids.indexOf(ID);
  const go = (to) => () => {
    if (dirty && !confirm("You have unsaved changes. Leave anyway?")) return;
    location.href = `/receipts/${to}`;
  };
  $("prev").disabled = at <= 0;
  $("next").disabled = at < 0 || at >= ids.length - 1;
  if (at > 0) $("prev").onclick = go(ids[at - 1]);
  if (at >= 0 && at < ids.length - 1) $("next").onclick = go(ids[at + 1]);
}

form.addEventListener("input", changed);
form.addEventListener("submit", save);
form.addEventListener("focusout", (e) => {   // tidy amounts as Indonesians write them
  if (e.target.classList?.contains("money")) {
    const v = parseMoney(e.target.value);
    if (v !== null && !Number.isNaN(v)) e.target.value = formatMoneyInput(v);
  }
});
$("add-item").onclick = () => { const tr = itemRow(); $("items").append(tr); tr.querySelector("input").focus(); changed(); };
$("reread").onclick = reread;
$("delete").onclick = remove;
$("pages").onclick = (e) => { if (e.target.tagName === "IMG") e.currentTarget.closest("figure").classList.toggle("zoomed"); };
window.addEventListener("beforeunload", (e) => { if (dirty) e.preventDefault(); });

load().catch((e) => { $("not-ready").hidden = false; $("not-ready").textContent = e.message; });
setupNav();
