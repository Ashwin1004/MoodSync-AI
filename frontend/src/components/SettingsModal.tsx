import React, { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { Check, SlidersHorizontal, X } from "lucide-react";
import type { BackendConnectionState } from "../hooks/useBackendHealth";
import {
  getApiAuthToken,
  getApiBaseUrl,
  setApiAuthToken,
  setApiBaseUrl,
} from "../services/api";

interface SettingsModalProps {
  open: boolean;
  onClose: () => void;
  onSaved: () => Promise<void>;
  connection: BackendConnectionState;
}

export const SettingsModal: React.FC<SettingsModalProps> = ({
  open,
  onClose,
  onSaved,
  connection,
}) => {
  const [baseUrl, setBaseUrl] = useState(getApiBaseUrl);
  const [authToken, setAuthToken] = useState(getApiAuthToken);
  const [savedNotice, setSavedNotice] = useState(false);

  useEffect(() => {
    if (open) {
      setBaseUrl(getApiBaseUrl());
      setAuthToken(getApiAuthToken());
      setSavedNotice(false);
    }
  }, [open]);

  if (!open) return null;

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setApiBaseUrl(baseUrl);
    setApiAuthToken(authToken);
    setSavedNotice(true);
    await onSaved();
    window.setTimeout(() => {
      setSavedNotice(false);
      onClose();
    }, 550);
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm">
      <motion.div
        initial={{ opacity: 0, scale: 0.96 }}
        animate={{ opacity: 1, scale: 1 }}
        className="w-full max-w-md rounded-lg border border-[#362C22] bg-[#191612] p-6 shadow-studio"
      >
        <div className="flex items-center justify-between border-b border-[#362C22] pb-4">
          <div className="flex items-center gap-2.5">
            <SlidersHorizontal className="h-4 w-4 text-[#E6A94E]" />
            <h3 className="font-display text-2xl font-semibold text-[#F1E5D0]">
              Studio Connection Settings
            </h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close settings"
            className="text-[#D5C09C]/75 hover:text-[#F1E5D0]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 rounded border border-[#362C22] bg-[#12100E] px-3.5 py-2.5 font-mono text-[11px] text-[#D5C09C]">
          <div>Target: {connection.targetLabel}</div>
          <div>
            Status: <span className="text-[#E6A94E]">{connection.status}</span>
            {connection.lastConnectedAt ? ` · Last OK ${connection.lastConnectedAt}` : ""}
          </div>
          {connection.errorMessage && (
            <div className="mt-1 text-[#C87A42]">{connection.errorMessage}</div>
          )}
        </div>

        <form onSubmit={(e) => void handleSave(e)} className="mt-5 space-y-4">
          <div>
            <label
              htmlFor="settings-api-url"
              className="font-mono text-[11px] uppercase tracking-wider text-[#D5C09C]/80"
            >
              Backend URL (Leave blank for Studio Proxy)
            </label>
            <input
              id="settings-api-url"
              type="text"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="(Blank = Vite Proxy to http://127.0.0.1:8090)"
              className="mt-2 w-full rounded border border-[#362C22] bg-[#0C0B09] px-3.5 py-2 font-mono text-xs text-[#F1E5D0] placeholder-[#D5C09C]/40 focus:border-[#E6A94E] focus:outline-none"
            />
          </div>

          <div>
            <label
              htmlFor="settings-api-token"
              className="font-mono text-[11px] uppercase tracking-wider text-[#D5C09C]/80"
            >
              API Auth Token (Optional)
            </label>
            <input
              id="settings-api-token"
              type="password"
              value={authToken}
              onChange={(e) => setAuthToken(e.target.value)}
              placeholder="Leave blank if API_AUTH_TOKEN is unset"
              className="mt-2 w-full rounded border border-[#362C22] bg-[#0C0B09] px-3.5 py-2 font-mono text-xs text-[#F1E5D0] placeholder-[#D5C09C]/40 focus:border-[#E6A94E] focus:outline-none"
            />
          </div>

          <div className="flex justify-end gap-3 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded border border-[#362C22] px-4 py-2 text-xs text-[#D5C09C] hover:text-[#F1E5D0]"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="inline-flex items-center gap-1.5 rounded bg-[#E6A94E] px-4 py-2 text-xs font-semibold text-[#0C0B09] hover:bg-[#F1E5D0]"
            >
              {savedNotice ? <Check className="h-3.5 w-3.5" /> : null}
              <span>{savedNotice ? "Connected" : "Save & Reconnect"}</span>
            </button>
          </div>
        </form>
      </motion.div>
    </div>
  );
};
