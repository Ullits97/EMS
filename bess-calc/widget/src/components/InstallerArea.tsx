// Advanced ("installer") mode shell: tab bar, key prompt and the Avanceret
// panel, plus a discreet "Installatør" link. Mounted from App.tsx with two
// hook lines; the consumer flow itself is untouched. While the Avanceret tab
// is active, advanced.css hides the consumer content via :has().

import { useEffect, useRef, useState } from "react";
import "../advanced/advanced.css";
import type { InstallerMode } from "../advanced/useInstallerMode";
import { useT } from "../i18n";
import type { TenantCatalog } from "../types";
import { AdvancedTab } from "./AdvancedTab";

export { useInstallerMode } from "../advanced/useInstallerMode";

interface AreaProps {
  installer: InstallerMode;
  catalog: TenantCatalog | null;
}

function KeyPrompt({ installer }: { installer: InstallerMode }) {
  const t = useT().adv;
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
      aria-label={t.accessLabel}
      onSubmit={(e) => {
        e.preventDefault();
        if (key.trim()) void installer.verify(key.trim());
      }}
    >
      <label className="bc-label" htmlFor="bc-installer-key">
        {t.keyLabel}
      </label>
      {unavailable ? (
        <p className="bc-error" role="alert">
          {installer.status?.message ?? t.unavailable}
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
              {installer.verifying ? t.checking : t.unlock}
            </button>
          </div>
          <p className="bc-adv-hint">{t.unlockHint}</p>
        </>
      )}
      {installer.error ? (
        <p className="bc-error" id="bc-installer-key-err" role="alert">
          {installer.error}
        </p>
      ) : null}
      <button type="button" className="bc-adv-reset" onClick={installer.closePrompt}>
        {t.close}
      </button>
    </form>
  );
}

export function InstallerArea({ installer, catalog }: AreaProps) {
  const t = useT().adv;
  const unlocked = installer.token !== null;
  return (
    <>
      {installer.promptOpen && !unlocked ? <KeyPrompt installer={installer} /> : null}
      {unlocked ? (
        <div className="bc-adv-keep bc-adv-tabs" role="tablist" aria-label={t.viewLabel}>
          {(
            [
              ["overview", t.tabOverview],
              ["advanced", t.tabAdvanced],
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
          <button type="button" className="bc-adv-reset bc-adv-logout" onClick={installer.logout}>
            {t.logout}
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
          <AdvancedTab catalog={catalog} installer={installer} />
        </div>
      ) : null}
    </>
  );
}

/** Discreet footer link; rendered only when the tenant has installer mode on. */
export function InstallerLink({ installer }: { installer: InstallerMode }) {
  const t = useT().adv;
  if (!installer.status?.enabled || installer.token || installer.promptOpen) return null;
  return (
    <div className="bc-adv-keep bc-adv-link-wrap">
      <button type="button" className="bc-adv-link" onClick={installer.openPrompt}>
        {t.installerLink}
      </button>
    </div>
  );
}
