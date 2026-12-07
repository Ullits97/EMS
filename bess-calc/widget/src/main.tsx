import React from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { SavingsTrackerApp } from "./savings-tracker/SavingsTrackerApp"; // optional savings tracker
import "./styles.css";

// Embed contract (SPEC §9):
//   <div id="bess-calc" data-tenant="demo" data-api="https://..."></div>
//   <script src=".../widget.js"></script>
function mount(): void {
  const host = document.getElementById("bess-calc");
  if (!host) {
    console.warn("bess-calc widget: no element with id=\"bess-calc\" found");
    return;
  }
  const tenant = host.dataset.tenant ?? "demo";
  const api = (host.dataset.api ?? "").replace(/\/$/, "");
  createRoot(host).render(
    <React.StrictMode>
      {/* optional savings tracker: data-view="savings-tracker" */}
      {host.dataset.view === "savings-tracker" ? (
        <SavingsTrackerApp tenantId={tenant} apiBase={api} />
      ) : (
      <App tenantId={tenant} apiBase={api} />
      )}
    </React.StrictMode>,
  );
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", mount);
} else {
  mount();
}
