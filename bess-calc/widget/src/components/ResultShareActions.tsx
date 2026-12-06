import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { BatterySpec, Branding, SimulationResult } from "../types";
import type { InputValues } from "./InputStep";
import { ResultReport } from "./ResultReport";
import { buildShareUrl } from "../shareLink";
import "../report.css";

interface Props {
  result: SimulationResult;
  battery: BatterySpec;
  branding: Branding;
  inputValues: InputValues | null;
}

const OPEN_CLASS = "bc-report-open";

async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // Clipboard API unavailable (insecure context, iframe policy, old browser).
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return ok;
  } catch {
    return false;
  }
}

// "Gem / print rapport" + "Kopiér link til resultatet" for the result step.
// The report is portalled to <body> so the print stylesheet can hide the
// host page and print only the report, whatever page the widget sits in.
export function ResultShareActions({ result, battery, branding, inputValues }: Props) {
  const [reportOpen, setReportOpen] = useState(false);
  const [createdAt, setCreatedAt] = useState(() => new Date());
  const [copyState, setCopyState] = useState<"idle" | "copied" | "manual">("idle");
  const [shareUrl, setShareUrl] = useState("");
  const [portal, setPortal] = useState<HTMLElement | null>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const openerRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!reportOpen) return;
    const el = document.createElement("div");
    el.className = "bc-report-portal";
    document.body.appendChild(el);
    document.body.classList.add(OPEN_CLASS);
    setPortal(el);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setReportOpen(false);
    };
    document.addEventListener("keydown", onKey);
    const opener = openerRef.current;
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.classList.remove(OPEN_CLASS);
      el.remove();
      setPortal(null);
      opener?.focus();
    };
  }, [reportOpen]);

  useEffect(() => {
    if (portal) dialogRef.current?.focus();
  }, [portal]);

  async function onCopy(): Promise<void> {
    if (!inputValues) return;
    const url = buildShareUrl(inputValues, window.location.href);
    setShareUrl(url);
    setCopyState((await copyText(url)) ? "copied" : "manual");
  }

  return (
    <div className="bc-share">
      <div className="bc-share-actions">
        <button
          ref={openerRef}
          type="button"
          className="bc-print-button"
          onClick={() => {
            setCreatedAt(new Date());
            setReportOpen(true);
          }}
        >
          Gem / print rapport
        </button>
        {inputValues ? (
          <button type="button" className="bc-print-button" onClick={onCopy}>
            Kopiér link til resultatet
          </button>
        ) : null}
      </div>
      <div className="bc-share-status" role="status" aria-live="polite">
        {copyState === "copied"
          ? "Linket er kopieret. Det gemmer dine indtastninger — ikke dine kontaktoplysninger."
          : null}
        {copyState === "manual" ? (
          <label>
            Kopiér linket herunder:
            <input
              className="bc-input bc-share-url"
              readOnly
              value={shareUrl}
              onFocus={(e) => e.currentTarget.select()}
            />
          </label>
        ) : null}
      </div>

      {portal
        ? createPortal(
            <div
              className="bcr-overlay"
              role="dialog"
              aria-modal="true"
              aria-label="Rapport til udskrift"
              tabIndex={-1}
              ref={dialogRef}
              style={{ ["--bcr-primary" as string]: branding.primary_color || "#1d7a5f" }}
            >
              <style>{"@page { size: A4 portrait; margin: 14mm 14mm 16mm; }"}</style>
              <div className="bcr-toolbar">
                <span className="bcr-toolbar-hint">
                  Vælg “Gem som PDF” i udskriftsdialogen for at gemme rapporten.
                </span>
                <div className="bcr-toolbar-buttons">
                  <button
                    type="button"
                    className="bcr-btn bcr-btn--primary"
                    onClick={() => window.print()}
                  >
                    Udskriv / gem som PDF
                  </button>
                  <button type="button" className="bcr-btn" onClick={() => setReportOpen(false)}>
                    Luk
                  </button>
                </div>
              </div>
              <ResultReport
                result={result}
                battery={battery}
                branding={branding}
                inputValues={inputValues}
                createdAt={createdAt}
              />
            </div>,
            portal,
          )
        : null}
    </div>
  );
}
