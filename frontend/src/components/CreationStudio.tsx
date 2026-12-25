import React, { useMemo, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Activity,
  AudioLines,
  Disc,
  Drum,
  Guitar,
  KeyboardMusic,
  Layers,
  Loader2,
  MicOff,
  Music4,
  Radio,
  Sparkles,
  Wand2,
} from "lucide-react";
import {
  DURATION_PRESETS,
  EXAMPLE_PROMPTS,
  MOOD_PRESETS,
  MUSICAL_KEYS,
  STUDIO_INSTRUMENTS,
  type InstrumentOption,
} from "../data/studioPresets";
import type { AudioEnergyLevels } from "../services/audioAnalyzer";
import type { CreateMusicJobRequest } from "../types/api";
import { WorkspaceSculpture3D, type MoodVisualIdentity } from "./WorkspaceSculpture3D";

interface CreationStudioProps {
  isSubmitting: boolean;
  isBusy: boolean;
  submitError: string | null;
  isAudioPlaying: boolean;
  audioEnergyRef: React.MutableRefObject<AudioEnergyLevels | null>;
  onGenerate: (request: CreateMusicJobRequest, meta: { moodLabel: string }) => Promise<void>;
}

const MAX_PROMPT_CHARS = 2000;

const MOOD_IDENTITIES: Record<
  string,
  MoodVisualIdentity & { borderTint: string; bgTint: string; subtitle: string }
> = {
  calm: {
    colorHex: "#D5C09C",
    secondaryHex: "#A89373",
    speedMultiplier: 0.72,
    ringSpread: 0.85,
    borderTint: "rgba(213, 192, 156, 0.7)",
    bgTint: "rgba(213, 192, 156, 0.12)",
    subtitle: "Warm Sand",
  },
  happy: {
    colorHex: "#E6A94E",
    secondaryHex: "#C87A42",
    speedMultiplier: 1.25,
    ringSpread: 1.05,
    borderTint: "rgba(230, 169, 78, 0.78)",
    bgTint: "rgba(230, 169, 78, 0.14)",
    subtitle: "Warm Amber",
  },
  cinematic: {
    colorHex: "#C87A42",
    secondaryHex: "#8A3F40",
    speedMultiplier: 0.96,
    ringSpread: 1.15,
    borderTint: "rgba(200, 122, 66, 0.78)",
    bgTint: "rgba(200, 122, 66, 0.14)",
    subtitle: "Burnished Copper",
  },
  romantic: {
    colorHex: "#8A3F40",
    secondaryHex: "#C87A42",
    speedMultiplier: 0.82,
    ringSpread: 0.95,
    borderTint: "rgba(138, 63, 64, 0.85)",
    bgTint: "rgba(138, 63, 64, 0.22)",
    subtitle: "Muted Burgundy",
  },
  energetic: {
    colorHex: "#D96B27",
    secondaryHex: "#A94E35",
    speedMultiplier: 1.55,
    ringSpread: 1.2,
    borderTint: "rgba(217, 107, 39, 0.82)",
    bgTint: "rgba(217, 107, 39, 0.16)",
    subtitle: "Burnt Orange",
  },
  melancholic: {
    colorHex: "#7A7065",
    secondaryHex: "#4F463D",
    speedMultiplier: 0.68,
    ringSpread: 0.82,
    borderTint: "rgba(122, 112, 101, 0.75)",
    bgTint: "rgba(122, 112, 101, 0.18)",
    subtitle: "Muted Charcoal",
  },
  focus: {
    colorHex: "#F1E5D0",
    secondaryHex: "#D5C09C",
    speedMultiplier: 0.88,
    ringSpread: 0.9,
    borderTint: "rgba(241, 229, 208, 0.72)",
    bgTint: "rgba(241, 229, 208, 0.11)",
    subtitle: "Warm Ivory",
  },
  epic: {
    colorHex: "#9E6B38",
    secondaryHex: "#69431F",
    speedMultiplier: 1.18,
    ringSpread: 1.24,
    borderTint: "rgba(158, 107, 56, 0.82)",
    bgTint: "rgba(158, 107, 56, 0.2)",
    subtitle: "Deep Bronze",
  },
};

const BassStringsGlyph: React.FC<{ className?: string }> = ({ className = "h-4 w-4" }) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className={className}>
    <path d="M5 17c2-5 5-8 10-10" strokeLinecap="round" />
    <path d="M4 7v10M8 5v14M12 6v12" strokeLinecap="round" opacity="0.6" />
    <circle cx="17" cy="14" r="3" />
  </svg>
);

function renderInstrumentIcon(inst: InstrumentOption): React.ReactNode {
  if (inst.stemRole === "bass") return <BassStringsGlyph className="h-4 w-4 shrink-0" />;
  if (inst.stemRole === "drums") return <Drum className="h-4 w-4 shrink-0" />;
  if (inst.id.includes("guitar")) return <Guitar className="h-4 w-4 shrink-0" />;
  if (inst.id.includes("piano") || inst.id.includes("rhodes")) {
    return <KeyboardMusic className="h-4 w-4 shrink-0" />;
  }
  if (inst.id.includes("synth")) return <Radio className="h-4 w-4 shrink-0" />;
  if (inst.id.includes("strings") || inst.id.includes("cello")) {
    return <AudioLines className="h-4 w-4 shrink-0" />;
  }
  return <Activity className="h-4 w-4 shrink-0" />;
}

export const CreationStudio: React.FC<CreationStudioProps> = ({
  isSubmitting,
  isBusy,
  submitError,
  isAudioPlaying,
  audioEnergyRef,
  onGenerate,
}) => {
  const [prompt, setPrompt] = useState("");
  const [selectedMood, setSelectedMood] = useState<string>("calm");
  const [selectedPreset, setSelectedPreset] = useState<string | null>(null);
  const [selectedPresetDuration, setSelectedPresetDuration] = useState<number | null>(30);
  const [customDurationInput, setCustomDurationInput] = useState<string>("");
  const [bpmInput, setBpmInput] = useState<string>("");
  const [selectedKey, setSelectedKey] = useState<string>("");
  const [selectedInstruments, setSelectedInstruments] = useState<string[]>([
    "piano",
    "upright bass",
  ]);
  const [inspectedInstrumentId, setInspectedInstrumentId] = useState<string | null>(null);
  const [instrumentalOnly, setInstrumentalOnly] = useState<boolean>(true);
  const [validationMessage, setValidationMessage] = useState<string | null>(null);

  const moodMeta = useMemo(
    () => MOOD_PRESETS.find((m) => m.id === selectedMood) ?? MOOD_PRESETS[0],
    [selectedMood]
  );

  const moodVisual = MOOD_IDENTITIES[selectedMood] || MOOD_IDENTITIES.calm;

  const selectedInstrumentDetails = useMemo(
    () => STUDIO_INSTRUMENTS.filter((inst) => selectedInstruments.includes(inst.id)),
    [selectedInstruments]
  );

  const inspectedInstrument = useMemo(() => {
    if (inspectedInstrumentId) {
      return STUDIO_INSTRUMENTS.find((i) => i.id === inspectedInstrumentId) || null;
    }
    return selectedInstrumentDetails[0] || STUDIO_INSTRUMENTS[0];
  }, [inspectedInstrumentId, selectedInstrumentDetails]);

  const effectiveDuration = useMemo(() => {
    if (selectedPresetDuration !== null) return selectedPresetDuration;
    const parsed = Number(customDurationInput.trim());
    return Number.isFinite(parsed) ? parsed : NaN;
  }, [customDurationInput, selectedPresetDuration]);

  const hasBass = selectedInstrumentDetails.some((i) => i.stemRole === "bass");
  const hasPercussion = selectedInstrumentDetails.some((i) => i.stemRole === "drums");
  const harmonyCount = selectedInstrumentDetails.filter((i) => i.stemRole === "harmony").length;

  const toggleInstrument = (id: string) => {
    setSelectedPreset(null);
    setInspectedInstrumentId(id);
    setSelectedInstruments((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  };

  const handleSelectPresetDuration = (sec: number) => {
    setSelectedPresetDuration(sec);
    setCustomDurationInput("");
    setValidationMessage(null);
  };

  const handleCustomDurationChange = (raw: string) => {
    setCustomDurationInput(raw);
    if (raw.trim() !== "") {
      setSelectedPresetDuration(null);
    } else if (selectedPresetDuration === null) {
      setSelectedPresetDuration(30);
    }
    setValidationMessage(null);
  };

  const handleApplyExample = (ex: (typeof EXAMPLE_PROMPTS)[number]) => {
    setSelectedPreset(ex.label);
    setPrompt(ex.prompt);
    setSelectedMood(ex.mood);
    if (DURATION_PRESETS.includes(ex.duration)) {
      setSelectedPresetDuration(ex.duration);
      setCustomDurationInput("");
    } else {
      setSelectedPresetDuration(null);
      setCustomDurationInput(String(ex.duration));
    }
    setSelectedInstruments(ex.instruments);
    setInspectedInstrumentId(ex.instruments[0] || null);
    setValidationMessage(null);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setValidationMessage(null);

    const trimmed = prompt.trim();
    if (trimmed.length < 2) {
      setValidationMessage("Describe the music you want to create (minimum 2 characters).");
      return;
    }
    if (trimmed.length > MAX_PROMPT_CHARS) {
      setValidationMessage(`Prompt exceeds ${MAX_PROMPT_CHARS} character limit.`);
      return;
    }
    if (!Number.isFinite(effectiveDuration) || effectiveDuration < 3 || effectiveDuration > 600) {
      setValidationMessage("Duration must be between 3 and 600 seconds.");
      return;
    }

    let parsedBpm: number | null = null;
    if (bpmInput.trim() !== "") {
      const candidate = Number(bpmInput.trim());
      if (!Number.isFinite(candidate) || candidate < 40 || candidate > 210) {
        setValidationMessage("Tempo BPM must be between 40 and 210 when provided.");
        return;
      }
      parsedBpm = candidate;
    }

    const low = trimmed.toLowerCase();
    const missingInsts = selectedInstruments.filter((inst) => !low.includes(inst.toLowerCase()));
    const qualifiers: string[] = [];
    if (!low.includes(moodMeta.label.toLowerCase()) && !low.includes(moodMeta.promptHint.toLowerCase())) {
      qualifiers.push(`${moodMeta.promptHint} mood`);
    }
    if (missingInsts.length > 0) {
      qualifiers.push(`featuring ${missingInsts.join(", ")}`);
    }
    const finalPrompt =
      qualifiers.length > 0
        ? `${trimmed.replace(/[.!?]+$/, "")}. ${qualifiers.join(", ")}.`
        : trimmed;

    await onGenerate(
      {
        prompt: finalPrompt.slice(0, MAX_PROMPT_CHARS),
        duration_seconds: effectiveDuration,
        instrumental: instrumentalOnly,
        requested_bpm: parsedBpm,
        requested_key: selectedKey.trim() ? selectedKey.trim() : null,
      },
      { moodLabel: moodMeta.label }
    );
  };

  return (
    <motion.section
      id="creation-studio"
      initial={{ opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.45 }}
      className="relative overflow-hidden rounded border border-[#362C22] bg-gradient-to-b from-[#191612] via-[#12100E] to-[#0C0B09] shadow-studio"
    >
      {/* Subtle Copper Specular Top Edge */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 top-0 h-[1px] bg-gradient-to-r from-transparent via-[#C87A42]/75 to-transparent"
      />

      {/* Section 1: Workstation Console Header + Interactive 3D Composition Monitor */}
      <div className="border-b border-[#362C22] bg-[#191612]/90 px-5 py-6 md:px-8">
        <div className="flex flex-col justify-between gap-6 lg:flex-row lg:items-center">
          <div className="min-w-0 flex-1 space-y-4">
            <div>
              <div className="flex flex-wrap items-center gap-2.5 font-mono text-[11px] uppercase tracking-[0.24em] text-[#E6A94E]">
                <Music4 className="h-3.5 w-3.5" />
                <span>Console Bay A · Composition Workstation</span>
              </div>
              <h2 className="mt-1.5 font-display text-3xl font-semibold tracking-tight text-[#F1E5D0] sm:text-4xl">
                Composition Workspace
              </h2>
              <p className="mt-1.5 max-w-xl text-xs leading-relaxed text-[#D5C09C]/75">
                Configure arrangement direction, mood atmosphere, harmonic ensemble, and mastering
                duration before committing to the engine.
              </p>
            </div>

            {/* Interactive Preset Bay */}
            <div className="space-y-1.5">
              <div className="font-mono text-[10px] uppercase tracking-[0.2em] text-[#D5C09C]/65">
                Session Templates
              </div>
              <div className="flex flex-wrap gap-2">
                {EXAMPLE_PROMPTS.map((ex) => {
                  const isChosen = selectedPreset === ex.label;
                  return (
                    <motion.button
                      key={ex.label}
                      type="button"
                      whileHover={{ y: -1 }}
                      whileTap={{ scale: 0.98 }}
                      onClick={() => handleApplyExample(ex)}
                      className={`rounded-sm border px-3 py-1.5 text-left transition-all ${
                        isChosen
                          ? "border-[#E6A94E] bg-[#292119] text-[#F1E5D0] shadow-amberGlow"
                          : "border-[#362C22] bg-[#12100E] text-[#D5C09C]/80 hover:border-[#C87A42]/65 hover:text-[#F1E5D0]"
                      }`}
                    >
                      <div className="text-xs font-medium">{ex.label}</div>
                      <div className="font-mono text-[9px] text-[#E6A94E]/80">{ex.tag}</div>
                    </motion.button>
                  );
                })}
              </div>
            </div>
          </div>

          {/* Embedded Interactive 3D Sound Sculpture responding to Mood, Instruments, Hover & Live Audio */}
          <div className="shrink-0">
            <WorkspaceSculpture3D
              moodIdentity={moodVisual}
              instrumentCount={selectedInstruments.length}
              hasBass={hasBass}
              hasPercussion={hasPercussion}
              isAudioPlaying={isAudioPlaying}
              audioEnergyRef={audioEnergyRef}
            />
          </div>
        </div>
      </div>

      <form onSubmit={(e) => void handleSubmit(e)} className="divide-y divide-[#362C22]/75">
        {/* Section 2: Prompt Console Surface */}
        <div className="bg-[#12100E] px-5 py-6 md:px-8">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label
              htmlFor="prompt-textarea"
              className="font-mono text-[11px] uppercase tracking-[0.2em] text-[#D5C09C]"
            >
              01 · Arrangement & Instrumentation Prompt
            </label>
            <div className="flex items-center gap-3 font-mono text-[11px]">
              <AnimatePresence mode="wait">
                {selectedPreset && (
                  <motion.span
                    key={selectedPreset}
                    initial={{ opacity: 0, x: 4 }}
                    animate={{ opacity: 1, x: 0 }}
                    exit={{ opacity: 0 }}
                    className="text-[#E6A94E]"
                  >
                    Loaded: {selectedPreset}
                  </motion.span>
                )}
              </AnimatePresence>
              <span
                className={
                  prompt.length > MAX_PROMPT_CHARS ? "text-[#8A3F40]" : "text-[#D5C09C]/70"
                }
              >
                {prompt.length} / {MAX_PROMPT_CHARS}
              </span>
            </div>
          </div>

          <div className="mt-2.5 rounded-sm border border-[#362C22] bg-[#0C0B09] p-1 transition-colors focus-within:border-[#C87A42]">
            <textarea
              id="prompt-textarea"
              rows={3}
              value={prompt}
              onChange={(e) => {
                setSelectedPreset(null);
                setPrompt(e.target.value);
              }}
              placeholder="Describe the music you imagine — instruments, bass motion, groove texture, dynamic arc..."
              className="w-full resize-y bg-transparent px-3.5 py-2.5 text-sm leading-relaxed text-[#F1E5D0] placeholder-[#D5C09C]/35 focus:outline-none"
            />
          </div>
        </div>

        {/* Section 3: Mood Tone Matrix + Precision Timebase Controls */}
        <div className="grid gap-6 bg-[#191612]/45 px-5 py-6 md:px-8 lg:grid-cols-12">
          {/* Mood Selection with Individual Tonal Identities */}
          <div className="min-w-0 lg:col-span-6">
            <div className="flex items-center justify-between">
              <span className="font-mono text-[11px] uppercase tracking-[0.2em] text-[#D5C09C]">
                02 · Mood Atmosphere
              </span>
              <span
                style={{ color: moodVisual.colorHex }}
                className="font-mono text-[11px] transition-colors duration-300"
              >
                {moodMeta.label} · {moodVisual.subtitle}
              </span>
            </div>

            <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
              {MOOD_PRESETS.map((mood) => {
                const active = selectedMood === mood.id;
                const identity = MOOD_IDENTITIES[mood.id] || MOOD_IDENTITIES.calm;
                return (
                  <motion.button
                    key={mood.id}
                    type="button"
                    whileHover={{ y: -1 }}
                    whileTap={{ scale: 0.98 }}
                    onClick={() => setSelectedMood(mood.id)}
                    style={{
                      borderColor: active ? identity.borderTint : "#362C22",
                      backgroundColor: active ? identity.bgTint : "#12100E",
                    }}
                    className="group relative flex items-center justify-between rounded-sm border px-3 py-2 text-left transition-all"
                  >
                    <div className="min-w-0">
                      <div
                        className={`truncate text-xs font-medium ${
                          active ? "text-[#F1E5D0]" : "text-[#D5C09C]/75 group-hover:text-[#F1E5D0]"
                        }`}
                      >
                        {mood.label}
                      </div>
                      <div className="font-mono text-[9px] text-[#D5C09C]/55">
                        {mood.suggestedBpm} BPM
                      </div>
                    </div>
                    <span
                      style={{
                        backgroundColor: identity.colorHex,
                        opacity: active ? 1 : 0.45,
                        boxShadow: active ? `0 0 10px ${identity.colorHex}` : "none",
                      }}
                      className="h-2.5 w-2.5 shrink-0 rounded-full transition-all"
                    />
                  </motion.button>
                );
              })}
            </div>
          </div>

          {/* Unambiguous Duration + Tempo + Key + Instrumental Rack */}
          <div className="min-w-0 space-y-5 lg:col-span-6">
            <div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-mono text-[11px] uppercase tracking-[0.2em] text-[#D5C09C]">
                  03 · Track Duration
                </span>
                <span className="font-mono text-[11px] text-[#E6A94E]">
                  {Number.isFinite(effectiveDuration)
                    ? selectedPresetDuration !== null
                      ? `Preset: ${selectedPresetDuration}s`
                      : `Custom: ${effectiveDuration}s`
                    : "Enter 3–600s"}
                </span>
              </div>

              <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                {DURATION_PRESETS.map((sec) => {
                  const active = selectedPresetDuration === sec;
                  return (
                    <motion.button
                      key={sec}
                      type="button"
                      whileTap={{ scale: 0.96 }}
                      onClick={() => handleSelectPresetDuration(sec)}
                      className={`rounded-sm border px-2.5 py-1.5 font-mono text-xs transition-colors ${
                        active
                          ? "border-[#E6A94E] bg-[#292119] text-[#E6A94E] shadow-amberGlow"
                          : "border-[#362C22] bg-[#12100E] text-[#D5C09C]/75 hover:border-[#C87A42]/50 hover:text-[#F1E5D0]"
                      }`}
                    >
                      {sec}s
                    </motion.button>
                  );
                })}

                <div
                  className={`flex items-center rounded-sm border px-2.5 py-1 transition-colors ${
                    selectedPresetDuration === null
                      ? "border-[#E6A94E] bg-[#0C0B09]"
                      : "border-[#362C22] bg-[#12100E]/60 opacity-75 focus-within:border-[#C87A42] focus-within:opacity-100"
                  }`}
                >
                  <label htmlFor="duration-custom" className="mr-2 font-mono text-[10px] uppercase text-[#D5C09C]/65">
                    Custom
                  </label>
                  <input
                    id="duration-custom"
                    type="number"
                    min={3}
                    max={600}
                    value={customDurationInput}
                    onChange={(e) => handleCustomDurationChange(e.target.value)}
                    placeholder="3–600s"
                    aria-label="Custom duration in seconds (3 to 600)"
                    className="w-16 bg-transparent font-mono text-xs text-[#F1E5D0] placeholder-[#D5C09C]/40 focus:outline-none"
                  />
                </div>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <label
                  htmlFor="tempo-bpm"
                  className="font-mono text-[10px] uppercase tracking-[0.18em] text-[#D5C09C]/75"
                >
                  Tempo BPM
                </label>
                <input
                  id="tempo-bpm"
                  type="number"
                  min={40}
                  max={210}
                  step={1}
                  value={bpmInput}
                  onChange={(e) => setBpmInput(e.target.value)}
                  placeholder={`Auto (${moodMeta.suggestedBpm})`}
                  className="mt-1.5 w-full rounded-sm border border-[#362C22] bg-[#0C0B09] px-3 py-2 font-mono text-xs text-[#F1E5D0] placeholder-[#D5C09C]/40 focus:border-[#E6A94E] focus:outline-none"
                />
              </div>

              <div>
                <label
                  htmlFor="musical-key"
                  className="font-mono text-[10px] uppercase tracking-[0.18em] text-[#D5C09C]/75"
                >
                  Key Signature
                </label>
                <select
                  id="musical-key"
                  value={selectedKey}
                  onChange={(e) => setSelectedKey(e.target.value)}
                  className="mt-1.5 w-full rounded-sm border border-[#362C22] bg-[#0C0B09] px-2.5 py-2 font-mono text-xs text-[#F1E5D0] focus:border-[#E6A94E] focus:outline-none"
                >
                  {MUSICAL_KEYS.map((k) => (
                    <option key={k || "auto"} value={k}>
                      {k ? k : `Auto (${moodMeta.suggestedKey})`}
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex flex-col justify-end">
                <button
                  type="button"
                  role="switch"
                  aria-checked={instrumentalOnly}
                  onClick={() => setInstrumentalOnly((v) => !v)}
                  className="flex items-center justify-between rounded-sm border border-[#362C22] bg-[#0C0B09] px-3 py-2 text-left transition-colors hover:border-[#C87A42]/60"
                >
                  <div className="min-w-0 pr-2">
                    <div className="flex items-center gap-1.5 text-[11px] font-medium text-[#F1E5D0]">
                      <MicOff className="h-3 w-3 text-[#E6A94E]" />
                      <span>Instrumental</span>
                    </div>
                  </div>
                  <span
                    className={`relative inline-flex h-4 w-8 shrink-0 items-center rounded-full transition-colors ${
                      instrumentalOnly ? "bg-[#E6A94E]" : "bg-[#292119]"
                    }`}
                  >
                    <span
                      className={`inline-block h-3 w-3 transform rounded-full bg-[#0C0B09] transition-transform ${
                        instrumentalOnly ? "translate-x-4" : "translate-x-0.5"
                      }`}
                    />
                  </span>
                </button>
                {!instrumentalOnly && (
                  <p className="mt-1 font-mono text-[9px] leading-tight text-[#C87A42]">
                    Engine enforces instrumental composition (no vocals synthesized).
                  </p>
                )}
              </div>
            </div>
          </div>
        </div>

        {/* Section 4: Hardware Instrument Pad Rack & Stem Mapping Inspector */}
        <div className="space-y-4 bg-[#12100E] px-5 py-6 md:px-8">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-mono text-[11px] uppercase tracking-[0.2em] text-[#D5C09C]">
              04 · Instrumentation Rack ({selectedInstruments.length} Active)
            </span>
            <span className="inline-flex items-center gap-1.5 font-mono text-[10px] text-[#D5C09C]/75">
              <Layers className="h-3.5 w-3.5 text-[#C87A42]" />
              <span>
                Bass &amp; Drums map to dedicated stems · Pitched instruments group into Spleeter{" "}
                <strong className="text-[#F1E5D0]">harmony</strong>
              </span>
            </span>
          </div>

          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
            {STUDIO_INSTRUMENTS.map((inst) => {
              const active = selectedInstruments.includes(inst.id);
              return (
                <motion.button
                  key={inst.id}
                  type="button"
                  whileHover={{ y: -1 }}
                  whileTap={{ scale: 0.98 }}
                  onClick={() => toggleInstrument(inst.id)}
                  onMouseEnter={() => setInspectedInstrumentId(inst.id)}
                  onFocus={() => setInspectedInstrumentId(inst.id)}
                  className={`flex items-center justify-between gap-2 rounded-sm border px-3 py-2.5 text-left transition-all ${
                    active
                      ? "border-[#E6A94E] bg-[#211C17] text-[#F1E5D0] shadow-[inset_0_1px_0_rgba(230,169,78,0.2)]"
                      : "border-[#362C22] bg-[#0C0B09] text-[#D5C09C]/70 hover:border-[#C87A42]/60 hover:text-[#F1E5D0]"
                  }`}
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <span className={active ? "text-[#E6A94E]" : "text-[#C87A42]/75"}>
                      {renderInstrumentIcon(inst)}
                    </span>
                    <div className="min-w-0">
                      <div className="truncate text-xs font-medium">{inst.label}</div>
                      <div className="font-mono text-[9px] uppercase text-[#D5C09C]/55">
                        {inst.separableMode === "dedicated" ? "Dedicated" : "Shared Harmony"}
                      </div>
                    </div>
                  </div>
                  <span
                    className={`shrink-0 rounded-sm border px-1.5 py-0.5 font-mono text-[9px] uppercase ${
                      active
                        ? "border-[#E6A94E]/50 bg-[#E6A94E]/15 text-[#E6A94E]"
                        : "border-[#362C22] bg-[#12100E] text-[#D5C09C]/55"
                    }`}
                  >
                    {inst.stemRole}
                  </span>
                </motion.button>
              );
            })}
          </div>

          {/* Live Inspected Instrument & Selection Summary Bar */}
          <div className="grid gap-3 rounded-sm border border-[#362C22] bg-[#0C0B09] px-4 py-3 text-xs md:grid-cols-12">
            <div className="md:col-span-7">
              {inspectedInstrument && (
                <div>
                  <span className="font-mono text-[10px] uppercase tracking-wider text-[#E6A94E]">
                    {inspectedInstrument.label} ({inspectedInstrument.stemRole} stem):
                  </span>{" "}
                  <span className="text-[#D5C09C]/85">{inspectedInstrument.description}</span>
                </div>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-[10px] text-[#D5C09C]/75 md:col-span-5 md:justify-end">
              <span>
                Requested:{" "}
                <strong className="text-[#F1E5D0]">
                  {selectedInstrumentDetails.length > 0
                    ? selectedInstrumentDetails.map((d) => d.id).join(", ")
                    : "Planner defaults"}
                </strong>
              </span>
              {harmonyCount > 1 && (
                <span className="text-[#C87A42]">
                  {harmonyCount} harmonic instruments grouped in harmony.wav
                </span>
              )}
            </div>
          </div>
        </div>

        {/* Section 5: Validation Alert + Master Commit Footer */}
        <div className="bg-[#191612] px-5 py-5 md:px-8">
          {(validationMessage || submitError) && (
            <div
              role="alert"
              className="mb-4 rounded-sm border border-[#8A3F40] bg-[#8A3F40]/20 px-4 py-3 text-xs text-[#F1E5D0]"
            >
              {validationMessage || submitError}
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-center gap-2.5 text-xs text-[#D5C09C]/75">
              <Disc className="h-4 w-4 text-[#C87A42]" />
              <span>
                Outputs 48 kHz mastered WAV/MP3 · Actual separated stems · Full QC manifest
              </span>
            </div>

            <motion.button
              type="submit"
              disabled={isSubmitting || isBusy}
              whileHover={{ scale: isSubmitting || isBusy ? 1 : 1.02 }}
              whileTap={{ scale: isSubmitting || isBusy ? 1 : 0.98 }}
              className="inline-flex items-center gap-2.5 rounded-sm bg-[#E6A94E] px-6 py-3 text-sm font-semibold text-[#0C0B09] shadow-amberGlow transition-colors hover:bg-[#F1E5D0] disabled:cursor-not-allowed disabled:opacity-55"
            >
              {isSubmitting || isBusy ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  <span>{isSubmitting ? "Submitting Session…" : "Generating Session…"}</span>
                </>
              ) : (
                <>
                  <Wand2 className="h-4 w-4" />
                  <span>Generate Music</span>
                  <Sparkles className="h-3.5 w-3.5 opacity-80" />
                </>
              )}
            </motion.button>
          </div>
        </div>
      </form>
    </motion.section>
  );
};
