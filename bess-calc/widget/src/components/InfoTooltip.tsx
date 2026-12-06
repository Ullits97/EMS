import { useEffect, useRef, useState } from "react";

interface Props {
  id: string;
  label: string;
  children: React.ReactNode;
}

// Disclosure button + panel. Must sit outside the <label> it explains,
// otherwise its text leaks into the input's accessible name.
export function InfoTooltip({ id, label, children }: Props) {
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLSpanElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const panelId = `${id}-panel`;

  useEffect(() => {
    if (!open) return;

    function onDocClick(e: MouseEvent): void {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    function onKeyDown(e: KeyboardEvent): void {
      if (e.key === "Escape") {
        setOpen(false);
        if (wrapRef.current?.contains(document.activeElement)) buttonRef.current?.focus();
      }
    }
    function onFocusIn(e: FocusEvent): void {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("click", onDocClick);
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("focusin", onFocusIn);
    return () => {
      document.removeEventListener("click", onDocClick);
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("focusin", onFocusIn);
    };
  }, [open]);

  return (
    <span className="bc-info-wrap" ref={wrapRef}>
      <button
        ref={buttonRef}
        type="button"
        id={id}
        className="bc-info-btn"
        aria-expanded={open}
        aria-controls={panelId}
        aria-label={label}
        onClick={(e) => {
          e.stopPropagation();
          setOpen((v) => !v);
        }}
      >
        <span aria-hidden="true">i</span>
      </button>
      <span id={panelId} className="bc-info-panel" role="note" hidden={!open}>
        {children}
      </span>
    </span>
  );
}
