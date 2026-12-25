import React from "react";
import { motion } from "framer-motion";
import { Cpu, Disc3, ShieldCheck, Waves } from "lucide-react";

export const AboutView: React.FC = () => {
  return (
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35 }}
      className="mx-auto max-w-5xl space-y-8 p-6 md:p-10"
    >
      <div className="border-b border-[#362C22] pb-6">
        <div className="flex items-center gap-2 font-mono text-[11px] uppercase tracking-[0.22em] text-[#E6A94E]">
          <Disc3 className="h-3.5 w-3.5" />
          <span>Studio Signal Chain</span>
        </div>
        <h2 className="mt-2 font-display text-4xl font-semibold text-[#F1E5D0]">
          About MoodSync AI
        </h2>
        <p className="mt-2 max-w-2xl text-sm leading-relaxed text-[#D5C09C]/80">
          Standalone AI background music composition, neural stem separation, and broadcast loudness
          mastering powered by FastAPI, SQLite, ElevenLabs Music API, and Deezer Spleeter.
        </p>
      </div>

      <div className="grid gap-5 md:grid-cols-3">
        <div className="rounded-md border border-[#362C22] bg-[#191612] p-5 shadow-console">
          <Cpu className="h-5 w-5 text-[#E6A94E]" />
          <h3 className="mt-3 font-display text-2xl font-semibold text-[#F1E5D0]">
            Intelligent Planning
          </h3>
          <p className="mt-2 text-xs leading-relaxed text-[#D5C09C]/80">
            Converts multilingual prompts into beat-aligned sections, instrument-role instructions,
            tempo/key selection, and safety-filtered instrumental plans.
          </p>
        </div>

        <div className="rounded-md border border-[#362C22] bg-[#191612] p-5 shadow-console">
          <Waves className="h-5 w-5 text-[#C87A42]" />
          <h3 className="mt-3 font-display text-2xl font-semibold text-[#F1E5D0]">
            Separation & Mastering
          </h3>
          <p className="mt-2 text-xs leading-relaxed text-[#D5C09C]/80">
            Separates generated tracks into synchronized WAV stems, applies clean bar-aligned fades,
            and normalizes mixes to -16 LUFS and &le; -1 dBTP at 48 kHz.
          </p>
        </div>

        <div className="rounded-md border border-[#362C22] bg-[#191612] p-5 shadow-console">
          <ShieldCheck className="h-5 w-5 text-[#E6A94E]" />
          <h3 className="mt-3 font-display text-2xl font-semibold text-[#F1E5D0]">
            Honest Validation
          </h3>
          <p className="mt-2 text-xs leading-relaxed text-[#D5C09C]/80">
            Verifies true bass extraction ratios, correlation against the source mix, vocal mask
            residuals, and grouped vs. individual stem separation confidence.
          </p>
        </div>
      </div>
    </motion.div>
  );
};
