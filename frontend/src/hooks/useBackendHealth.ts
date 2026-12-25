import { useCallback, useEffect, useRef, useState } from "react";
import { ApiClientError, getDisplayBackendTarget, moodSyncApi } from "../services/api";
import type { HealthResponse, ReadyResponse } from "../types/api";

export interface BackendConnectionState {
  status: "checking" | "connected" | "degraded" | "offline";
  health: HealthResponse | null;
  ready: ReadyResponse | null;
  errorMessage: string | null;
  lastCheckedAt: string | null;
  lastConnectedAt: string | null;
  consecutiveFailures: number;
  targetLabel: string;
  refresh: () => Promise<void>;
}

export function useBackendHealth(pollIntervalMs = 20000): BackendConnectionState {
  const [status, setStatus] = useState<BackendConnectionState["status"]>("checking");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [ready, setReady] = useState<ReadyResponse | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [lastCheckedAt, setLastCheckedAt] = useState<string | null>(null);
  const [lastConnectedAt, setLastConnectedAt] = useState<string | null>(null);
  const [consecutiveFailures, setConsecutiveFailures] = useState(0);
  const hasEverConnectedRef = useRef(false);
  const inFlightRef = useRef(false);

  const check = useCallback(async () => {
    if (inFlightRef.current) return;
    inFlightRef.current = true;
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 5000);

    try {
      const h = await moodSyncApi.getHealth(controller.signal);
      let r: ReadyResponse | null = null;
      try {
        r = await moodSyncApi.getReady(controller.signal);
      } catch {
        r = null;
      }
      hasEverConnectedRef.current = true;
      const nowStr = new Date().toLocaleTimeString();
      setHealth(h);
      setReady(r);
      const pythonDown = r?.checks?.python_engine_reachable === false;
      setErrorMessage(
        r && !r.ready
          ? pythonDown
            ? "Audio engine unavailable (503). Internal Python audio service is unreachable."
            : "Backend readiness checks degraded (503)."
          : null
      );
      setConsecutiveFailures(0);
      setLastCheckedAt(nowStr);
      setLastConnectedAt(nowStr);
      setStatus(r && !r.ready ? "degraded" : "connected");
    } catch (err) {
      setLastCheckedAt(new Date().toLocaleTimeString());
      setConsecutiveFailures((prev) => {
        const nextCount = prev + 1;
        // Avoid flapping to offline on a single transient failure after an established connection
        if (hasEverConnectedRef.current && nextCount < 2) {
          setStatus("degraded");
        } else {
          setHealth(null);
          setReady(null);
          setStatus("offline");
        }
        return nextCount;
      });

      if (err instanceof ApiClientError) {
        setErrorMessage(`${err.code}: ${err.message}`);
      } else if (err instanceof Error) {
        setErrorMessage(
          err.name === "AbortError"
            ? "Connection check timed out (backend unreachable or busy)."
            : err.message
        );
      } else {
        setErrorMessage("Unable to reach MoodSync AI backend.");
      }
    } finally {
      window.clearTimeout(timer);
      inFlightRef.current = false;
    }
  }, []);

  useEffect(() => {
    void check();
    const interval = window.setInterval(() => {
      if (typeof document === "undefined" || !document.hidden) {
        void check();
      }
    }, pollIntervalMs);
    return () => window.clearInterval(interval);
  }, [check, pollIntervalMs]);

  return {
    status,
    health,
    ready,
    errorMessage,
    lastCheckedAt,
    lastConnectedAt,
    consecutiveFailures,
    targetLabel: getDisplayBackendTarget(),
    refresh: check,
  };
}
