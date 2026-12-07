import { useCallback, useEffect, useState } from "react";
import { DICTS, type Lang } from "../i18n";
import { fetchInstallerStatus, verifyInstallerKey } from "./installerApi";
import type { InstallerStatus } from "./types";

export type InstallerTab = "overview" | "advanced";

export interface InstallerMode {
  apiBase: string;
  tenantId: string;
  status: InstallerStatus | null;
  token: string | null;
  tab: InstallerTab;
  setTab: (tab: InstallerTab) => void;
  promptOpen: boolean;
  openPrompt: () => void;
  closePrompt: () => void;
  verifying: boolean;
  error: string | null;
  verify: (key: string) => Promise<void>;
  /** Drop the token (expired/rejected) and ask for the key again. */
  expire: (message?: string) => void;
  logout: () => void;
}

/** `?installer=1` on the page URL or `data-mode="installer"` on the host div. */
function installerRequested(): boolean {
  try {
    if (new URLSearchParams(window.location.search).get("installer") === "1") return true;
    return document.getElementById("bess-calc")?.getAttribute("data-mode") === "installer";
  } catch {
    return false;
  }
}

export function useInstallerMode(apiBase: string, tenantId: string, lang: Lang = "da"): InstallerMode {
  const [status, setStatus] = useState<InstallerStatus | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [expiresAt, setExpiresAt] = useState<number>(0);
  const [tab, setTab] = useState<InstallerTab>("overview");
  const [promptOpen, setPromptOpen] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const t = DICTS[lang].adv; // App owns the language (it renders the LangContext provider)

  useEffect(() => {
    let cancelled = false;
    fetchInstallerStatus(apiBase, tenantId)
      .then((s) => {
        if (cancelled) return;
        setStatus(s);
        if (s.enabled && installerRequested()) setPromptOpen(true);
      })
      .catch(() => {
        if (!cancelled) setStatus({ enabled: false, available: false, message: null });
      });
    return () => {
      cancelled = true;
    };
  }, [apiBase, tenantId]);

  // Fall back to the consumer view once the token runs out.
  useEffect(() => {
    if (!token || !expiresAt) return;
    const ms = expiresAt * 1000 - Date.now();
    const timer = window.setTimeout(
      () => {
        setToken(null);
        setTab("overview");
        setError(t.expired);
        setPromptOpen(true);
      },
      Math.max(ms, 0),
    );
    return () => window.clearTimeout(timer);
  }, [token, expiresAt, t]);

  const verify = useCallback(
    async (key: string) => {
      setVerifying(true);
      setError(null);
      try {
        const resp = await verifyInstallerKey(apiBase, tenantId, key, t);
        setToken(resp.token);
        setExpiresAt(resp.expires_at);
        setPromptOpen(false);
        setTab("advanced");
      } catch (err) {
        setError((err as Error).message);
      } finally {
        setVerifying(false);
      }
    },
    [apiBase, tenantId, t],
  );

  return {
    apiBase,
    tenantId,
    status,
    token,
    tab: token ? tab : "overview",
    setTab,
    promptOpen,
    openPrompt: () => {
      setError(null);
      setPromptOpen(true);
    },
    closePrompt: () => setPromptOpen(false),
    verifying,
    error,
    verify,
    expire: (message) => {
      setToken(null);
      setTab("overview");
      setError(message ?? t.expired);
      setPromptOpen(true);
    },
    logout: () => {
      setToken(null);
      setTab("overview");
    },
  };
}
