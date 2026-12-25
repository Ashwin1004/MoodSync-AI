import React, { useEffect, useMemo, useRef, useState } from "react";
import { motion } from "framer-motion";
import {
  CheckCircle2,
  Download,
  FileJson,
  Pause,
  Play,
  ShieldAlert,
  SkipBack,
  SkipForward,
  Volume2,
  VolumeX,
} from "lucide-react";
import { AudioVisualizer } from "./AudioVisualizer";
import { moodSyncApi, resolveBackendUrl } from "../services/api";
import {
  decodeAudioWaveformPeaks,
  type AudioEnergyLevels,
  type StudioAudioAnalyzer,
} from "../services/audioAnalyzer";
import type { JobStatusResponse, MusicManifest } from "../types/api";

interface MixPlayerProps {
  job: JobStatusResponse;
  manifest: MusicManifest | null;
  analyzer: StudioAudioAnalyzer;
  pauseSignal?: number;
  onPlaybackStateChange: (playing: boolean) => void;
  audioEnergyRef: React.MutableRefObject<AudioEnergyLevels | null>;
  canGoPrevious: boolean;
  canGoNext: boolean;
  onPreviousTrack?: () => void;
  onNextTrack?: () => void;
}

function formatCheckFlag(val: boolean | null | undefined): string {
  if (val === true) return "PASS";
  if (val === false) return "FAIL";
  return "Pending";
}

function formatTime(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "0:00";
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${mins}:${secs.toString().padStart(2, "0")}`;
}

function deriveTrackTitle(prompt?: string, mood?: string): string {
  if (!prompt) return mood ? `${mood} Studio Session` : "MoodSync Studio Master";
  const cleaned = prompt
    .replace(/^(create|generate)\s+(an?\s+)?(original\s+)?/i, "")
    .replace(/[.,!?].*$/, "")
    .trim();
  if (!cleaned) return "MoodSync Studio Master";
  return cleaned.length > 56 ? `${cleaned.slice(0, 53)}…` : cleaned;
}

const GenerativeLabelArt: React.FC<{ jobId: string; keyLabel?: string | null }> = ({
  jobId,
  keyLabel,
}) => {
  const seed = useMemo(() => {
    let acc = 0;
    for (let i = 0; i < jobId.length; i += 1) acc += jobId.charCodeAt(i);
    return acc;
  }, [jobId]);

  const rotA = (seed * 17) % 360;
  const rotB = (seed * 31) % 360;

  return (
    <svg viewBox="0 0 100 100" className="h-20 w-20 rounded-full border border-[#E6A94E]/60 bg-[#191612]">
      <defs>
        <radialGradient id={`lbl-${jobId.slice(0, 6)}`} cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#8A3F40" />
          <stop offset="70%" stopColor="#292119" />
          <stop offset="100%" stopColor="#0C0B09" />
        </radialGradient>
      </defs>
      <circle cx="50" cy="50" r="49" fill={`url(#lbl-${jobId.slice(0, 6)})`} />
      <g transform={`rotate(${rotA} 50 50)`} stroke="#E6A94E" strokeWidth="0.8" fill="none" opacity="0.75">
        <circle cx="50" cy="50" r="34" strokeDasharray="4 3" />
        <polygon points="50,14 82,68 18,68" />
      </g>
      <g transform={`rotate(${rotB} 50 50)`} stroke="#C87A42" strokeWidth="0.7" fill="none" opacity="0.75">
        <polygon points="50,18 78,64 22,64" />
      </g>
      <circle cx="50" cy="50" r="7" fill="#0C0B09" stroke="#F1E5D0" strokeWidth="1" />
      {keyLabel && (
        <text
          x="50"
          y="82"
          textAnchor="middle"
          fill="#F1E5D0"
          fontSize="6.5"
          fontFamily="JetBrains Mono, monospace"
        >
          {keyLabel.toUpperCase()}
        </text>
      )}
    </svg>
  );
};

export const MixPlayer: React.FC<MixPlayerProps> = ({
  job,
  manifest,
  analyzer,
  pauseSignal = 0,
  onPlaybackStateChange,
  audioEnergyRef,
  canGoPrevious,
  canGoNext,
  onPreviousTrack,
  onNextTrack,
}) => {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const rafRef = useRef<number | null>(null);

  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(manifest?.duration?.actual_s || 0);
  const [volume, setVolume] = useState(0.92);
  const [muted, setMuted] = useState(false);
  const [waveformPeaks, setWaveformPeaks] = useState<number[] | null>(null);
  const [downloadBusy, setDownloadBusy] = useState<string | null>(null);
  const [audioError, setAudioError] = useState<string | null>(null);

  const streamUrl = useMemo(() => {
    const raw = job.result_urls?.mix_mp3 || job.result_urls?.mix_wav;
    return raw ? resolveBackendUrl(raw) : null;
  }, [job.result_urls]);

  useEffect(() => {
    audioRef.current?.pause();
    setIsPlaying(false);
    setCurrentTime(0);
    setDuration(0);
    setAudioError(null);
    setWaveformPeaks(null);
    onPlaybackStateChange(false);
  }, [job.job_id, onPlaybackStateChange]);

  // Seed duration from manifest once it finishes loading without interrupting active playback
  useEffect(() => {
    const fallbackDuration = manifest?.duration?.actual_s;
    if (fallbackDuration && Number.isFinite(fallbackDuration)) {
      setDuration((prev) => (prev > 0 ? prev : fallbackDuration));
    }
  }, [manifest?.duration?.actual_s]);

  // Pause MixPlayer cleanly when StemsConsole starts playing
  useEffect(() => {
    if (pauseSignal <= 0) return;
    const el = audioRef.current;
    if (el && !el.paused) {
      el.pause();
    }
    setIsPlaying(false);
    onPlaybackStateChange(false);
  }, [pauseSignal, onPlaybackStateChange]);

  // Decode actual audio waveform peaks for custom timeline
  useEffect(() => {
    if (!streamUrl) return;
    const controller = new AbortController();
    void decodeAudioWaveformPeaks(streamUrl, 96, controller.signal).then((peaks) => {
      if (peaks) setWaveformPeaks(peaks);
    });
    return () => controller.abort();
  }, [streamUrl]);

  useEffect(() => {
    if (!audioRef.current) return;
    const eff = muted ? 0 : volume;
    audioRef.current.volume = eff;
    analyzer.setVolume(eff);
  }, [analyzer, volume, muted]);

  useEffect(() => {
    const tick = () => {
      if (isPlaying) {
        audioEnergyRef.current = analyzer.sampleLevels();
        rafRef.current = requestAnimationFrame(tick);
      } else {
        audioEnergyRef.current = null;
      }
    };
    if (isPlaying) {
      rafRef.current = requestAnimationFrame(tick);
    }
    return () => {
      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
    };
  }, [analyzer, audioEnergyRef, isPlaying]);

  const togglePlayback = async () => {
    const el = audioRef.current;
    if (!el || !streamUrl) return;
    setAudioError(null);
    try {
      if (isPlaying) {
        el.pause();
        setIsPlaying(false);
        onPlaybackStateChange(false);
      } else {
        analyzer.setExternalAnalyser(null);
        analyzer.attachMediaElement(el);
        await el.play();
        setIsPlaying(true);
        onPlaybackStateChange(true);
      }
    } catch (err) {
      setIsPlaying(false);
      onPlaybackStateChange(false);
      setAudioError(
        err instanceof Error ? err.message : "Audio playback failed in this browser."
      );
    }
  };

  const handleSeek = (val: number) => {
    setCurrentTime(val);
    if (audioRef.current) {
      audioRef.current.currentTime = val;
    }
  };

  const handleWaveformClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (duration <= 0) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const pct = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    handleSeek(pct * duration);
  };

  const handleDownload = async (artifactUrl: string, filename: string, key: string) => {
    setDownloadBusy(key);
    try {
      await moodSyncApi.downloadArtifact(artifactUrl, filename);
    } catch (err) {
      setAudioError(err instanceof Error ? err.message : "Artifact download failed.");
    } finally {
      setDownloadBusy(null);
    }
  };

  if (!streamUrl) return null;

  const trackTitle = deriveTrackTitle(manifest?.prompt, manifest?.music_plan?.mood);
  const originalPrompt = manifest?.prompt || "Master audio loaded from backend session";
  const progressRatio = duration > 0 ? Math.min(1, currentTime / duration) : 0;

  return (
    <motion.section
      initial={{ opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.45 }}
      className="rounded-lg border border-[#362C22] bg-[#191612] p-6 shadow-console md:p-8"
    >
      <audio
        ref={audioRef}
        src={streamUrl}
        crossOrigin="anonymous"
        preload="metadata"
        onTimeUpdate={() => setCurrentTime(audioRef.current?.currentTime || 0)}
        onLoadedMetadata={() => {
          if (audioRef.current?.duration && Number.isFinite(audioRef.current.duration)) {
            setDuration(audioRef.current.duration);
          }
        }}
        onEnded={() => {
          setIsPlaying(false);
          onPlaybackStateChange(false);
        }}
        onError={() => {
          setIsPlaying(false);
          onPlaybackStateChange(false);
          setAudioError("Unable to stream master audio from backend.");
        }}
      />

      <div className="grid items-center gap-8 lg:grid-cols-12">
        {/* Luxury Vinyl Deck & Procedural Label Art */}
        <div className="flex justify-center lg:col-span-4">
          <div className="relative flex h-60 w-60 items-center justify-center rounded-xl border border-[#362C22] bg-[#0C0B09] p-4 shadow-inner">
            {/* Mechanical Tonearm */}
            <div
              className={`absolute right-5 top-4 z-10 h-24 w-1.5 origin-top rounded-full bg-gradient-to-b from-[#F1E5D0] via-[#D5C09C] to-[#C87A42] transition-transform duration-500 ${
                isPlaying ? "rotate-[24deg]" : "rotate-[5deg]"
              }`}
            >
              <span className="absolute -left-1.5 -top-1 h-4 w-4 rounded-full border border-[#E6A94E] bg-[#211C17]" />
            </div>

            {/* Spinning Vinyl Platter */}
            <div
              className={`relative flex h-48 w-48 items-center justify-center rounded-full border border-[#362C22] bg-[radial-gradient(circle_at_center,#292119_0%,#0C0B09_35%,#191612_38%,#0C0B09_56%,#211C17_58%,#0C0B09_100%)] shadow-2xl ${
                isPlaying ? "vinyl-spinning" : "vinyl-paused"
              }`}
            >
              <div className="absolute inset-3 rounded-full border border-[#E6A94E]/20" />
              <div className="absolute inset-7 rounded-full border border-[#D5C09C]/10" />
              <GenerativeLabelArt jobId={job.job_id} keyLabel={manifest?.key?.planned} />
            </div>
          </div>
        </div>

        {/* Full-Width Mix Transport, Real Waveform & FFT Visualizer */}
        <div className="space-y-5 lg:col-span-8">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-[11px] uppercase tracking-[0.22em] text-[#E6A94E]">
                  Master Bus Output
                </span>
                {job.validation_passed ? (
                  <span className="inline-flex items-center gap-1 rounded border border-[#E6A94E]/40 bg-[#E6A94E]/10 px-2 py-0.5 font-mono text-[10px] text-[#E6A94E]">
                    <CheckCircle2 className="h-3 w-3" /> Quality Validated
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded border border-[#8A3F40] bg-[#8A3F40]/25 px-2 py-0.5 font-mono text-[10px] text-[#F1E5D0]">
                    <ShieldAlert className="h-3 w-3 text-[#C87A42]" /> {job.status}
                  </span>
                )}
              </div>

              <h3 className="mt-1.5 font-display text-3xl font-semibold capitalize text-[#F1E5D0]">
                {trackTitle}
              </h3>
              <p className="mt-1.5 text-xs leading-relaxed text-[#D5C09C]/80">{originalPrompt}</p>
            </div>
          </div>

          {/* Interactive Decoded Waveform Timeline + Controls */}
          <div className="space-y-4 rounded-md border border-[#362C22] bg-[#12100E] p-4">
            {/* Clickable Real Waveform Scrub Bar */}
            <div>
              <div
                onClick={handleWaveformClick}
                role="slider"
                tabIndex={0}
                aria-label="Waveform seek timeline"
                aria-valuemin={0}
                aria-valuemax={Math.round(duration)}
                aria-valuenow={Math.round(currentTime)}
                onKeyDown={(e) => {
                  if (e.key === "ArrowRight") handleSeek(Math.min(duration, currentTime + 2));
                  if (e.key === "ArrowLeft") handleSeek(Math.max(0, currentTime - 2));
                }}
                className="flex h-12 cursor-pointer items-center gap-[2px] rounded bg-[#0C0B09] px-2.5"
              >
                {(waveformPeaks || Array.from({ length: 72 }, () => 0.2)).map((peak, idx, arr) => {
                  const barRatio = idx / arr.length;
                  const played = barRatio <= progressRatio;
                  return (
                    <span
                      key={idx}
                      style={{ height: `${Math.max(12, Math.round(peak * 92))}%` }}
                      className={`flex-1 rounded-full transition-colors ${
                        played
                          ? "bg-[#E6A94E]"
                          : waveformPeaks
                            ? "bg-[#362C22] hover:bg-[#C87A42]/70"
                            : "bg-[#292119]"
                      }`}
                    />
                  );
                })}
              </div>

              <div className="mt-2 flex items-center justify-between font-mono text-[11px] text-[#D5C09C]/80">
                <span>{formatTime(currentTime)}</span>
                <span className="text-[10px] text-[#D5C09C]/50">
                  {waveformPeaks ? "Decoded Master Waveform" : "Loading waveform buffer…"}
                </span>
                <span>{formatTime(duration)}</span>
              </div>
            </div>

            {/* Transport + Volume Row */}
            <div className="flex flex-wrap items-center justify-between gap-4 border-t border-[#362C22]/70 pt-3">
              <div className="flex items-center gap-2.5">
                {(canGoPrevious || canGoNext) && (
                  <button
                    type="button"
                    disabled={!canGoPrevious}
                    onClick={onPreviousTrack}
                    aria-label="Previous session track"
                    className="rounded-full border border-[#362C22] bg-[#211C17] p-2 text-[#D5C09C] hover:border-[#E6A94E] hover:text-[#F1E5D0] disabled:opacity-35"
                  >
                    <SkipBack className="h-4 w-4" />
                  </button>
                )}

                <button
                  type="button"
                  onClick={() => void togglePlayback()}
                  aria-label={isPlaying ? "Pause full mix" : "Play full mix"}
                  className="flex h-11 w-11 items-center justify-center rounded-full bg-[#E6A94E] text-[#0C0B09] shadow-amberGlow transition-colors hover:bg-[#F1E5D0]"
                >
                  {isPlaying ? <Pause className="h-5 w-5" /> : <Play className="ml-0.5 h-5 w-5" />}
                </button>

                {(canGoPrevious || canGoNext) && (
                  <button
                    type="button"
                    disabled={!canGoNext}
                    onClick={onNextTrack}
                    aria-label="Next session track"
                    className="rounded-full border border-[#362C22] bg-[#211C17] p-2 text-[#D5C09C] hover:border-[#E6A94E] hover:text-[#F1E5D0] disabled:opacity-35"
                  >
                    <SkipForward className="h-4 w-4" />
                  </button>
                )}
              </div>

              <div className="flex items-center gap-2.5">
                <button
                  type="button"
                  onClick={() => setMuted((m) => !m)}
                  aria-label={muted ? "Unmute mix" : "Mute mix"}
                  className="text-[#D5C09C]/80 hover:text-[#F1E5D0]"
                >
                  {muted || volume === 0 ? (
                    <VolumeX className="h-4 w-4 text-[#8A3F40]" />
                  ) : (
                    <Volume2 className="h-4 w-4" />
                  )}
                </button>
                <input
                  type="range"
                  min={0}
                  max={1}
                  step={0.02}
                  value={muted ? 0 : volume}
                  onChange={(e) => {
                    setMuted(false);
                    setVolume(Number(e.target.value));
                  }}
                  aria-label="Master volume"
                  className="studio-slider w-24"
                />
              </div>
            </div>

            {/* Real Web Audio Spectrum Analyzer */}
            <div className="border-t border-[#362C22]/70 pt-3">
              <AudioVisualizer
                analyzer={analyzer}
                isPlaying={isPlaying}
                heightPx={56}
                barCount={56}
              />
            </div>

            {audioError && <p className="font-mono text-xs text-[#C87A42]">{audioError}</p>}
          </div>

          {/* Acoustic Specs & Downloads */}
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex flex-wrap gap-3 font-mono text-[11px] text-[#D5C09C]/80">
              {manifest?.loudness && (
                <span>
                  Loudness:{" "}
                  <strong className="text-[#F1E5D0]">{manifest.loudness.integrated_lufs} LUFS</strong>
                </span>
              )}
              {manifest?.loudness && (
                <span>
                  Peak:{" "}
                  <strong className="text-[#F1E5D0]">{manifest.loudness.true_peak_dbtp} dBTP</strong>
                </span>
              )}
              {manifest?.tempo?.measured_bpm && (
                <span>
                  BPM: <strong className="text-[#F1E5D0]">{manifest.tempo.measured_bpm}</strong>
                </span>
              )}
              {manifest?.key?.planned && (
                <span>
                  Key: <strong className="text-[#F1E5D0]">{manifest.key.planned}</strong>
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {job.result_urls?.mix_wav && (
                <button
                  type="button"
                  disabled={downloadBusy === "mix_wav"}
                  onClick={() =>
                    void handleDownload(
                      job.result_urls!.mix_wav!,
                      `moodsync_${job.job_id.slice(0, 8)}_mix.wav`,
                      "mix_wav"
                    )
                  }
                  className="inline-flex items-center gap-1.5 rounded border border-[#E6A94E]/50 bg-[#211C17] px-3 py-1.5 text-xs font-medium text-[#E6A94E] transition-colors hover:bg-[#E6A94E] hover:text-[#0C0B09]"
                >
                  <Download className="h-3.5 w-3.5" />
                  <span>{downloadBusy === "mix_wav" ? "Saving…" : "Mix WAV"}</span>
                </button>
              )}
              {job.result_urls?.mix_mp3 && (
                <button
                  type="button"
                  disabled={downloadBusy === "mix_mp3"}
                  onClick={() =>
                    void handleDownload(
                      job.result_urls!.mix_mp3!,
                      `moodsync_${job.job_id.slice(0, 8)}_mix.mp3`,
                      "mix_mp3"
                    )
                  }
                  className="inline-flex items-center gap-1.5 rounded border border-[#362C22] bg-[#211C17] px-3 py-1.5 text-xs font-medium text-[#F1E5D0] hover:border-[#C87A42]"
                >
                  <Download className="h-3.5 w-3.5" />
                  <span>{downloadBusy === "mix_mp3" ? "Saving…" : "Mix MP3"}</span>
                </button>
              )}
              {job.result_urls?.manifest && (
                <button
                  type="button"
                  disabled={downloadBusy === "manifest"}
                  onClick={() =>
                    void handleDownload(
                      job.result_urls!.manifest!,
                      `moodsync_${job.job_id.slice(0, 8)}_manifest.json`,
                      "manifest"
                    )
                  }
                  className="inline-flex items-center gap-1.5 rounded border border-[#362C22] bg-[#12100E] px-3 py-1.5 font-mono text-[11px] text-[#D5C09C]/80 hover:text-[#F1E5D0]"
                >
                  <FileJson className="h-3.5 w-3.5" />
                  <span>Manifest</span>
                </button>
              )}
            </div>
          </div>

          {/* Transparent Validation & Instrument Grouping Report */}
          <div className="rounded border border-[#362C22] bg-[#12100E] px-4 py-3 text-xs text-[#D5C09C]/80">
            <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[10px]">
              <span className="uppercase tracking-wider text-[#C87A42]">Acoustic Inspection Report</span>
              <span>
                Tech: {formatCheckFlag(job.technical_validation_passed)} · Separation:{" "}
                {formatCheckFlag(job.stem_separation_passed)} · Fidelity:{" "}
                {formatCheckFlag(job.prompt_fidelity_passed)}
              </span>
            </div>
            <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1 font-mono text-[11px]">
              {job.requested_instruments.length > 0 && (
                <span>
                  Requested:{" "}
                  <strong className="text-[#F1E5D0]">{job.requested_instruments.join(", ")}</strong>
                </span>
              )}
              {job.detected_instruments.length > 0 && (
                <span>
                  Verified/Grouped:{" "}
                  <strong className="text-[#E6A94E]">{job.detected_instruments.join(", ")}</strong>
                </span>
              )}
              {job.missing_required_instruments.length > 0 && (
                <span>
                  Missing:{" "}
                  <strong className="text-[#E68A73]">
                    {job.missing_required_instruments.join(", ")}
                  </strong>
                </span>
              )}
            </div>
            {job.warnings.slice(0, 3).map((w, idx) => (
              <p key={idx} className="mt-1 text-[11px] leading-relaxed text-[#D5C09C]/75">
                • {w}
              </p>
            ))}
          </div>
        </div>
      </div>
    </motion.section>
  );
};
