import React, { useState } from "react";
import { motion } from "framer-motion";
import { Layers, Music2, ShieldCheck } from "lucide-react";
import { STUDIO_INSTRUMENTS, type InstrumentOption } from "../data/studioPresets";

const InstrumentEmblem: React.FC<{ family: InstrumentOption["family"] }> = ({ family }) => {
  if (family === "bass") {
    return (
      <svg viewBox="0 0 64 36" className="h-9 w-16">
        <path
          d="M4 18 C 12 6, 20 30, 28 18 C 36 6, 44 30, 52 18 L 60 18"
          fill="none"
          stroke="#E6A94E"
          strokeWidth="2"
          strokeLinecap="round"
        />
        <line x1="4" y1="26" x2="60" y2="26" stroke="#362C22" strokeWidth="1" />
      </svg>
    );
  }
  if (family === "drums") {
    return (
      <svg viewBox="0 0 64 36" className="h-9 w-16">
        {[10, 18, 26, 34, 42, 50].map((x, idx) => {
          const h = idx % 2 === 0 ? 22 : 11;
          return (
            <rect
              key={x}
              x={x}
              y={(36 - h) / 2}
              width="4"
              height={h}
              rx="1.5"
              fill={idx % 2 === 0 ? "#C87A42" : "#A94E35"}
            />
          );
        })}
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 64 36" className="h-9 w-16">
      <ellipse cx="32" cy="18" rx="22" ry="11" fill="none" stroke="#D5C09C" strokeWidth="1.2" opacity="0.5" />
      <ellipse cx="32" cy="18" rx="14" ry="7" fill="none" stroke="#E6A94E" strokeWidth="1.4" />
      <circle cx="32" cy="18" r="2.5" fill="#F1E5D0" />
    </svg>
  );
};

export const InstrumentLibraryView: React.FC = () => {
  const [filterRole, setFilterRole] = useState<"all" | "bass" | "drums" | "harmony">("all");

  const categories: Array<"bass" | "drums" | "harmony"> =
    filterRole === "all" ? ["bass", "drums", "harmony"] : [filterRole];

  const categoryTitles: Record<"bass" | "drums" | "harmony", { title: string; summary: string }> = {
    bass: {
      title: "Bass Stem Family",
      summary:
        "Dedicated low-frequency stem (20–120 Hz). Independently verified in `stems/bass.wav` against source mix energy & correlation.",
    },
    drums: {
      title: "Drums & Percussion Family",
      summary:
        "Dedicated percussive & transient stem isolated cleanly into `stems/drums.wav`.",
    },
    harmony: {
      title: "Harmony Ensemble Family",
      summary:
        "Under Spleeter 4-stem separation, pitched instruments below share the unified `stems/harmony.wav` stem rather than individual isolated files.",
    },
  };

  return (
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35 }}
      className="mx-auto max-w-5xl space-y-7 p-6 md:p-10"
    >
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[#362C22] pb-6">
        <div>
          <div className="flex items-center gap-2 font-mono text-[11px] uppercase tracking-[0.22em] text-[#E6A94E]">
            <Music2 className="h-3.5 w-3.5" />
            <span>Studio Sound Bank & Stem Topology</span>
          </div>
          <h2 className="mt-2 font-display text-4xl font-semibold text-[#F1E5D0]">
            Instrument Library
          </h2>
          <p className="mt-2 max-w-2xl text-sm text-[#D5C09C]/80">
            Supported planner instruments grouped by acoustic stem architecture, including honest
            disclosure of dedicated stems vs. shared Spleeter harmony grouping.
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          {(["all", "bass", "drums", "harmony"] as const).map((role) => (
            <button
              key={role}
              type="button"
              onClick={() => setFilterRole(role)}
              className={`rounded border px-3 py-1.5 font-mono text-xs capitalize transition-colors ${
                filterRole === role
                  ? "border-[#E6A94E] bg-[#E6A94E]/15 text-[#E6A94E]"
                  : "border-[#362C22] bg-[#191612] text-[#D5C09C]/80 hover:text-[#F1E5D0]"
              }`}
            >
              {role}
            </button>
          ))}
        </div>
      </div>

      {/* Clear 4-Stem Separation Notice */}
      <div className="flex items-start gap-3 rounded-md border border-[#362C22] bg-[#191612] p-4 text-xs text-[#D5C09C]/85">
        <Layers className="mt-0.5 h-4 w-4 shrink-0 text-[#C87A42]" />
        <p className="leading-relaxed">
          <strong className="text-[#F1E5D0]">Separation Transparency:</strong> With the default
          Deezer Spleeter 4-stem backend, Bass and Drums map to dedicated channels (`bass`, `drums`),
          while Piano, Acoustic Guitar, Strings, Synth, Rhodes, Cello, Saxophone, and Marimba share
          the unified <span className="font-mono text-[#E6A94E]">harmony</span> channel.
        </p>
      </div>

      <div className="space-y-8">
        {categories.map((cat) => {
          const items = STUDIO_INSTRUMENTS.filter((i) => i.stemRole === cat);
          const meta = categoryTitles[cat];
          return (
            <section key={cat} className="space-y-4">
              <div>
                <h3 className="font-display text-2xl font-semibold text-[#F1E5D0]">{meta.title}</h3>
                <p className="mt-1 text-xs text-[#D5C09C]/75">{meta.summary}</p>
              </div>

              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {items.map((inst) => (
                  <div
                    key={inst.id}
                    className="rounded-md border border-[#362C22] bg-[#191612] p-5 transition-colors hover:border-[#C87A42]"
                  >
                    <div className="flex items-center justify-between">
                      <InstrumentEmblem family={inst.family} />
                      <span
                        className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 font-mono text-[10px] ${
                          inst.separableMode === "dedicated"
                            ? "border-[#E6A94E]/45 bg-[#E6A94E]/10 text-[#E6A94E]"
                            : "border-[#362C22] bg-[#12100E] text-[#D5C09C]"
                        }`}
                      >
                        <ShieldCheck className="h-3 w-3" />
                        <span>
                          {inst.separableMode === "dedicated" ? "Dedicated Stem" : "Shared Harmony"}
                        </span>
                      </span>
                    </div>

                    <h4 className="mt-3 font-display text-xl font-semibold text-[#F1E5D0]">
                      {inst.label}
                    </h4>
                    <p className="mt-1.5 text-xs leading-relaxed text-[#D5C09C]/80">
                      {inst.description}
                    </p>
                    <div className="mt-3 border-t border-[#362C22]/70 pt-2 font-mono text-[10px] text-[#E6A94E]/85">
                      Stem Target: stems/{inst.stemRole}.wav
                    </div>
                  </div>
                ))}
              </div>
            </section>
          );
        })}
      </div>
    </motion.div>
  );
};
