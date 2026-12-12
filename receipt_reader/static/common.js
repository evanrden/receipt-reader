// Shared helpers. Everything read from a receipt is put on the page with
// textContent (never innerHTML): receipt text is written by strangers.

async function api(method, url, body) {
  const options = { method, headers: {} };
  if (body instanceof FormData) {
    options.body = body;
  } else if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const res = await fetch(url, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = Array.isArray(data.detail)
      ? data.detail.map((d) => d.msg).join("; ")
      : data.detail || res.statusText;
    throw new Error(detail);
  }
  return data;
}

// Rupiah as Indonesians write it: Rp 45.500
function rupiah(value) {
  if (value === null || value === undefined || value === "") return "";
  const sign = value < 0 ? "-" : "";
  return sign + "Rp " + Math.abs(Math.round(value)).toLocaleString("id-ID");
}

// "45.500", "45,500", "Rp 45.500" or "45500" -> 45500; "" -> null
function parseMoney(text) {
  const t = String(text ?? "").trim();
  if (!t) return null;
  const negative = /^-|^\(|-$/.test(t.replace(/rp\.?\s*/i, ""));
  const digits = t.replace(/[,.]\d{1,2}$/, "").replace(/\D/g, "");
  if (!digits) return NaN;
  return (negative ? -1 : 1) * parseInt(digits, 10);
}

function formatMoneyInput(value) {
  return value === null || value === undefined ? "" : Math.round(value).toLocaleString("id-ID");
}

// Build an element: el("td", {class: "num"}, "text", child, ...)
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "class") node.className = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

const STATES = {
  waiting: ["Waiting", "Waiting to be read"],
  reading: ["Reading…", "The AI is reading this receipt"],
  ok: ["OK", "Adds up; nothing to check"],
  check: ["Check", "Something doesn't add up"],
  reviewed: ["Reviewed", "Checked and saved by you"],
  failed: ["Failed", "The AI couldn't read it"],
};

function stateBadge(state) {
  const [label, title] = STATES[state] || [state, ""];
  return el("span", { class: `badge ${state}`, title }, label);
}

function showMessage(container, text, kind = "info") {
  const note = el("div", { class: `message ${kind}`, role: kind === "error" ? "alert" : "status" },
    el("span", {}, text),
    el("button", { type: "button", class: "close", "aria-label": "Dismiss", onclick: () => note.remove() }, "×"));
  container.append(note);
  if (kind !== "error") setTimeout(() => note.remove(), 8000);
}
