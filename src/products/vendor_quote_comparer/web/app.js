import { $, action, api as call, busy, el, say, showUser } from "/static/common.js";

const BASE = "/vendor-quote-comparer/comparisons";
const api = (path = "", ...rest) => call(BASE + path, ...rest);
const POLL_MS = 1200, PAGE = 50;
const CURRENCIES = ["USD", "EUR", "GBP", "CAD", "AUD", "NZD", "SGD", "HKD", "CHF", "SEK", "NOK", "DKK", "PLN", "CZK", "HUF", "RON", "TRY", "JPY", "CNY", "INR", "BDT", "PKR", "AED", "SAR", "ZAR", "BRL", "MXN"];
const WEIGHTS = { cost: "Cost", lead_time: "Lead time", warranty: "Warranty", payment: "Payment" };
let current = null, editing = null, timer = 0, settingsVersion = 0;

const money = (amount, currency, digits) => Number(amount).toLocaleString(undefined, { style: "currency", currency, maximumFractionDigits: digits });
const number = (value) => String(Number(value));
const today = () => new Date().toLocaleDateString("en-CA");
const options = (selected) => CURRENCIES.map((c) => el("option", { value: c, textContent: c, selected: c === selected }));
const labelled = (node, label) => { node.setAttribute("aria-label", label); return node; };

// List
async function showList() {
  const list = await api(`?limit=${PAGE}`), rows = el("tbody");
  let last;
  const more = action("Show more", (e) => busy(e.target, "Loading…", async () => add(await api(`?limit=${PAGE}&before=${last}`))));
  const add = (page) => {
    rows.append(...page.map((c) => el("tr", {}, el("td", {}, el("a", { href: `#${c.id}`, textContent: c.name })), el("td", { textContent: c.quotes }), el("td", { textContent: new Date(c.created_at).toLocaleDateString() }), el("td", { textContent: c.created_by }))));
    last = page.at(-1)?.id;
    more.hidden = page.length < PAGE;
  };
  add(list);
  $("comparisons").replaceChildren(...(list.length
    ? [el("div", { className: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, ...["Comparison", "Quotes", "Added", "By"].map((textContent) => el("th", { scope: "col", textContent })))), rows)), el("div", { className: "row" }, more)]
    : [el("p", { textContent: "Nothing to compare yet. List what you need, then paste each vendor's quote. Pack sizes, delivery, tax and payment terms are put on the same basis." }), el("a", { href: "#new", textContent: "Start the first comparison" })]));
}

// New comparison
function parseNeeds(text) {
  return text.split("\n").filter((l) => l.trim()).map((line) => {
    const parts = line.split(",").map((p) => p.trim()), unit = parts.pop(), quantity = parts.pop(), name = parts.join(", ");
    if (/,\s*\d{1,3}\s*,\s*\d{3}\s*,/.test(line)) throw new Error(`Write quantities without a comma, such as 5000. Check this line: ${line.trim()}`);
    if (!name || !(Number(quantity) > 0)) throw new Error(`Write “name, quantity, unit”. This line is different: ${line.trim()}`);
    return { name, quantity, unit };
  });
}
$("new-form").elements.currency.append(...options("USD"));
$("new-form").onsubmit = (e) => {
  e.preventDefault();
  const form = e.target, f = form.elements;
  busy(e.submitter, "Saving…", async () => {
    const created = await api("", "POST", { name: f.name.value, currency: f.currency.value, needs: parseNeeds(f.needs.value) });
    form.reset();
    location.hash = created.id;
  });
};

// One comparison
async function openComparison(id) {
  current = await api(`/${id}`);
  closeQuoteForm();
  renderResult();
  renderSettings();
}
function follow() {
  clearTimeout(timer);
  if (!current?.quotes.some((q) => q.status === "reading")) return;
  const id = current.id;
  timer = setTimeout(async () => {
    try {
      const fresh = await api(`/${id}`);
      if (current?.id !== id) return;
      current = fresh; renderResult();
    } catch (e) { say(e.message, true); follow(); }
  }, POLL_MS);
}
function update(fresh) { current = fresh; renderResult(); }

function renderResult() {
  const c = current, all = [...c.ranked, ...c.not_ranked], best = c.ranked[0], reading = c.quotes.filter((q) => q.status === "reading");
  $("name").textContent = c.name;
  $("needs").textContent = "You need: " + c.needs.map((n) => `${number(n.quantity)} ${n.unit} ${n.name}`).join("; ");
  $("export").href = `/api/v1${BASE}/${c.id}/export.csv`;
  $("export").hidden = !all.length;
  const parts = [];
  if (!c.quotes.length) parts.push(el("p", { className: "note", textContent: "Add the first quote to start." }));
  if (reading.length) parts.push(el("p", { className: "note", textContent: `Reading ${reading.map((q) => q.vendor).join(", ")}…` }));
  if (all.length) parts.push(el("p", { className: "verdict", textContent: best ? `${best.vendor} ranks first with ${number(best.score)} of 100, at ${money(best.total, best.currency)}.` : "No quote can be ranked yet. See what is missing below." }), stability(c.stability), sheet(all, best));
  $("result").replaceChildren(...parts.filter(Boolean));
  renderAsks(all);
  follow();
}
function stability(s) {
  if (!s) return null;
  return el("p", { className: "soft", textContent: s.changed.length ? `Close call: ${s.changed.join("; ")}.` : `The same vendor wins when any one weight is halved or doubled. The open points below can still change the result.` });
}
const proof = (text, quote) => (quote ? el("details", {}, el("summary", { textContent: text }), el("q", { textContent: quote })) : el("div", { textContent: text }));

function sheet(all, best) {
  const row = (label, cell, className = "") => el("tr", { className }, el("th", { scope: "row", textContent: label }), ...all.map((v) => el("td", { className: v === best ? "best" : "" }, cell(v))));
  const term = (kind, unit) => (v) => (v.terms[kind] ? proof(`${number(v.terms[kind].value)} ${unit}`, v.terms[kind].evidence) : "not stated");
  const line = (need) => (v) => {
    const l = v.lines.find((x) => x.need === need.name);
    if (!l) return el("span", { className: "missing", textContent: v.missing.find((x) => x.need === need.name)?.why ?? "missing" });
    return el("div", {}, proof(money(l.cost, v.currency), l.evidence), el("small", { textContent: `${l.packs} × ${money(l.pack_price, v.currency, 4)}, ${number(l.unit_price)} per ${l.unit}` }));
  };
  const table = el("table", { className: "sheet" },
    el("thead", {}, el("tr", {}, el("th", { scope: "col", textContent: "Item" }), ...all.map((v) => el("th", { scope: "col", textContent: v.vendor })))),
    el("tbody", {}, ...current.needs.map((n) => row(`${n.name}, ${number(n.quantity)} ${n.unit}`, line(n))),
      row("Charges and terms", (v) => el("div", {}, ...v.steps.slice(1).map((s) => proof(`${s.label}: ${money(s.amount, v.currency)}`, s.evidence)), !v.steps.some((s) => s.label.startsWith("Delivery")) && el("div", { className: "missing", textContent: "Delivery: not stated" }))),
      row("Comparable total", (v) => (v.missing.length ? "incomplete" : money(v.total, v.currency)), "total"),
      row("Lead time", term("lead_days", "days")), row("Warranty", term("warranty_months", "months")),
      row("Score", (v) => (v.rank ? `${number(v.score)} (rank ${v.rank})` : "not ranked"), "total")));
  const box = el("div", { className: "scroll", tabIndex: 0 }, table);
  box.setAttribute("role", "region");
  return el("div", {}, labelled(box, "Comparison table"), el("small", { textContent: "Open an amount to see the line it came from." }));
}

function renderAsks(all) {
  $("asks").replaceChildren(...(current.quotes.length ? [el("h2", { textContent: "Ask before you sign" })] : []), ...current.quotes.map((q) => {
    const v = all.find((x) => x.vendor === q.vendor);
    const notes = v ? [...v.missing.map((m) => `${m.need}: ${m.why}`), ...v.flags, ...v.rejected.map((r) => `Rejected from the AI reading. ${r}`)] : [];
    const how = v && (v.method === "ai" ? "Read by AI. Each fact was checked against the quote." : "Read by built-in rules.");
    return el("div", {}, el("h3", { textContent: q.vendor }),
      q.error && el("p", { className: "note", textContent: v ? `The AI did not read this quote: ${q.error} The built-in rules read it instead.` : q.error }),
      notes.length ? el("ul", { className: "asks" }, ...notes.map((textContent) => el("li", { textContent }))) : v && el("p", { className: "soft", textContent: "Nothing open." }),
      el("small", { textContent: `${how ? how + " " : ""}Saved by ${q.updated_by}.` }),
      el("div", { className: "row" }, labelled(action("Edit", (e) => editQuote(e.target, q)), `Edit ${q.vendor}`), labelled(action("Remove", (e) => removeQuote(e.target, q)), `Remove ${q.vendor}`)));
  }));
}

// Quotes
function openQuoteForm(quote, text = "") {
  const f = $("quote-form").elements;
  editing = quote;
  $("quote-title").textContent = quote ? `Edit ${quote.vendor}` : "Add a quote";
  f.vendor.value = quote?.vendor ?? ""; f.vendor.readOnly = Boolean(quote);
  f.text.value = text; f.use_ai.checked = quote?.use_ai ?? false;
  $("quote-form").hidden = false;
  (quote ? f.text : f.vendor).focus();
}
function closeQuoteForm() { $("quote-form").hidden = true; $("quote-form").reset(); editing = null; }
const editQuote = (button, q) => busy(button, "Loading…", async () => openQuoteForm(q, (await api(`/${current.id}/quotes/${q.id}`)).text));
const removeQuote = (button, q) => {
  if (!confirm(`Remove the quote of ${q.vendor}?`)) return;
  busy(button, "Removing…", async () => { await api(`/${current.id}/quotes/${q.id}`, "DELETE"); update(await api(`/${current.id}`)); });
};
$("add-quote").onclick = () => openQuoteForm(null);
$("cancel-quote").onclick = closeQuoteForm;
$("quote-form").onsubmit = (e) => {
  e.preventDefault();
  const f = e.target.elements, body = { text: f.text.value, use_ai: f.use_ai.checked };
  busy(e.submitter, "Saving…", async () => {
    update(editing ? await api(`/${current.id}/quotes/${editing.id}`, "PUT", { ...body, run: editing.run }) : await api(`/${current.id}/quotes`, "POST", { ...body, vendor: f.vendor.value }));
    closeQuoteForm();
  });
};
$("delete").onclick = (e) => {
  if (!confirm(`Delete “${current.name}” and its quotes?`)) return;
  busy(e.target, "Deleting…", async () => { await api(`/${current.id}`, "DELETE"); current = null; location.hash = "list"; });
};

// Settings
function rateRow(currency, rate) {
  const select = labelled(el("select", { name: "rate-currency" }, ...options(currency).filter((o) => o.value !== current.currency)), "Currency");
  return el("div", { className: "rate" }, select,
    labelled(el("input", { name: "rate-value", type: "number", step: "any", min: "0.00000001", required: true, value: rate ? number(rate.rate) : "" }), `Value of one unit in ${current.currency}`),
    labelled(el("input", { name: "rate-date", type: "date", required: true, max: today(), value: rate?.as_of ?? "" }), "Date of this rate"));
}
function renderSettings() {
  settingsVersion = current.version; // Of the settings on the page: adding a quote also loads newer ones.
  const c = current, s = c.settings, rates = el("div", {}, ...Object.entries(s.rates).map(([k, v]) => withRemove(rateRow(k, v))));
  const slider = ([key, label]) => {
    const shown = el("output", { textContent: s.weights[key] });
    return el("label", { className: "slider" }, label, el("input", { type: "range", min: 0, max: 100, value: s.weights[key], name: key, oninput: (e) => { shown.textContent = e.target.value; } }), shown);
  };
  $("settings").replaceChildren(el("h2", { textContent: "What matters to you" }), ...Object.entries(WEIGHTS).map(slider),
    el("h3", { textContent: "Exchange rates" }), el("p", { className: "soft", textContent: `Only for quotes in another currency. Enter what one unit is worth in ${c.currency}, and the day of that rate. The app has no market rates.` }), rates,
    el("div", { className: "row" }, action("Add a rate", () => rates.append(withRemove(rateRow(c.currency === "EUR" ? "USD" : "EUR"))))),
    el("label", {}, "Yearly cost of money, %", el("input", { name: "yearly", type: "number", min: 0, max: 100, step: "0.01", required: true, value: number((s.annual_cost_of_money * 100).toFixed(2)) })),
    el("small", { textContent: "Used to value payment terms. 8% is a starting point, so set your own." }),
    el("div", { className: "row" }, el("button", { className: "main", textContent: "Update ranking" })),
    el("small", { textContent: c.settings_by ? `Last changed by ${c.settings_by}.` : "" }));
}
const withRemove = (row) => { const box = el("div", {}, row, action("Remove rate", () => box.remove(), "link")); return box; };
$("settings").onsubmit = (e) => {
  e.preventDefault();
  const f = e.target, rates = {};
  for (const row of f.querySelectorAll(".rate")) {
    const [currency, rate, day] = [...row.children].map((n) => n.value);
    if (rates[currency]) return say(`${currency} has two rates. Remove one.`, true);
    rates[currency] = { rate, as_of: day };
  }
  const weights = Object.fromEntries(Object.keys(WEIGHTS).map((k) => [k, Number(f.elements[k].value)]));
  busy(e.submitter, "Updating…", async () => {
    update(await api(`/${current.id}/settings`, "PUT", { weights, rates, annual_cost_of_money: (Number(f.elements.yearly.value) / 100).toFixed(4), version: settingsVersion }));
    renderSettings();
    return "Ranking updated.";
  });
};

async function route() {
  const hash = location.hash.slice(1) || "list", view = hash === "list" || hash === "new" ? hash : "comparison";
  clearTimeout(timer); current = null;
  for (const v of ["list", "new", "comparison"]) $(`${v}-view`).hidden = true;
  document.querySelectorAll("nav a").forEach((a) => (a.hash === `#${hash}` ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
  say("Loading…");
  try {
    if (view === "list") await showList();
    if (view === "comparison") await openComparison(encodeURIComponent(hash));
    $(`${view}-view`).hidden = false;
    say("");
  } catch (e) { say(e.message, true); }
}
addEventListener("hashchange", route);
showUser().then(route, (e) => say(e.message, true));
