import React from "react";
import { motion } from "framer-motion";
import { AlertTriangle, CheckCircle2, RefreshCw, XCircle } from "lucide-react";
import { StudioSculptureCanvas } from "./StudioSculptureCanvas";
import type { AudioEnergyLevels } from "../services/audioAnalyzer";
import type { JobStatusResponse } from "../types/api";

interface GenerationStageProps {
  job: JobStatusResponse;
  isPolling: boolean;
  pollingError: string | null;
  audioEnergyRef: React.MutableRefObject<AudioEnergyLevels | null>;
  onRetry: () => Promise<void>;
  onDismiss: () => void;
}

function deriveBackendPhaseLabel(job: JobStatusResponse): string {
  if (job.status === "queued") return "Queued in studio engine";
  if (job.status === "failed") return "Generation failed";
  if (job.status === "validation_failed") {
    return "Processing finished — validation checks flagged issues";
  }
  if (job.status === "completed") return "Mastered and validated";

  if (job.progress < 25) return "Composing";
  if (job.progress < 50) return "Generating instruments";
  if (job.progress < 70) return "Separating stems";
  return "Finalizing your track";
}

export const GenerationStage: React.FC<GenerationStageProps> = ({
  job,
  isPolling,
  pollingError,
  audioEnergyRef,
  onRetry,
  onDismiss,
}) => {
  const isActive = job.status === "queued" || job.status === "processing";
  const isFailed = job.status === "failed";
  const isValidationFailed = job.status === "validation_failed";
  const phaseText = deriveBackendPhaseLabel(job);

  const stageSteps = [
    { label: "Composing", minProgress: 10 },
    { label: "Generating instruments", minProgress: 25 },
    { label: "Separating stems", minProgress: 50 },
    { label: "Finalizing your track", minProgress: 70 },
  ];

  return (
    <motion.section
      initial={{ opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4 }}
      className="relative overflow-hidden rounded-lg border border-[#362C22] bg-[#12100E] p-6 shadow-console md:p-8"
    >
      {/* Immersive 3D Generation Theater while Active */}
      {isActive && (
        <div className="mb-6 grid items-center gap-6 rounded-md border border-[#362C22]/80 bg-[#0C0B09] p-4 md:grid-cols-12">
          <div className="h-56 w-full md:col-span-5 md:h-64">
            <StudioSculptureCanvas intense={true} audioEnergyRef={audioEnergyRef} />
          </div>
          <div className="space-y-3 md:col-span-7">
            <div className="font-mono text-[11px] uppercase tracking-[0.22em] text-[#E6A94E]">
              Active Studio Pipeline
            </div>
            <h3 className="font-display text-3xl font-semibold text-[#F1E5D0]">{phaseText}</h3>
            <p className="text-xs leading-relaxed text-[#D5C09C]/80">
              Tracking live status from <span className="font-mono text-[#F1E5D0]">/api/v1/jobs/{job.job_id}</span>.
              Progress updates strictly from backend milestones without simulated steps.
            </p>
            <div className="font-mono text-2xl font-medium text-[#E6A94E]">{job.progress}%</div>
          </div>
        </div>
      )}

      {/* Session Header & Terminal Readout */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3.5">
          {isFailed || isValidationFailed ? (
            <AlertTriangle className="h-6 w-6 text-[#C87A42]" />
          ) : !isActive ? (
            <CheckCircle2 className="h-6 w-6 text-[#E6A94E]" />
          ) : null}

          <div>
            <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-[#D5C09C]/80">
              <span>JOB ID: {job.job_id}</span>
              <span
                className={`rounded px-2 py-0.5 text-[10px] uppercase tracking-wider ${
                  job.status === "completed"
                    ? "bg-[#E6A94E]/15 text-[#E6A94E]"
                    : isFailed || isValidationFailed
                      ? "bg-[#8A3F40]/40 text-[#F1E5D0]"
                      : "bg-[#C87A42]/20 text-[#C87A42]"
                }`}
              >
                {job.status}
              </span>
            </div>
            {!isActive && (
              <h3 className="mt-1 font-display text-2xl font-semibold text-[#F1E5D0]">
                {phaseText}
              </h3>
            )}
          </div>
        </div>

        <div className="flex items-center gap-3">
          <div className="text-right font-mono">
            <div className="text-base font-medium text-[#E6A94E]">{job.progress}%</div>
            <div className="text-[10px] uppercase text-[#D5C09C]/70">
              {isPolling ? "Live Polling" : "Synced"}
            </div>
          </div>
          {(isFailed || isValidationFailed) && job.retry_url && (
            <button
              type="button"
              onClick={() => void onRetry()}
              className="inline-flex items-center gap-2 rounded border border-[#E6A94E]/50 bg-[#211C17] px-3.5 py-2 text-xs font-medium text-[#E6A94E] transition-colors hover:bg-[#E6A94E] hover:text-[#0C0B09]"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span>Retry</span>
            </button>
          )}
          <button
            type="button"
            onClick={onDismiss}
            aria-label="Close session panel"
            className="rounded border border-[#362C22] p-2 text-[#D5C09C]/75 hover:text-[#F1E5D0]"
          >
            <XCircle className="h-4 w-4" />
          </button>
        </div>
      </div>

      {/* Real Progress Meter */}
      <div className="mt-4">
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#0C0B09]">
          <motion.div
            initial={{ width: 0 }}
            animate={{ width: `${Math.max(4, Math.min(100, job.progress))}%` }}
            transition={{ duration: 0.45, ease: "easeOut" }}
            className={`h-full rounded-full ${
              isFailed
                ? "bg-[#8A3F40]"
                : isValidationFailed
                  ? "bg-[#C87A42]"
                  : "bg-gradient-to-r from-[#A94E35] via-[#C87A42] to-[#E6A94E]"
            }`}
          />
        </div>

        <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
          {stageSteps.map((step) => {
            const reached = job.progress >= step.minProgress && job.status !== "queued";
            return (
              <div
                key={step.label}
                className={`rounded border px-3 py-2 font-mono text-[11px] ${
                  reached
                    ? "border-[#E6A94E]/45 bg-[#211C17] text-[#F1E5D0]"
                    : "border-[#362C22]/60 bg-[#0C0B09] text-[#D5C09C]/45"
                }`}
              >
                {step.label}
              </div>
            );
          })}
        </div>
      </div>

      {(pollingError || job.error || job.validation_errors.length > 0) && (
        <div className="mt-5 space-y-2 rounded border border-[#8A3F40] bg-[#8A3F40]/15 p-4 text-xs text-[#F1E5D0]">
          {pollingError && <p className="font-medium text-[#E6A94E]">Polling error: {pollingError}</p>}
          {job.error && (
            <p>
              <span className="font-mono text-[#E6A94E]">[{job.error.code}]</span>{" "}
              {job.error.message}
            </p>
          )}
          {job.validation_errors.map((errMsg, idx) => (
            <p key={idx}>• {errMsg}</p>
          ))}
        </div>
      )}
    </motion.section>
  );
};
