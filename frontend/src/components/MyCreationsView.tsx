import React, { useState } from "react";
import { motion } from "framer-motion";
import { ArrowUpRight, Calendar, Clock, FileAudio, Info, Search } from "lucide-react";
import type { SessionCreationRecord } from "../types/api";

interface MyCreationsViewProps {
  creations: SessionCreationRecord[];
  onLoadJob: (jobId: string) => Promise<unknown>;
  pollingError: string | null;
}

function formatSessionTitle(prompt: string, mood: string): string {
  const cleaned = prompt
    .replace(/^(create|generate)\s+(an?\s+)?(original\s+)?/i, "")
    .replace(/[.,!?].*$/, "")
    .trim();
  if (!cleaned) return `${mood} Studio Session`;
  return cleaned.length > 52 ? `${cleaned.slice(0, 49)}…` : cleaned;
}

export const MyCreationsView: React.FC<MyCreationsViewProps> = ({
  creations,
  onLoadJob,
  pollingError,
}) => {
  const [lookupId, setLookupId] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);

  const handleLookup = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!lookupId.trim()) return;
    setBusyId(lookupId.trim());
    await onLoadJob(lookupId.trim());
    setBusyId(null);
  };

  return (
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35 }}
      className="mx-auto max-w-5xl space-y-6 p-6 md:p-10"
    >
      <div className="border-b border-[#362C22] pb-6">
        <div className="flex items-center gap-2 font-mono text-[11px] uppercase tracking-[0.22em] text-[#E6A94E]">
          <FileAudio className="h-3.5 w-3.5" />
          <span>Master Tape & Session Archive</span>
        </div>
        <h2 className="mt-2 font-display text-4xl font-semibold text-[#F1E5D0]">My Creations</h2>
        <p className="mt-2 max-w-2xl text-sm text-[#D5C09C]/80">
          Reopen tracks generated during your browser sessions or inspect any existing session
          stored in local SQLite by Job ID.
        </p>
      </div>

      {/* Explicit Backend History Limitation */}
      <div className="flex items-start gap-3 rounded-md border border-[#362C22] bg-[#191612] p-4 text-xs text-[#D5C09C]/80">
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-[#E6A94E]" />
        <div className="space-y-1 leading-relaxed">
          <p className="font-medium text-[#F1E5D0]">Server History Listing Not Exposed</p>
          <p>
            The FastAPI service provides <span className="font-mono text-[#F1E5D0]">POST /api/v1/music/jobs</span>{" "}
            and <span className="font-mono text-[#F1E5D0]">GET /api/v1/jobs/{"{job_id}"}</span> without a{" "}
            <span className="font-mono text-[#F1E5D0]">GET /api/v1/jobs</span> listing route. This library tracks
            real Job IDs you create or retrieve in this browser (no hardcoded placeholder tracks or credentials stored).
          </p>
        </div>
      </div>

      {/* Direct Job ID Lookup */}
      <form
        onSubmit={(e) => void handleLookup(e)}
        className="rounded-lg border border-[#362C22] bg-[#191612] p-5 shadow-console"
      >
        <label
          htmlFor="lookup-job-id"
          className="font-mono text-[11px] uppercase tracking-[0.18em] text-[#D5C09C]/80"
        >
          Retrieve Existing Studio Job by ID
        </label>
        <div className="mt-2.5 flex flex-wrap gap-3">
          <input
            id="lookup-job-id"
            type="text"
            value={lookupId}
            onChange={(e) => setLookupId(e.target.value)}
            placeholder="Paste existing job UUID (e.g. 9ac63d67-057f-4eb8-9501-35f1183718ce)"
            className="min-w-[240px] flex-1 rounded border border-[#362C22] bg-[#0C0B09] px-3.5 py-2.5 font-mono text-xs text-[#F1E5D0] placeholder-[#D5C09C]/40 focus:border-[#E6A94E] focus:outline-none"
          />
          <button
            type="submit"
            disabled={!lookupId.trim() || busyId !== null}
            className="inline-flex items-center gap-2 rounded bg-[#E6A94E] px-4 py-2.5 text-xs font-semibold text-[#0C0B09] transition-colors hover:bg-[#F1E5D0] disabled:opacity-50"
          >
            <Search className="h-3.5 w-3.5" />
            <span>{busyId ? "Loading…" : "Fetch Session"}</span>
          </button>
        </div>
        {pollingError && <p className="mt-2.5 font-mono text-xs text-[#C87A42]">{pollingError}</p>}
      </form>

      {/* Real Session Library */}
      {creations.length === 0 ? (
        <div className="rounded-lg border border-dashed border-[#362C22] bg-[#12100E] p-12 text-center">
          <p className="font-display text-3xl text-[#F1E5D0]">No studio sessions recorded here yet</p>
          <p className="mt-2 text-xs text-[#D5C09C]/75">
            Create a track in Studio or paste an existing Job ID above to inspect its master mix and
            separated stems.
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {creations.map((item) => {
            const title = formatSessionTitle(item.prompt, item.mood);
            const dateDisplay = new Date(item.createdAt).toLocaleString();
            return (
              <div
                key={item.jobId}
                className="flex flex-wrap items-center justify-between gap-4 rounded-md border border-[#362C22] bg-[#191612] px-5 py-4 transition-colors hover:border-[#C87A42]"
              >
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <h3 className="font-display text-xl font-semibold capitalize text-[#F1E5D0]">
                      {title}
                    </h3>
                    <span
                      className={`rounded border px-2 py-0.5 font-mono text-[10px] ${
                        item.status === "completed"
                          ? "border-[#E6A94E]/40 bg-[#E6A94E]/10 text-[#E6A94E]"
                          : item.status === "validation_failed" || item.status === "failed"
                            ? "border-[#8A3F40] bg-[#8A3F40]/25 text-[#F1E5D0]"
                            : "border-[#362C22] bg-[#0C0B09] text-[#D5C09C]"
                      }`}
                    >
                      {item.status}
                    </span>
                  </div>

                  <p className="truncate text-xs text-[#D5C09C]/80">{item.prompt}</p>

                  <div className="flex flex-wrap items-center gap-4 pt-0.5 font-mono text-[10px] text-[#D5C09C]/65">
                    <span className="text-[#E6A94E]">{item.jobId.slice(0, 8)}</span>
                    <span className="inline-flex items-center gap-1">
                      <Clock className="h-3 w-3" /> {item.durationSeconds}s
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <Calendar className="h-3 w-3" /> {dateDisplay}
                    </span>
                  </div>
                </div>

                <button
                  type="button"
                  disabled={busyId === item.jobId}
                  onClick={() => {
                    setBusyId(item.jobId);
                    void onLoadJob(item.jobId).finally(() => setBusyId(null));
                  }}
                  className="inline-flex items-center gap-1.5 rounded border border-[#E6A94E]/50 bg-[#211C17] px-4 py-2 text-xs font-medium text-[#E6A94E] transition-colors hover:bg-[#E6A94E] hover:text-[#0C0B09]"
                >
                  <span>{busyId === item.jobId ? "Opening…" : "Open Session"}</span>
                  <ArrowUpRight className="h-3.5 w-3.5" />
                </button>
              </div>
            );
          })}
        </div>
      )}
    </motion.div>
  );
};
