import React, { useEffect, useMemo, useRef, useState } from "react";
import { motion } from "framer-motion";
import {
  AlertTriangle,
  Download,
  Loader2,
  Pause,
  Play,
  Sliders,
  Volume2,
  VolumeX,
} from "lucide-react";
import { STEM_METADATA } from "../data/studioPresets";
import { moodSyncApi } from "../services/api";
import {
  CORE_EXPECTED_STEMS,
  classifyStemStatus,
  resolveStemAudioUrls,
} from "../services/stemStatus";
import {
  decodeAudioWaveformPeaks,
  type AudioEnergyLevels,
  type StudioAudioAnalyzer,
} from "../services/audioAnalyzer";
import { StemMixerEngine } from "../services/stemMixerEngine";
import type { JobStatusResponse, MusicManifest } from "../types/api";

interface StemsConsoleProps {
  job: JobStatusResponse;
  manifest: MusicManifest | null;
  analyzer: StudioAudioAnalyzer;
  pauseSignal?: number;
  onStemPlaybackChange: (playing: boolean) => void;
  audioEnergyRef: React.MutableRefObject<AudioEnergyLevels | null>;
}

interface StemStripState {
  volume: number;
  muted: boolean;
  solo: boolean;
  playing: boolean;
  loadState: "loading" | "ready" | "error";
  playbackError: string | null;
  peaks: number[] | null;
  meterRms: number;
  meterPeak: number;
}

const WarmVuMeter: React.FC<{ rms: number; peak: number; isMuted?: boolean }> = ({
  rms,
  peak,
  isMuted,
}) => {
  const segments = 12;
  const activeCount = isMuted ? 0 : Math.min(segments, Math.round(rms * segments * 1.45));
  const peakIndex = isMuted ? -1 : Math.min(segments - 1, Math.floor(peak * segments * 1.25));

  return (
    <div className="flex items-center gap-[3px]" aria-label="Analog VU meter">
      {Array.from({ length: segments }).map((_, idx) => {
        const isLit = idx < activeCount;
        const isPeakHold = idx === peakIndex && peak > 0.05;
        let bg = "#292119";
        if (isLit || isPeakHold) {
          if (idx >= segments - 2) bg = "#8A3F40";
          else if (idx >= segments - 5) bg = "#C87A42";
          else bg = "#E6A94E";
        }
        return (
          <span
            key={idx}
            style={{ backgroundColor: bg }}
            className="h-3 w-1.5 rounded-[1px] transition-colors duration-75"
          />
        );
      })}
    </div>
  );
};

export const StemsConsole: React.FC<StemsConsoleProps> = ({
  job,
  manifest,
  analyzer,
  pauseSignal = 0,
  onStemPlaybackChange,
  audioEnergyRef,
}) => {
  // IMPORTANT: depend ONLY on `job.result_urls` (NOT `manifest?.stem_details`) so async manifest
  // loading never tears down and recreates AudioContext mid-session!
  const availableStems = useMemo(
    () => resolveStemAudioUrls(job.result_urls),
    [job.result_urls]
  );

  const missingCoreStems = useMemo(() => {
    const urls = job.result_urls;
    if (!urls) return CORE_EXPECTED_STEMS;
    return CORE_EXPECTED_STEMS.filter((k) => !urls[k]);
  }, [job.result_urls]);

  const mixerRef = useRef<StemMixerEngine | null>(null);
  const audioElsRef = useRef<Record<string, HTMLAudioElement | null>>({});
  const [stripState, setStripState] = useState<Record<string, StemStripState>>({});
  const [masterVolume, setMasterVolume] = useState(0.92);
  const [masterMuted, setMasterMuted] = useState(false);
  const [masterMeter, setMasterMeter] = useState({ rms: 0, peak: 0 });
  const [downloadingKey, setDownloadingKey] = useState<string | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);

  // Create Web Audio StemMixerEngine ONCE per job.job_id and dispose cleanly on job change/unmount
  useEffect(() => {
    const engine = new StemMixerEngine();
    mixerRef.current = engine;
    const init: Record<string, StemStripState> = {};
    availableStems.forEach((s) => {
      const existingEl = audioElsRef.current[s.key];
      const alreadyReady = Boolean(existingEl && existingEl.readyState >= 1);
      init[s.key] = {
        volume: 0.9,
        muted: false,
        solo: false,
        playing: false,
        loadState: alreadyReady ? "ready" : "loading",
        playbackError: null,
        peaks: null,
        meterRms: 0,
        meterPeak: 0,
      };
    });
    setStripState(init);
    setDownloadError(null);
    onStemPlaybackChange(false);

    return () => {
      analyzer.setExternalAnalyser(null);
      engine.dispose();
      mixerRef.current = null;
      onStemPlaybackChange(false);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.job_id]);

  // Pause active stems cleanly when MixPlayer starts playing
  useEffect(() => {
    if (pauseSignal <= 0) return;
    mixerRef.current?.pauseAll();
    setStripState((prev) => {
      const next = { ...prev };
      Object.keys(next).forEach((k) => {
        if (next[k].playing) {
          next[k] = { ...next[k], playing: false };
        }
      });
      return next;
    });
    onStemPlaybackChange(false);
  }, [pauseSignal, onStemPlaybackChange]);

  // Decode real dBFS-scaled waveform peaks for each separated WAV stem (normalizeToPeak = false)
  useEffect(() => {
    if (availableStems.length === 0) return;
    const controller = new AbortController();
    availableStems.forEach((stem) => {
      void decodeAudioWaveformPeaks(stem.url, 48, controller.signal, false).then((peaks) => {
        if (!peaks) return;
        setStripState((prev) =>
          prev[stem.key] ? { ...prev, [stem.key]: { ...prev[stem.key], peaks } } : prev
        );
      });
    });
    return () => controller.abort();
  }, [availableStems]);

  const anyStemPlaying = useMemo(
    () => Object.values(stripState).some((st) => st.playing),
    [stripState]
  );

  useEffect(() => {
    onStemPlaybackChange(anyStemPlaying);
    if (!anyStemPlaying) {
      setMasterMeter({ rms: 0, peak: 0 });
      return;
    }

    const engine = mixerRef.current;
    if (engine) {
      analyzer.setExternalAnalyser(engine.getMasterAnalyser());
    }

    let rafId = 0;
    let lastUiTick = 0;
    const loop = (now: number) => {
      if (!mixerRef.current) return;
      audioEnergyRef.current = analyzer.sampleLevels();

      if (now - lastUiTick > 65) {
        lastUiTick = now;
        const m = mixerRef.current.sampleMasterMeter();
        setMasterMeter(m);
        setStripState((prev) => {
          const next = { ...prev };
          availableStems.forEach((s) => {
            if (next[s.key]) {
              const chM = mixerRef.current!.sampleStemMeter(s.key);
              next[s.key] = { ...next[s.key], meterRms: chM.rms, meterPeak: chM.peak };
            }
          });
          return next;
        });
      }
      rafId = requestAnimationFrame(loop);
    };

    rafId = requestAnimationFrame(loop);
    return () => {
      cancelAnimationFrame(rafId);
      audioEnergyRef.current = null;
    };
  }, [analyzer, anyStemPlaying, audioEnergyRef, availableStems, onStemPlaybackChange]);

  const registerAudioRef = (key: string) => (el: HTMLAudioElement | null) => {
    audioElsRef.current[key] = el;
    if (el && mixerRef.current) {
      mixerRef.current.registerStem(key, el);
    }
  };

  const updateChannel = (key: string, patch: Partial<StemStripState>) => {
    setStripState((prev) => {
      const curr = prev[key];
      if (!curr) return prev;
      const updated = { ...curr, ...patch };
      mixerRef.current?.setStemMixState(key, {
        volume: updated.volume,
        muted: updated.muted,
        solo: updated.solo,
      });
      return { ...prev, [key]: updated };
    });
  };

  const handleToggleAllSynced = async () => {
    if (!mixerRef.current) return;
    if (anyStemPlaying) {
      mixerRef.current.pauseAll();
      setStripState((prev) => {
        const next = { ...prev };
        Object.keys(next).forEach((k) => {
          next[k] = { ...next[k], playing: false };
        });
        return next;
      });
    } else {
      const errs = await mixerRef.current.playAllSynced();
      setStripState((prev) => {
        const next = { ...prev };
        Object.keys(next).forEach((k) => {
          const playErr = errs[k] ?? null;
          next[k] = { ...next[k], playing: playErr === null, playbackError: playErr };
        });
        return next;
      });
    }
  };

  const handleToggleSingle = async (key: string) => {
    if (!mixerRef.current) return;
    try {
      const isNowPlaying = await mixerRef.current.toggleSingleStem(key);
      updateChannel(key, { playing: isNowPlaying, playbackError: null });
    } catch (err) {
      updateChannel(key, {
        playing: false,
        playbackError: err instanceof Error ? err.message : "Failed to play stem audio.",
      });
    }
  };

  const handleMasterVolume = (v: number) => {
    setMasterMuted(false);
    setMasterVolume(v);
    mixerRef.current?.setMasterMixState(v, false);
  };

  const handleMasterMute = () => {
    const nextMuted = !masterMuted;
    setMasterMuted(nextMuted);
    mixerRef.current?.setMasterMixState(masterVolume, nextMuted);
  };

  if (availableStems.length === 0 && missingCoreStems.length === 0) return null;

  const sepProvider = manifest?.providers?.stem_separation;
  const anySoloed = Object.values(stripState).some((st) => st.solo);

  return (
    <motion.section
      initial={{ opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.45, delay: 0.05 }}
      className="rounded-lg border border-[#362C22] bg-[#191612] p-6 shadow-console md:p-8"
    >
      {/* Console Header + Master Output Strip */}
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[#362C22] pb-5">
        <div>
          <div className="flex items-center gap-2 font-mono text-[11px] uppercase tracking-[0.22em] text-[#C87A42]">
            <Sliders className="h-3.5 w-3.5" />
            <span>Analog Stem Mixing Console</span>
          </div>
          <h3 className="mt-1 font-display text-3xl font-semibold text-[#F1E5D0]">
            Separated Stems ({availableStems.length} Channels)
          </h3>
          {sepProvider && (
            <p className="mt-1 font-mono text-[11px] text-[#D5C09C]/75">
              Provider: <span className="text-[#F1E5D0]">{sepProvider.provider}</span> ({sepProvider.model})
            </p>
          )}
        </div>

        {/* Master Output Section */}
        <div className="flex flex-wrap items-center gap-4 rounded-md border border-[#362C22] bg-[#12100E] px-4 py-3">
          <button
            type="button"
            disabled={availableStems.length === 0}
            onClick={() => void handleToggleAllSynced()}
            className="inline-flex items-center gap-2 rounded bg-[#E6A94E] px-3.5 py-2 text-xs font-semibold text-[#0C0B09] shadow-amberGlow hover:bg-[#F1E5D0] disabled:opacity-50"
          >
            {anyStemPlaying ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
            <span>{anyStemPlaying ? "Pause Mix Bus" : "Play Synced Stems"}</span>
          </button>

          <div className="flex items-center gap-2.5 sm:border-l sm:border-[#362C22] sm:pl-4">
            <button
              type="button"
              onClick={handleMasterMute}
              aria-label={masterMuted ? "Unmute master stem bus" : "Mute master stem bus"}
              className="text-[#D5C09C] hover:text-[#F1E5D0]"
            >
              {masterMuted || masterVolume === 0 ? (
                <VolumeX className="h-4 w-4 text-[#8A3F40]" />
              ) : (
                <Volume2 className="h-4 w-4 text-[#E6A94E]" />
              )}
            </button>
            <input
              type="range"
              min={0}
              max={1}
              step={0.02}
              value={masterMuted ? 0 : masterVolume}
              onChange={(e) => handleMasterVolume(Number(e.target.value))}
              aria-label="Stem master bus volume"
              className="studio-slider w-20"
            />
          </div>

          <div className="sm:border-l sm:border-[#362C22] sm:pl-4">
            <div className="mb-1 font-mono text-[9px] uppercase tracking-wider text-[#D5C09C]/70">
              Master VU
            </div>
            <WarmVuMeter rms={masterMeter.rms} peak={masterMeter.peak} isMuted={masterMuted} />
          </div>
        </div>
      </div>

      {downloadError && (
        <div className="mt-4 rounded border border-[#8A3F40] bg-[#8A3F40]/20 px-4 py-2.5 font-mono text-xs text-[#F1E5D0]">
          Download error: {downloadError}
        </div>
      )}

      {/* Individual Stem Channel Strips */}
      <div className="mt-5 space-y-3">
        {availableStems.map((stem) => {
          const st = stripState[stem.key] || {
            volume: 0.9,
            muted: false,
            solo: false,
            playing: false,
            loadState: "loading" as const,
            playbackError: null,
            peaks: null,
            meterRms: 0,
            meterPeak: 0,
          };
          const meta = STEM_METADATA[stem.key] || {
            label: stem.key,
            subtitle: "Separated Stem",
            color: "#E6A94E",
            channelTag: "CH",
          };
          const detail = manifest?.stem_details?.[stem.key];
          const assessment = classifyStemStatus(stem.key, detail, job);
          const isMutedBySolo = anySoloed && !st.solo;
          const channelMuted = st.muted || isMutedBySolo || masterMuted;

          return (
            <div
              key={stem.key}
              className={`rounded-md border px-4 py-4 transition-colors ${
                assessment.severity === "warning"
                  ? "border-[#8A3F40]/80 bg-[#12100E]"
                  : st.playing
                    ? "border-[#E6A94E]/65 bg-[#211C17]"
                    : "border-[#362C22] bg-[#12100E] hover:bg-[#191612]"
              }`}
            >
              <audio
                key={`${job.job_id}-${stem.key}`}
                ref={registerAudioRef(stem.key)}
                src={stem.url}
                crossOrigin="anonymous"
                preload="metadata"
                onLoadStart={() => updateChannel(stem.key, { loadState: "loading", playbackError: null })}
                onLoadedMetadata={() => updateChannel(stem.key, { loadState: "ready", playbackError: null })}
                onCanPlay={() => updateChannel(stem.key, { loadState: "ready", playbackError: null })}
                onEnded={() => updateChannel(stem.key, { playing: false })}
                onPause={() => updateChannel(stem.key, { playing: false })}
                onPlay={() => updateChannel(stem.key, { playing: true, playbackError: null })}
                onError={() =>
                  updateChannel(stem.key, {
                    playing: false,
                    loadState: "error",
                    playbackError: `Failed to load ${meta.label} stem audio from ${stem.url}.`,
                  })
                }
              />

              <div className="grid items-center gap-4 lg:grid-cols-12">
                {/* Channel Info & Play */}
                <div className="flex items-center gap-3 lg:col-span-4">
                  <button
                    type="button"
                    disabled={st.loadState === "error"}
                    onClick={() => void handleToggleSingle(stem.key)}
                    aria-label={st.playing ? `Pause ${meta.label}` : `Play ${meta.label}`}
                    className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full border transition-colors disabled:opacity-40 ${
                      st.playing
                        ? "border-[#E6A94E] bg-[#E6A94E] text-[#0C0B09]"
                        : "border-[#362C22] bg-[#211C17] text-[#F1E5D0] hover:border-[#E6A94E]"
                    }`}
                  >
                    {st.loadState === "loading" && !st.playing ? (
                      <Loader2 className="h-4 w-4 animate-spin text-[#D5C09C]" />
                    ) : st.playing ? (
                      <Pause className="h-4 w-4" />
                    ) : (
                      <Play className="ml-0.5 h-4 w-4" />
                    )}
                  </button>

                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-[10px] text-[#E6A94E]">{meta.channelTag}</span>
                      <span className="text-sm font-semibold text-[#F1E5D0]">{meta.label}</span>
                      <span
                        className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[10px] ${
                          assessment.severity === "active"
                            ? "bg-[#E6A94E]/15 text-[#E6A94E]"
                            : assessment.severity === "warning"
                              ? "border border-[#8A3F40] bg-[#8A3F40]/35 text-[#F1E5D0]"
                              : assessment.severity === "muted_info"
                                ? "border border-[#362C22] bg-[#191612] text-[#D5C09C]/75"
                                : "bg-[#211C17] text-[#D5C09C]"
                        }`}
                      >
                        {assessment.severity === "warning" && (
                          <AlertTriangle className="h-2.5 w-2.5 text-[#E6A94E]" />
                        )}
                        <span>{assessment.badgeLabel}</span>
                      </span>
                    </div>
                    <p className="truncate font-mono text-[10px] text-[#D5C09C]/75">
                      {meta.subtitle}
                      {assessment.rmsDisplay ? ` · ${assessment.rmsDisplay}` : ""}
                      {st.muted ? " · MUTED" : isMutedBySolo ? " · MUTED BY SOLO" : ""}
                    </p>
                  </div>
                </div>

                {/* Real dBFS-Scaled Decoded Waveform Strip */}
                <div className="lg:col-span-3">
                  <div className="flex h-10 items-center gap-[2px] rounded bg-[#0C0B09] px-2.5">
                    {(st.peaks || Array.from({ length: 40 }, () => (assessment.isUnusableOrSilent ? 0.04 : 0.14))).map(
                      (p, idx) => (
                        <span
                          key={idx}
                          style={{
                            height: `${Math.max(4, Math.round(p * 92))}%`,
                            backgroundColor: assessment.isUnusableOrSilent
                              ? "#4F3435"
                              : channelMuted
                                ? "#362C22"
                                : meta.color,
                          }}
                          className="flex-1 rounded-full opacity-90 transition-opacity"
                        />
                      )
                    )}
                  </div>
                </div>

                {/* Mute / Solo / Gain Fader / Channel VU / Download */}
                <div className="flex flex-wrap items-center justify-end gap-3 lg:col-span-5">
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => updateChannel(stem.key, { muted: !st.muted })}
                      aria-pressed={st.muted}
                      aria-label={`Mute ${meta.label}`}
                      title="Mute channel without stopping others"
                      className={`rounded border px-2 py-1 font-mono text-[11px] font-semibold transition-colors ${
                        st.muted
                          ? "border-[#8A3F40] bg-[#8A3F40] text-[#F1E5D0]"
                          : "border-[#362C22] bg-[#211C17] text-[#D5C09C] hover:text-[#F1E5D0]"
                      }`}
                    >
                      M
                    </button>
                    <button
                      type="button"
                      onClick={() => updateChannel(stem.key, { solo: !st.solo })}
                      aria-pressed={st.solo}
                      aria-label={`Solo ${meta.label}`}
                      title="Solo channel (mutes other channels)"
                      className={`rounded border px-2 py-1 font-mono text-[11px] font-semibold transition-colors ${
                        st.solo
                          ? "border-[#E6A94E] bg-[#E6A94E] text-[#0C0B09]"
                          : "border-[#362C22] bg-[#211C17] text-[#D5C09C] hover:text-[#F1E5D0]"
                      }`}
                    >
                      S
                    </button>
                  </div>

                  <input
                    type="range"
                    min={0}
                    max={1}
                    step={0.02}
                    value={st.volume}
                    onChange={(e) => updateChannel(stem.key, { volume: Number(e.target.value) })}
                    aria-label={`${meta.label} gain`}
                    className="studio-slider w-20"
                  />

                  <WarmVuMeter rms={st.meterRms} peak={st.meterPeak} isMuted={channelMuted} />

                  <button
                    type="button"
                    disabled={downloadingKey === stem.key}
                    onClick={() => {
                      setDownloadError(null);
                      setDownloadingKey(stem.key);
                      void moodSyncApi
                        .downloadArtifact(
                          stem.url,
                          `moodsync_${job.job_id.slice(0, 8)}_${stem.key}.wav`
                        )
                        .catch((err) => {
                          setDownloadError(
                            err instanceof Error ? err.message : `Failed downloading ${meta.label}.`
                          );
                        })
                        .finally(() => setDownloadingKey(null));
                    }}
                    className="inline-flex items-center gap-1 rounded border border-[#362C22] bg-[#211C17] px-2.5 py-1.5 font-mono text-[11px] text-[#F1E5D0] transition-colors hover:border-[#E6A94E] hover:text-[#E6A94E]"
                  >
                    <Download className="h-3.5 w-3.5" />
                    <span>{downloadingKey === stem.key ? "…" : "WAV"}</span>
                  </button>
                </div>
              </div>

              {/* Explicit Warning / Playback Error Footer when applicable */}
              {(assessment.warningDetail || st.playbackError) && (
                <div className="mt-2.5 flex items-center gap-2 border-t border-[#362C22]/70 pt-2 font-mono text-[11px] text-[#E6A94E]">
                  <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-[#C87A42]" />
                  <span>{st.playbackError || assessment.warningDetail}</span>
                </div>
              )}
            </div>
          );
        })}

        {/* Explicitly show unavailable core stems when not returned by backend */}
        {missingCoreStems.map((missingKey) => {
          const meta = STEM_METADATA[missingKey];
          return (
            <div
              key={`missing-${missingKey}`}
              className="flex items-center justify-between rounded-md border border-dashed border-[#362C22] bg-[#0C0B09]/70 px-4 py-3 text-xs text-[#D5C09C]/65"
            >
              <div className="flex items-center gap-2.5">
                <span className="font-mono text-[10px] text-[#8A3F40]">{meta?.channelTag || "CH"}</span>
                <span className="font-medium text-[#F1E5D0]/70">{meta?.label || missingKey}</span>
              </div>
              <span className="font-mono text-[11px] text-[#8A3F40]">
                Stem Unavailable — not returned by backend
              </span>
            </div>
          );
        })}
      </div>
    </motion.section>
  );
};
