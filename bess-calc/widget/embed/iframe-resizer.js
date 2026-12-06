/*
 * bess-calc iframe auto-resizer (host page side). No dependencies.
 *
 * Usage on the installer's page:
 *   <iframe src="https://API/embed/demo" data-bess-calc-iframe
 *           title="Batteriberegner" style="width:100%;border:0"></iframe>
 *   <script src="https://API/embed/iframe-resizer.js" async></script>
 *
 * Protocol (counterpart: widget/src/embedBridge.ts inside the iframe):
 *   host   -> iframe  {type: "bess-calc:hello",  id}   (postMessage to the iframe's origin only)
 *   iframe -> host    {type: "bess-calc:height", id, height}
 * Height messages are accepted only when event.source is that iframe's
 * window AND event.origin equals the origin of the iframe's src.
 */
(function () {
  "use strict";
  var HELLO = "bess-calc:hello";
  var HEIGHT = "bess-calc:height";
  var MIN_H = 120;
  var MAX_H = 20000;
  var seq = 0;
  var frames = []; // {el, origin, id, acked}

  function originOf(src) {
    try {
      var u = new URL(src, window.location.href);
      return u.protocol === "http:" || u.protocol === "https:" ? u.origin : null;
    } catch (e) {
      return null;
    }
  }

  function hello(f) {
    if (f.el.contentWindow) {
      f.el.contentWindow.postMessage({ type: HELLO, id: f.id }, f.origin);
    }
  }

  function attach(el) {
    if (el.getAttribute("data-bess-calc-bound")) return;
    var origin = originOf(el.getAttribute("src") || "");
    if (!origin) return;
    if (!el.style.width) el.style.width = "100%";
    el.style.border = el.style.border || "0";
    el.setAttribute("scrolling", "no");
    var f = { el: el, origin: origin, id: "bc" + ++seq + "-" + Math.random().toString(36).slice(2, 8), acked: false };
    el.setAttribute("data-bess-calc-bound", f.id);
    frames.push(f);
    el.addEventListener("load", function () {
      f.acked = false;
      hello(f);
    });
    // Retry until the widget answers (covers an iframe that loaded before
    // this script ran, and a slow widget bundle).
    var tries = 0;
    var timer = setInterval(function () {
      if (f.acked || ++tries > 40) return clearInterval(timer);
      hello(f);
    }, 250);
    hello(f);
  }

  function scan() {
    var list = document.querySelectorAll("iframe[data-bess-calc-iframe]");
    for (var i = 0; i < list.length; i++) attach(list[i]);
  }

  window.addEventListener("message", function (event) {
    var d = event.data;
    if (!d || d.type !== HEIGHT || typeof d.id !== "string") return;
    for (var i = 0; i < frames.length; i++) {
      var f = frames[i];
      if (f.id !== d.id) continue;
      if (event.origin !== f.origin || event.source !== f.el.contentWindow) return;
      var h = Number(d.height);
      if (!isFinite(h)) return;
      f.acked = true;
      f.el.style.height = Math.min(MAX_H, Math.max(MIN_H, Math.ceil(h))) + "px";
      return;
    }
  });

  window.BessCalcIframeResizer = { scan: scan };
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", scan);
  } else {
    scan();
  }
})();
