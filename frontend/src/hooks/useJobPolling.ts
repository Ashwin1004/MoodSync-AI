import { useCallback, useEffect, useRef, useState } from "react";
import { ApiClientError, moodSyncApi } from "../services/api";
import type {
  CreateMusicJobRequest,
  JobStatusResponse,
  MusicManifest,
  SessionCreationRecord,
} from "../types/api";

const CREATIONS_STORAGE_KEY = "moodsync_session_creations_v1";

export function isTerminalStatus(status: JobStatusResponse["status"]): boolean {
  return status === "completed" || status === "validation_failed" || status === "failed";
}

export function loadStoredCreations(): SessionCreationRecord[] {
  try {
    const raw = localStorage.getItem(CREATIONS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as SessionCreationRecord[];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export function saveStoredCreation(record: SessionCreationRecord): SessionCreationRecord[] {
  const existing = loadStoredCreations().filter((r) => r.jobId !== record.jobId);
  const next = [record, ...existing].slice(0, 25);
  try {
    localStorage.setItem(CREATIONS_STORAGE_KEY, JSON.stringify(next));
  } catch {
    // Ignore storage quota errors
  }
  return next;
}

export interface JobWorkflowState {
  activeJob: JobStatusResponse | null;
  activeManifest: MusicManifest | null;
  isSubmitting: boolean;
  isPolling: boolean;
  submitError: string | null;
  pollingError: string | null;
  creations: SessionCreationRecord[];
  submitJob: (
    request: CreateMusicJobRequest,
    meta: { moodLabel: string }
  ) => Promise<JobStatusResponse | null>;
  loadExistingJob: (jobId: string) => Promise<JobStatusResponse | null>;
  retryActiveJob: () => Promise<void>;
  clearActiveJob: () => void;
}

export function useJobPolling(): JobWorkflowState {
  const [activeJob, setActiveJob] = useState<JobStatusResponse | null>(null);
  const [activeManifest, setActiveManifest] = useState<MusicManifest | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isPolling, setIsPolling] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [pollingError, setPollingError] = useState<string | null>(null);
  const [creations, setCreations] = useState<SessionCreationRecord[]>(() => loadStoredCreations());

  const pollTimerRef = useRef<number | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const submitLockRef = useRef(false);
  const pollingSessionTokenRef = useRef(0);
  const activeMetaRef = useRef<{ moodLabel: string; durationSeconds: number; prompt: string } | null>(null);

  const stopPolling = useCallback(() => {
    pollingSessionTokenRef.current += 1;
    if (pollTimerRef.current !== null) {
      window.clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    setIsPolling(false);
  }, []);

  useEffect(() => () => stopPolling(), [stopPolling]);

  const fetchManifestIfAvailable = useCallback(async (job: JobStatusResponse) => {
    const manifestUrl = job.result_urls?.manifest;
    if (!manifestUrl) return null;
    try {
      const m = await moodSyncApi.getManifest(manifestUrl);
      setActiveManifest(m);
      return m;
    } catch {
      return null;
    }
  }, []);

  const syncCreationRecord = useCallback((job: JobStatusResponse, manifest?: MusicManifest | null) => {
    const prompt =
      manifest?.prompt ||
      activeMetaRef.current?.prompt ||
      `Studio Session ${job.job_id.slice(0, 8)}`;
    const duration =
      manifest?.duration?.requested_s ||
      activeMetaRef.current?.durationSeconds ||
      30;
    const mood = manifest?.music_plan?.mood || activeMetaRef.current?.moodLabel || "custom";
    const next = saveStoredCreation({
      jobId: job.job_id,
      prompt,
      mood,
      durationSeconds: duration,
      createdAt: job.created_at,
      status: job.status,
    });
    setCreations(next);
  }, []);

  const startPolling = useCallback(
    (jobId: string) => {
      stopPolling();
      const sessionToken = pollingSessionTokenRef.current;
      setIsPolling(true);
      setPollingError(null);

      const pollOnce = async () => {
        if (pollingSessionTokenRef.current !== sessionToken) return;
        const controller = new AbortController();
        abortRef.current = controller;
        try {
          const snapshot = await moodSyncApi.getJobStatus(jobId, controller.signal);
          if (pollingSessionTokenRef.current !== sessionToken) return;
          setActiveJob(snapshot);
          setPollingError(null);

          if (isTerminalStatus(snapshot.status)) {
            setIsPolling(false);
            const loadedManifest = await fetchManifestIfAvailable(snapshot);
            if (pollingSessionTokenRef.current !== sessionToken) return;
            syncCreationRecord(snapshot, loadedManifest);
            return;
          }

          pollTimerRef.current = window.setTimeout(() => {
            void pollOnce();
          }, 1500);
        } catch (err) {
          if (err instanceof Error && err.name === "AbortError") {
            return;
          }
          if (pollingSessionTokenRef.current !== sessionToken) return;
          setIsPolling(false);
          setPollingError(
            err instanceof Error ? err.message : "Failed to poll job status."
          );
        }
      };

      void pollOnce();
    },
    [fetchManifestIfAvailable, stopPolling, syncCreationRecord]
  );

  const submitJob = useCallback(
    async (
      request: CreateMusicJobRequest,
      meta: { moodLabel: string }
    ): Promise<JobStatusResponse | null> => {
      if (submitLockRef.current) return null;
      submitLockRef.current = true;
      stopPolling();
      setIsSubmitting(true);
      setSubmitError(null);
      setPollingError(null);
      setActiveManifest(null);
      activeMetaRef.current = {
        prompt: request.prompt,
        durationSeconds: request.duration_seconds,
        moodLabel: meta.moodLabel,
      };

      const idempKey =
        typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
          ? `ui-${crypto.randomUUID()}`
          : undefined;

      try {
        const created = await moodSyncApi.createMusicJob(request, idempKey);
        const initial = await moodSyncApi.getJobStatus(created.job_id);
        setActiveJob(initial);
        syncCreationRecord(initial, null);
        if (!isTerminalStatus(initial.status)) {
          startPolling(created.job_id);
        } else {
          const m = await fetchManifestIfAvailable(initial);
          syncCreationRecord(initial, m);
        }
        return initial;
      } catch (err) {
        const msg =
          err instanceof ApiClientError
            ? `${err.code}: ${err.message}`
            : err instanceof Error
              ? err.message
              : "Failed to create music generation job.";
        setSubmitError(msg);
        return null;
      } finally {
        setIsSubmitting(false);
        submitLockRef.current = false;
      }
    },
    [fetchManifestIfAvailable, startPolling, stopPolling, syncCreationRecord]
  );

  const loadExistingJob = useCallback(
    async (jobId: string): Promise<JobStatusResponse | null> => {
      const trimmed = jobId.trim();
      if (!trimmed) return null;
      stopPolling();
      setSubmitError(null);
      setPollingError(null);
      setActiveManifest(null);
      try {
        const snapshot = await moodSyncApi.getJobStatus(trimmed);
        setActiveJob(snapshot);
        const manifest = await fetchManifestIfAvailable(snapshot);
        syncCreationRecord(snapshot, manifest);
        if (!isTerminalStatus(snapshot.status)) {
          startPolling(snapshot.job_id);
        }
        return snapshot;
      } catch (err) {
        setPollingError(
          err instanceof ApiClientError
            ? `${err.code}: ${err.message}`
            : err instanceof Error
              ? err.message
              : "Unable to retrieve job details."
        );
        return null;
      }
    },
    [fetchManifestIfAvailable, startPolling, stopPolling, syncCreationRecord]
  );

  const retryActiveJob = useCallback(async () => {
    if (!activeJob || submitLockRef.current) return;
    submitLockRef.current = true;
    stopPolling();
    setSubmitError(null);
    setPollingError(null);
    setActiveManifest(null);
    try {
      await moodSyncApi.retryJob(activeJob.job_id);
      const snapshot = await moodSyncApi.getJobStatus(activeJob.job_id);
      setActiveJob(snapshot);
      if (!isTerminalStatus(snapshot.status)) {
        startPolling(snapshot.job_id);
      } else {
        await fetchManifestIfAvailable(snapshot);
      }
    } catch (err) {
      setSubmitError(
        err instanceof ApiClientError ? `${err.code}: ${err.message}` : "Failed to retry job."
      );
    } finally {
      submitLockRef.current = false;
    }
  }, [activeJob, fetchManifestIfAvailable, startPolling, stopPolling]);

  const clearActiveJob = useCallback(() => {
    stopPolling();
    setActiveJob(null);
    setActiveManifest(null);
    setSubmitError(null);
    setPollingError(null);
  }, [stopPolling]);

  return {
    activeJob,
    activeManifest,
    isSubmitting,
    isPolling,
    submitError,
    pollingError,
    creations,
    submitJob,
    loadExistingJob,
    retryActiveJob,
    clearActiveJob,
  };
}
