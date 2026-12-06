import React from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { isLang } from "./i18n";
import "./styles.css";
import { findMountTargets } from "./mountTargets"; // embed-options
import { initEmbedBridge } from "./embedBridge"; // embed-options

// Embed contract (SPEC §9):
//   <div id="bess-calc" data-tenant="demo" data-api="https://..." data-lang="en"></div>
// data-lang is optional ("da" | "en"); without it the tenant default applies.
//   <script src=".../widget.js"></script>
function mount(): void {
  // embed-options: also mount on every [data-bess-calc] element (multi-widget).
  const hosts = findMountTargets();
  if (hosts.length === 0) {
    console.warn("bess-calc widget: no element with id=\"bess-calc\" found");
    return;
  }
  hosts.forEach(mountOne);
}

function mountOne(host: HTMLElement): void {
  initEmbedBridge(host); // embed-options: iframe auto-resize (opt-in)
  const tenant = host.dataset.tenant ?? "demo";
  const api = (host.dataset.api ?? "").replace(/\/$/, "");
  const lang = isLang(host.dataset.lang) ? host.dataset.lang : undefined;
  createRoot(host).render(
    <React.StrictMode>
      <App tenantId={tenant} apiBase={api} lang={lang} />
    </React.StrictMode>,
  );
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", mount);
} else {
  mount();
}
