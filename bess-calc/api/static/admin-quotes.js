// quotes hook for the leads inbox (/admin): a "Tilbud" section listing the
// tenant's customer quotes with status (sendt/åbnet/accepteret/udløbet), the
// linked lead and customer questions. Served at /admin/quotes.js by
// api/quotes.py. Reads the same sessionStorage login as admin.html and stays
// hidden when the tenant has no quotes (or the feature is off).
(function () {
  "use strict";
  var section = document.getElementById("quotes-section");
  var inbox = document.getElementById("inbox");
  if (!section || !inbox) return;

  var style = document.createElement("style");
  style.textContent = [
    "#quotes-section { margin-top: 16px; }",
    "#quotes-section h2 { font-size: 1.15rem; margin: 0 0 4px; }",
    "#quotes-section .qhint { color: var(--muted); margin: 0 0 12px; font-size: .9rem; }",
    ".qbadge { display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: .85rem; font-weight: 600; }",
    ".qbadge[data-status=sent] { background: var(--s-new-bg); color: var(--s-new); }",
    ".qbadge[data-status=opened] { background: var(--s-offer-bg); color: var(--s-offer); }",
    ".qbadge[data-status=accepted] { background: var(--s-won-bg); color: var(--s-won); }",
    ".qbadge[data-status=expired] { background: var(--s-lost-bg); color: var(--s-lost); }",
    "#quotes-section details { font-size: .9rem; }",
    "#quotes-section details p { margin: 6px 0; white-space: pre-line; text-align: left; }"
  ].join("\n");
  document.head.appendChild(style);

  var nf0 = new Intl.NumberFormat("da-DK", { maximumFractionDigits: 0 });
  var df = new Intl.DateTimeFormat("da-DK", { day: "numeric", month: "short", year: "numeric" });
  var dft = new Intl.DateTimeFormat("da-DK", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  function fmt(iso, f) {
    if (!iso) return "–";
    var d = new Date(iso.length === 10 ? iso + "T12:00:00" : iso);
    return isNaN(d) ? iso : f.format(d);
  }
  function el(tag, attrs, text) {
    var e = document.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (k) { e.setAttribute(k, attrs[k]); });
    if (text != null) e.textContent = text;
    return e;
  }
  function creds() {
    try { return JSON.parse(sessionStorage.getItem("leads-admin") || "null"); } catch (e) { return null; }
  }

  function render(rows) {
    section.textContent = "";
    if (!rows.length) { section.hidden = true; return; }
    section.appendChild(el("h2", { id: "quotes-title" }, "Tilbud"));
    var counts = {};
    rows.forEach(function (r) { counts[r.status_label] = (counts[r.status_label] || 0) + 1; });
    section.appendChild(el("p", { "class": "qhint" }, Object.keys(counts).map(function (k) { return k + ": " + counts[k]; }).join(" · ") +
      ". Accept er en tilkendegivelse fra kunden – ikke en underskrevet kontrakt."));
    var wrap = el("div", { "class": "table-wrap" });
    var table = el("table", { id: "quotes-table" });
    table.appendChild(el("caption", { "class": "sr-only" }, "Tilbud sendt til kunder"));
    var head = el("tr");
    var cols = ["Oprettet", "Kunde", "Lead", "Pris inkl. moms", "Gyldig til", "Status", "Åbnet", "Accepteret af", "Spørgsmål"];
    cols.forEach(function (c) { head.appendChild(el("th", { scope: "col" }, c)); });
    var thead = el("thead"); thead.appendChild(head); table.appendChild(thead);
    var tbody = el("tbody");
    rows.forEach(function (r) {
      var tr = el("tr", { "data-quote-id": String(r.id) });
      function cell(label, value, cls) {
        var td = el("td", { "data-label": label }, value);
        if (cls) td.className = cls;
        tr.appendChild(td);
        return td;
      }
      cell("Oprettet", fmt(r.created_at, df));
      cell("Kunde", r.customer_name || "–");
      cell("Lead", r.lead_id ? "#" + r.lead_id + (r.lead_name ? " " + r.lead_name : "") : "–");
      cell("Pris inkl. moms", nf0.format(r.price_incl_vat_dkk) + " kr.", "num");
      cell("Gyldig til", fmt(r.valid_until, df));
      // Not "Status": admin.html hides td[data-label="Status"] on phones (leads show a badge elsewhere).
      var st = cell("Tilbudsstatus", null);
      st.appendChild(el("span", { "class": "qbadge", "data-status": r.status }, r.status_label));
      cell("Åbnet", r.opened_at ? fmt(r.opened_at, dft) + (r.open_count > 1 ? " (" + r.open_count + "×)" : "") : "–");
      cell("Accepteret af", r.accepted_at ? r.accepted_name + ", " + fmt(r.accepted_at, dft) : "–");
      var qc = cell("Spørgsmål", r.questions.length ? null : "–");
      if (r.questions.length) {
        var det = el("details");
        det.appendChild(el("summary", null, r.questions.length + " spørgsmål"));
        r.questions.forEach(function (q) {
          det.appendChild(el("p", null, fmt(q.created_at, dft) + " – " + (q.name ? q.name + ", " : "") + q.contact + ":\n" + q.message));
        });
        qc.appendChild(det);
      }
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    wrap.appendChild(table);
    section.appendChild(wrap);
    section.hidden = false;
  }

  var seq = 0;
  function load() {
    var c = creds();
    if (!c || !c.tenant || !c.key || inbox.hidden) { section.hidden = true; return; }
    var mine = ++seq;
    fetch("/api/v1/tenants/" + encodeURIComponent(c.tenant) + "/quotes", { headers: { "X-Leads-Key": c.key }, cache: "no-store" })
      .then(function (resp) { return resp.ok ? resp.json() : []; }, function () { return []; })
      .then(function (rows) { if (mine === seq) render(Array.isArray(rows) ? rows : []); });
  }

  new MutationObserver(function () { setTimeout(load, 0); }).observe(inbox, { attributes: true, attributeFilter: ["hidden"] });
  var refresh = document.getElementById("refresh");
  if (refresh) refresh.addEventListener("click", function () { setTimeout(load, 0); });
  load();
})();
