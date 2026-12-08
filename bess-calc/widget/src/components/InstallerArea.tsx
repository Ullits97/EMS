// Advanced ("installer") mode shell: tab bar, key prompt and the Avanceret
// panel, plus a discreet "Installatør" link. Mounted from App.tsx with two
// hook lines; the consumer flow itself is untouched. While the Avanceret tab
// is active, advanced.css hides the consumer content via :has().

import { useEffect, useRef, useState } from "react";
import "../advanced/advanced.css";
import type { InstallerMode } from "../advanced/useInstallerMode";
import type { OverviewDraft } from "../advanced/prefill";
import type { TenantCatalog } from "../types";
import { AdvancedTab } from "./AdvancedTab";

export { useInstallerMode } from "../advanced/useInstallerMode";

interface AreaProps {
  installer: InstallerMode;
  catalog: TenantCatalog | null;
  draft?: OverviewDraft | null; // current Overblik inputs, for prefilling Avanceret
}

function KeyPrompt({ installer }: { installer: InstallerMode }) {
  const [key, setKey] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    inputRef.current?.focus();
    inputRef.current?.scrollIntoView?.({ block: "nearest" });
  }, []);
  const unavailable = installer.status && !installer.status.available;
  return (
    <form
      className="bc-adv-keep bc-adv-prompt"
      aria-label="Installatøradgang"
      onSubmit={(e) => {
        e.preventDefault();
        if (key.trim()) void installer.verify(key.trim());
      }}
    >
      <label className="bc-label" htmlFor="bc-installer-key">
        Installatørnøgle
      </label>
      {unavailable ? (
        <p className="bc-error" role="alert">
          {installer.status?.message ?? "Installatørtilstand er ikke tilgængelig."}
        </p>
      ) : (
        <>
          <div className="bc-adv-input-row">
            <input
              id="bc-installer-key"
              ref={inputRef}
              className="bc-input"
              type="password"
              autoComplete="off"
              value={key}
              onChange={(e) => setKey(e.target.value)}
              aria-describedby={installer.error ? "bc-installer-key-err" : undefined}
            />
            <button className="bc-button bc-adv-prompt-btn" type="submit" disabled={installer.verifying || !key.trim()}>
              {installer.verifying ? "Tjekker…" : "Lås op"}
            </button>
          </div>
          <p className="bc-adv-hint">
            Giver adgang til fanen Avanceret med flere parametre og tilbudsberegning.
          </p>
        </>
      )}
      {installer.error ? (
        <p className="bc-error" id="bc-installer-key-err" role="alert">
          {installer.error}
        </p>
      ) : null}
      <button type="button" className="bc-adv-reset" onClick={installer.closePrompt}>
        Luk
      </button>
    </form>
  );
}

export function InstallerArea({ installer, catalog, draft = null }: AreaProps) {
  const unlocked = installer.token !== null;
  return (
    <>
      {installer.promptOpen && !unlocked ? <KeyPrompt installer={installer} /> : null}
      {unlocked ? (
        <div className="bc-adv-keep bc-adv-tabs">
          {/* The tablist holds only the tabs (ARIA: no other children); the
              logout button sits next to it. */}
          <div className="bc-adv-tablist" role="tablist" aria-label="Visning">
            {(
              [
                ["overview", "Overblik"],
                ["advanced", "Avanceret"],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                role="tab"
                id={`bc-tab-${id}`}
                aria-selected={installer.tab === id}
                aria-controls={id === "advanced" ? "bc-panel-advanced" : undefined}
                className={"bc-adv-tab" + (installer.tab === id ? " is-active" : "")}
                onClick={() => installer.setTab(id)}
              >
                {label}
              </button>
            ))}
          </div>
          <button type="button" className="bc-adv-reset bc-adv-logout" onClick={installer.logout}>
            Log ud
          </button>
        </div>
      ) : null}
      {unlocked && catalog ? (
        <div
          className="bc-adv-keep bc-adv-panel"
          id="bc-panel-advanced"
          role="tabpanel"
          aria-labelledby="bc-tab-advanced"
          hidden={installer.tab !== "advanced"}
        >
          <AdvancedTab catalog={catalog} installer={installer} draft={draft} active={installer.tab === "advanced"} />
        </div>
      ) : null}
    </>
  );
}

/** Discreet footer link; rendered only when the tenant has installer mode on. */
export function InstallerLink({ installer }: { installer: InstallerMode }) {
  if (!installer.status?.enabled || installer.token || installer.promptOpen) return null;
  return (
    <div className="bc-adv-keep bc-adv-link-wrap">
      <button type="button" className="bc-adv-link" onClick={installer.openPrompt}>
        Installatør
      </button>
    </div>
  );
}
