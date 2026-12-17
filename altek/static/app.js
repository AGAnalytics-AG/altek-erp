/* ALTEK ERP — small, dependency-free behaviours: nav, bar charts, line-item editors. */
(function () {
  "use strict";

  // ---------------------------------------------------------------- nav toggle (mobile)
  document.addEventListener("click", function (e) {
    if (e.target.closest(".menu-btn")) { document.body.classList.toggle("nav-open"); return; }
    if (document.body.classList.contains("nav-open") && !e.target.closest(".side")) {
      document.body.classList.remove("nav-open");
    }
  });

  // confirm buttons
  document.addEventListener("submit", function (e) {
    var msg = e.target.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) e.preventDefault();
  });

  // ---------------------------------------------------------------- number formatting
  var ES = document.documentElement.lang === "es";
  // en: 1,234.5   es (Colombia): 1.234,5
  function fmt(n, digits) {
    var s = n.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
    return ES ? s.replace(/,/g, "\u0000").replace(/\./g, ",").replace(/\u0000/g, ".") : s;
  }
  function cop(v, compact) {
    if (v === null || v === undefined || isNaN(v)) return "—";
    var a = Math.abs(v), s;
    if (compact) {
      if (a >= 1e9) s = "$" + fmt(a / 1e9, a >= 1e10 ? 1 : 2) + (ES ? " mil M" : "B");
      else if (a >= 1e6) s = "$" + fmt(a / 1e6, a >= 1e8 ? 0 : 1) + (ES ? " M" : "M");
      else if (a >= 1e3) s = "$" + fmt(a / 1e3, 0) + (ES ? " mil" : "k");
      else s = "$" + fmt(a, 0);
    } else {
      s = "$" + fmt(a, 0);
    }
    return (v < 0 ? "-" : "") + s;
  }
  window.altekCop = cop;

  function niceStep(range, ticks) {
    var raw = range / ticks, mag = Math.pow(10, Math.floor(Math.log10(raw))), n = raw / mag;
    var step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10;
    return step * mag;
  }

  var NS = "http://www.w3.org/2000/svg";
  function el(tag, attrs, parent) {
    var n = document.createElementNS(NS, tag);
    for (var k in attrs) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }
  // a bar with 4px rounded data-end, square at the baseline
  function barPath(x, y, w, h, horizontal, r) {
    r = Math.min(r, (horizontal ? h : w) / 2, Math.abs(horizontal ? w : h));
    if (horizontal) {
      return "M" + x + "," + y + "h" + (w - r) + "q" + r + ",0 " + r + "," + r + "v" + (h - 2 * r) +
        "q0," + r + " -" + r + "," + r + "h-" + (w - r) + "z";
    }
    return "M" + x + "," + (y + h) + "v-" + (h - r) + "q0,-" + r + " " + r + ",-" + r + "h" + (w - 2 * r) +
      "q" + r + ",0 " + r + "," + r + "v" + (h - r) + "z";
  }

  function tooltip(box) {
    var t = document.createElement("div");
    t.className = "tip hidden";
    box.appendChild(t);
    return {
      show: function (x, y, html) { t.innerHTML = html; t.style.left = x + "px"; t.style.top = y + "px"; t.classList.remove("hidden"); },
      hide: function () { t.classList.add("hidden"); }
    };
  }

  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }

  // vertical bars (time series)
  function columnChart(box, d) {
    box.innerHTML = "";
    var W = box.clientWidth || 600, H = +box.getAttribute("data-height") || 240;
    var m = { t: 10, r: 8, b: 26, l: 56 };
    var vals = d.values, n = vals.length;
    var max = Math.max.apply(null, vals.concat([0])), min = Math.min.apply(null, vals.concat([0]));
    var step = niceStep((max - min) || 1, 4);
    var top = Math.ceil(max / step) * step, bot = Math.floor(min / step) * step;
    if (top === bot) top = bot + step;
    var iw = W - m.l - m.r, ih = H - m.t - m.b;
    var y = function (v) { return m.t + (top - v) / (top - bot) * ih; };
    var svg = el("svg", { viewBox: "0 0 " + W + " " + H, height: H, role: "img", "aria-label": d.title || "Bar chart" }, box);
    var g = el("g", { "class": "grid" }, svg);
    for (var v = bot; v <= top + step / 2; v += step) {
      el("line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v) }, g);
      var t = el("text", { x: m.l - 8, y: y(v) + 4, "text-anchor": "end" }, svg);
      t.textContent = cop(v, true);
    }
    el("line", { "class": "axis", x1: m.l, x2: W - m.r, y1: y(0), y2: y(0) }, svg);
    var band = iw / n, bw = Math.max(Math.min(band * 0.62, 46), 4);
    var tip = tooltip(box);
    var every = Math.max(1, Math.ceil(n * 46 / iw));  // keep ~46px per label so they never overlap
    vals.forEach(function (v, i) {
      var cx = m.l + band * i + band / 2;
      var y0 = y(0), y1 = y(v);
      var h = Math.abs(y0 - y1);
      if (h > 0.5) {
        var p = el("path", { "class": "bar" + (v < 0 ? " neg" : ""), d: v >= 0 ? barPath(cx - bw / 2, y1, bw, h, false, 4)
          : "M" + (cx - bw / 2) + "," + y0 + "h" + bw + "v" + h + "h-" + bw + "z" }, svg);
        if (i === n - 1 && d.partialLast) p.setAttribute("class", p.getAttribute("class") + " dim");
      }
      if (i % every === 0) {
        var lb = el("text", { x: cx, y: H - 8, "text-anchor": "middle" }, svg);
        lb.textContent = d.labels[i];
      }
      var hit = el("rect", { "class": "hit", x: m.l + band * i, y: m.t, width: band, height: ih }, svg);
      hit.addEventListener("mouseenter", function () {
        tip.show(cx, Math.min(y1, y0), "<b>" + esc(d.labels[i]) + "</b><br>" + cop(v) + (i === n - 1 && d.partialLast ? (ES ? " (parcial)" : " (so far)") : ""));
      });
      hit.addEventListener("mouseleave", tip.hide);
    });
  }

  // horizontal bars (categories), labels on the left, value at the bar end
  function barChart(box, d) {
    box.innerHTML = "";
    var n = d.values.length;
    if (!n) { box.innerHTML = '<div class="empty">' + (ES ? "Sin datos para este periodo." : "No data for this period.") + '</div>'; return; }
    var W = box.clientWidth || 500, row = 30, H = n * row + 6;
    var labelW = Math.min(Math.max.apply(null, d.labels.map(function (l) { return String(l).length; })) * 6.6 + 12, W * 0.5);
    var valW = 58, iw = Math.max(W - labelW - valW, 20);
    var max = Math.max.apply(null, d.values.concat([1]));
    var svg = el("svg", { viewBox: "0 0 " + W + " " + H, height: H, role: "img", "aria-label": d.title || "Bar chart" }, box);
    var tip = tooltip(box);
    var total = d.values.reduce(function (a, b) { return a + b; }, 0);
    d.values.forEach(function (v, i) {
      var yy = i * row + 4, bh = 18, w = Math.max(v / max * iw, 2);
      var name = String(d.labels[i]);
      var shown = name.length * 6.6 > labelW - 8 ? name.slice(0, Math.floor((labelW - 8) / 6.6) - 1) + "…" : name;
      var lt = el("text", { "class": "cat", x: labelW - 10, y: yy + 13, "text-anchor": "end" }, svg);
      lt.textContent = shown;
      el("path", { "class": "bar", d: barPath(labelW, yy, w, bh, true, 4) }, svg);
      var vt = el("text", { "class": "val", x: labelW + w + 6, y: yy + 13 }, svg);
      vt.textContent = cop(v, true);
      var hit = el("rect", { "class": "hit", x: 0, y: yy - 4, width: W, height: row }, svg);
      hit.addEventListener("mouseenter", function () {
        tip.show(labelW + w / 2, yy, "<b>" + esc(name) + "</b><br>" + cop(v) + (total ? " · " + fmt(v / total * 100, 1) + "%" : ""));
      });
      hit.addEventListener("mouseleave", tip.hide);
    });
  }

  function drawAll() {
    document.querySelectorAll("[data-chart]").forEach(function (box) {
      var d = JSON.parse(box.getAttribute("data-chart"));
      (box.getAttribute("data-kind") === "bar" ? barChart : columnChart)(box, d);
    });
  }
  var rt;
  window.addEventListener("resize", function () { clearTimeout(rt); rt = setTimeout(drawAll, 120); });
  document.addEventListener("DOMContentLoaded", drawAll);

  // ---------------------------------------------------------------- line-item editors (sales & purchase orders)
  window.altekLines = function (opts) {
    var body = document.querySelector(opts.body), tpl = document.querySelector(opts.template);
    var products = opts.products, byId = {};
    products.forEach(function (p) { byId[p.id] = p; });
    var supplierSel = opts.supplierSelect ? document.querySelector(opts.supplierSelect) : null;

    function recalc() {
      var sub = 0;
      body.querySelectorAll("tr").forEach(function (tr) {
        var q = parseFloat(tr.querySelector("[name=qty]").value) || 0;
        var pr = parseFloat(tr.querySelector("[name=price]").value) || 0;
        var dEl = tr.querySelector("[name=discount]"), dc = dEl ? (parseFloat(dEl.value) || 0) : 0;
        var t = q * pr * (1 - dc / 100);
        sub += t;
        tr.querySelector(".lt").textContent = cop(t);
      });
      var iva = sub * (opts.iva || 0);
      document.querySelector(opts.subtotal).textContent = cop(sub);
      if (opts.ivaEl) document.querySelector(opts.ivaEl).textContent = cop(iva);
      if (opts.total) document.querySelector(opts.total).textContent = cop(sub + iva);
    }

    function filterOptions(sel) {
      if (!supplierSel) return;
      var sid = supplierSel.value;
      Array.prototype.forEach.call(sel.options, function (o) {
        if (!o.value) return;
        var p = byId[o.value];
        o.hidden = !!(sid && p && String(p.supplier) !== sid && !opts.showAll);
      });
    }

    function wire(tr) {
      var sel = tr.querySelector("[name=product_id]");
      filterOptions(sel);
      sel.addEventListener("change", function () {
        var p = byId[sel.value];
        if (p) {
          tr.querySelector("[name=price]").value = Math.round(p.price);
          var u = tr.querySelector(".uom"); if (u) u.textContent = p.uom;
          var mto = tr.querySelector(".mto"); if (mto) mto.classList.toggle("hidden", !p.mto);
        }
        recalc();
      });
      tr.querySelectorAll("input").forEach(function (i) { i.addEventListener("input", recalc); });
      tr.querySelector(".rm").addEventListener("click", function () {
        if (body.querySelectorAll("tr").length > 1) { tr.remove(); recalc(); }
        else { sel.value = ""; tr.querySelectorAll("input").forEach(function (i) { i.value = i.name === "qty" ? 1 : (i.name === "discount" ? 0 : ""); }); recalc(); }
      });
    }

    function add() {
      var tr = tpl.content.firstElementChild.cloneNode(true);
      body.appendChild(tr);
      wire(tr);
      recalc();
      tr.querySelector("[name=product_id]").focus();
    }

    body.querySelectorAll("tr").forEach(wire);
    if (!body.querySelector("tr")) add();
    document.querySelector(opts.add).addEventListener("click", add);
    if (supplierSel) supplierSel.addEventListener("change", function () {
      body.querySelectorAll("[name=product_id]").forEach(filterOptions);
    });
    recalc();
  };
})();
