import React, { useRef, useState } from "react";
import { motion } from "framer-motion";
import { ArrowDownRight, Radio } from "lucide-react";
import { AudioVisualizer } from "./AudioVisualizer";
import { StudioSculptureCanvas } from "./StudioSculptureCanvas";
import type { AudioEnergyLevels, StudioAudioAnalyzer } from "../services/audioAnalyzer";

interface HeroStageProps {
  onJumpToStudio: () => void;
  isGenerating: boolean;
  isAudioPlaying: boolean;
  analyzer: StudioAudioAnalyzer;
  audioEnergyRef: React.MutableRefObject<AudioEnergyLevels | null>;
}

export const HeroStage: React.FC<HeroStageProps> = ({
  onJumpToStudio,
  isGenerating,
  isAudioPlaying,
  analyzer,
  audioEnergyRef,
}) => {
  const ctaRef = useRef<HTMLButtonElement | null>(null);
  const [ctaOffset, setCtaOffset] = useState({ x: 0, y: 0 });

  const handleMagneticMove = (e: React.MouseEvent<HTMLButtonElement>) => {
    const el = ctaRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const dx = ((e.clientX - rect.left) / rect.width - 0.5) * 8;
    const dy = ((e.clientY - rect.top) / rect.height - 0.5) * 6;
    setCtaOffset({ x: dx, y: dy });
  };

  return (
    <section className="relative overflow-hidden border-b border-[#362C22] bg-[#0C0B09]">
      {/* Warm Atmospheric Spotlight Layers (Amber / Copper / Burgundy only) */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -right-20 -top-24 h-[520px] w-[520px] rounded-full bg-[radial-gradient(circle,rgba(230,169,78,0.16)_0%,rgba(200,122,66,0.06)_45%,transparent_72%)]"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -bottom-24 left-10 h-80 w-80 rounded-full bg-[radial-gradient(circle,rgba(138,63,64,0.14)_0%,transparent_70%)]"
      />
      <div aria-hidden="true" className="console-grid pointer-events-none absolute inset-0 opacity-60" />

      <div className="relative mx-auto grid max-w-6xl items-center gap-6 px-6 py-10 md:px-10 md:py-14 lg:grid-cols-12">
        {/* Editorial Left Stage */}
        <motion.div
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.6, ease: "easeOut" }}
          className="relative z-10 lg:col-span-6"
        >
          <div className="inline-flex items-center gap-2.5 rounded-full border border-[#362C22] bg-[#191612]/90 px-4 py-1.5 backdrop-blur-sm">
            <Radio className="h-3.5 w-3.5 text-[#E6A94E]" />
            <span className="font-mono text-[11px] uppercase tracking-[0.22em] text-[#D5C09C]">
              48 kHz · -16 LUFS · Analog Mastering Environment
            </span>
          </div>

          <h1 className="mt-6 font-display text-5xl font-semibold leading-[1.02] tracking-tight text-[#F1E5D0] sm:text-6xl">
            Create music that{" "}
            <span className="italic text-[#E6A94E]">feels like you.</span>
          </h1>

          <p className="mt-5 max-w-xl text-base leading-relaxed text-[#D5C09C]/85 sm:text-lg">
            Turn your imagination into original music. Shape the mood, choose your sound, and
            sculpt every layer inside an interactive 3D recording studio.
          </p>

          <div className="mt-8 flex flex-wrap items-center gap-5">
            <motion.button
              ref={ctaRef}
              type="button"
              onMouseMove={handleMagneticMove}
              onMouseLeave={() => setCtaOffset({ x: 0, y: 0 })}
              animate={{ x: ctaOffset.x, y: ctaOffset.y }}
              transition={{ type: "spring", stiffness: 260, damping: 18 }}
              whileTap={{ scale: 0.98 }}
              onClick={onJumpToStudio}
              className="inline-flex items-center gap-2.5 rounded-md bg-[#E6A94E] px-7 py-3.5 text-sm font-semibold text-[#0C0B09] shadow-amberGlow transition-colors hover:bg-[#F1E5D0]"
            >
              <span>Generate Music</span>
              <ArrowDownRight className="h-4 w-4" />
            </motion.button>

            <div className="font-mono text-[11px] leading-relaxed text-[#D5C09C]/70">
              <div>Instrumental Studio Pipeline</div>
              <div className="text-[#E6A94E]/90">
                {isAudioPlaying
                  ? "● Audio-Reactive 3D Sculpture Active"
                  : isGenerating
                    ? "● Live Session Synthesizing"
                    : "○ Ready For Composition"}
              </div>
            </div>
          </div>

          {/* Live Spectrum Ribbon anchored cleanly inside Hero */}
          <div className="mt-8 rounded-md border border-[#362C22]/80 bg-[#12100E]/85 px-4 py-2.5">
            <div className="mb-1 flex items-center justify-between font-mono text-[10px] uppercase tracking-[0.18em] text-[#D5C09C]/70">
              <span>Acoustic Frequency Field</span>
              <span>{isAudioPlaying ? "Web Audio FFT Live" : "Standby Horizon"}</span>
            </div>
            <AudioVisualizer
              analyzer={analyzer}
              isPlaying={isAudioPlaying}
              heightPx={40}
              barCount={44}
            />
          </div>
        </motion.div>

        {/* Substantial 3D Sound Sculpture Environment */}
        <motion.div
          initial={{ opacity: 0, scale: 0.95 }}
          animate={{ opacity: 1, scale: 1 }}
          transition={{ duration: 0.75, delay: 0.08 }}
          className="relative h-[320px] w-full sm:h-[380px] lg:col-span-6 lg:h-[460px]"
        >
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-6 rounded-full border border-[#E6A94E]/10"
          />
          <StudioSculptureCanvas
            active={isAudioPlaying}
            intense={isGenerating}
            audioEnergyRef={audioEnergyRef}
          />
        </motion.div>
      </div>
    </section>
  );
};
