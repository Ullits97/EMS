// iframe auto-resize bridge (widget side).
//
// Opt-in: only active when the mount element carries `data-bess-embed`
// (set by the API's /embed/{tenant} page) AND the page runs inside an iframe.
// Protocol (counterpart: widget/embed/iframe-resizer.js on the host page):
//   host  -> iframe  {type: "bess-calc:hello",  id}             (handshake)
//   iframe -> host   {type: "bess-calc:height", id, height}     (on change)
// Origin checks:
//   - hello is accepted only from window.parent, and only from an origin in
//     the space-separated `data-bess-embed` list ("*" = any origin);
//   - heights are posted with targetOrigin = the origin that said hello, so
//     they never reach any other window/origin.

const HELLO = "bess-calc:hello";
const HEIGHT = "bess-calc:height";

export function initEmbedBridge(host: HTMLElement): void {
  const allowAttr = host.dataset.bessEmbed;
  if (allowAttr == null || window.parent === window) return;
  const allowed = allowAttr.split(/\s+/).filter(Boolean);
  const anyOrigin = allowed.length === 0 || allowed.includes("*");

  let parentOrigin: string | null = null;
  let channelId = "";
  let lastHeight = -1;

  function measure(): number {
    const body = document.body;
    const style = getComputedStyle(body);
    const margins = parseFloat(style.marginTop) + parseFloat(style.marginBottom);
    return Math.ceil(body.getBoundingClientRect().height + (margins || 0));
  }

  function post(force = false): void {
    if (!parentOrigin) return;
    const height = measure();
    if (!force && height === lastHeight) return;
    lastHeight = height;
    window.parent.postMessage({ type: HEIGHT, id: channelId, height }, parentOrigin);
  }

  window.addEventListener("message", (event: MessageEvent) => {
    if (event.source !== window.parent) return;
    const data = event.data as { type?: unknown; id?: unknown } | null;
    if (!data || data.type !== HELLO || typeof data.id !== "string") return;
    if (!anyOrigin && !allowed.includes(event.origin)) return;
    if (event.origin === "null") return; // opaque origin: no safe targetOrigin
    parentOrigin = event.origin;
    channelId = data.id.slice(0, 64);
    post(true);
  });

  if (typeof ResizeObserver !== "undefined") {
    new ResizeObserver(() => post()).observe(document.body);
  } else {
    window.setInterval(() => post(), 500);
  }
  window.addEventListener("load", () => post());
}
