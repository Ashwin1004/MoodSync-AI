export interface MoodPreset {
  id: string;
  label: string;
  promptHint: string;
  suggestedBpm: number;
  suggestedKey: string;
}

export interface InstrumentOption {
  id: string;
  label: string;
  family: "bass" | "drums" | "harmony";
  stemRole: "bass" | "drums" | "harmony";
  separableMode: "dedicated" | "grouped_harmony";
  description: string;
}

export const MOOD_PRESETS: MoodPreset[] = [
  { id: "calm", label: "Calm", promptHint: "calm and serene", suggestedBpm: 72, suggestedKey: "C major" },
  { id: "happy", label: "Happy", promptHint: "happy and uplifting", suggestedBpm: 118, suggestedKey: "G major" },
  { id: "cinematic", label: "Cinematic", promptHint: "warm cinematic", suggestedBpm: 94, suggestedKey: "D minor" },
  { id: "romantic", label: "Romantic", promptHint: "romantic and tender", suggestedBpm: 80, suggestedKey: "F major" },
  { id: "energetic", label: "Energetic", promptHint: "energetic and driving", suggestedBpm: 126, suggestedKey: "A minor" },
  { id: "melancholic", label: "Melancholic", promptHint: "emotional and melancholic", suggestedBpm: 74, suggestedKey: "E minor" },
  { id: "focus", label: "Focus", promptHint: "deep focus minimal", suggestedBpm: 88, suggestedKey: "D minor" },
  { id: "epic", label: "Epic", promptHint: "epic orchestral triumph", suggestedBpm: 110, suggestedKey: "C minor" },
];

export const DURATION_PRESETS: number[] = [15, 30, 45, 60, 90, 120];

export const MUSICAL_KEYS: string[] = [
  "",
  "C major",
  "G major",
  "D major",
  "A major",
  "F major",
  "Bb major",
  "A minor",
  "D minor",
  "E minor",
  "F# minor",
  "C minor",
  "G minor",
];

export const STUDIO_INSTRUMENTS: InstrumentOption[] = [
  {
    id: "upright bass",
    label: "Upright Bass",
    family: "bass",
    stemRole: "bass",
    separableMode: "dedicated",
    description:
      "Warm woody acoustic low-end (40–120 Hz) routed to the dedicated bass stem when isolated by the separator.",
  },
  {
    id: "electric bass",
    label: "Electric Bass",
    family: "bass",
    stemRole: "bass",
    separableMode: "dedicated",
    description:
      "Clean punchy fingerstyle bass anchoring the low register into the dedicated bass channel.",
  },
  {
    id: "drums",
    label: "Drums",
    family: "drums",
    stemRole: "drums",
    separableMode: "dedicated",
    description:
      "Organic drum kit and kit transients isolated cleanly into the dedicated drums channel.",
  },
  {
    id: "percussion",
    label: "Soft Percussion",
    family: "drums",
    stemRole: "drums",
    separableMode: "dedicated",
    description: "Brushes, shakers, cajon, and tactile rhythmic accents routed to drums.",
  },
  {
    id: "piano",
    label: "Piano",
    family: "harmony",
    stemRole: "harmony",
    separableMode: "grouped_harmony",
    description:
      "Concert grand & felt piano. Grouped into shared `harmony` under 4-stem Spleeter; isolated only on 6-stem separation.",
  },
  {
    id: "acoustic guitar",
    label: "Acoustic Guitar",
    family: "harmony",
    stemRole: "harmony",
    separableMode: "grouped_harmony",
    description:
      "Warm fingerpicked and strummed acoustic strings. Shares the `harmony` stem under 4-stem Spleeter; isolated only on 6-stem.",
  },
  {
    id: "strings",
    label: "Strings",
    family: "harmony",
    stemRole: "harmony",
    separableMode: "grouped_harmony",
    description:
      "Lush chamber violins and violas blended inside the shared harmonic ensemble stem.",
  },
  {
    id: "synth",
    label: "Analog Synth",
    family: "harmony",
    stemRole: "harmony",
    separableMode: "grouped_harmony",
    description:
      "Warm analog pads, arpeggiators, and vintage polyphonic textures grouped in `harmony`.",
  },
  {
    id: "rhodes",
    label: "Rhodes Electric Piano",
    family: "harmony",
    stemRole: "harmony",
    separableMode: "grouped_harmony",
    description: "Velvet tine electric piano chords sharing the pitched harmonic stem.",
  },
  {
    id: "cello",
    label: "Cello",
    family: "harmony",
    stemRole: "harmony",
    separableMode: "grouped_harmony",
    description: "Deep bowed cello bridging low-mid warmth inside the shared harmony bed.",
  },
  {
    id: "saxophone",
    label: "Saxophone",
    family: "harmony",
    stemRole: "harmony",
    separableMode: "grouped_harmony",
    description: "Expressive woodwind/brass melodic lines inside the harmonic mix.",
  },
  {
    id: "marimba",
    label: "Marimba",
    family: "harmony",
    stemRole: "harmony",
    separableMode: "grouped_harmony",
    description: "Woody mallet ostinatos sharing the melodic harmony stem.",
  },
];

export const EXAMPLE_PROMPTS: Array<{
  label: string;
  tag: string;
  prompt: string;
  mood: string;
  duration: number;
  instruments: string[];
}> = [
  {
    label: "Late-Night Jazz Trio",
    tag: "Acoustic · 30s",
    prompt:
      "Warm late-night recording studio jazz trio with brushed drums, felt piano chords, and a deep rhythmic upright bassline.",
    mood: "calm",
    duration: 30,
    instruments: ["piano", "upright bass", "drums"],
  },
  {
    label: "Cinematic Studio Score",
    tag: "Orchestral · 30s",
    prompt:
      "Warm cinematic orchestral composition building gracefully with concert piano, lush strings, and subtle timpani.",
    mood: "cinematic",
    duration: 30,
    instruments: ["piano", "strings"],
  },
  {
    label: "Sunlit Acoustic Lounge",
    tag: "Groove · 30s",
    prompt:
      "Cheerful original acoustic instrumental featuring warm acoustic guitar, expressive piano, prominent upright bassline, and soft percussion.",
    mood: "happy",
    duration: 30,
    instruments: ["acoustic guitar", "piano", "upright bass", "percussion"],
  },
  {
    label: "Analog Midnight Lo-Fi",
    tag: "Warm · 30s",
    prompt:
      "Dusty late-night lo-fi instrumental with soft boom-bap drums, Rhodes electric piano, and warm electric bass.",
    mood: "focus",
    duration: 30,
    instruments: ["rhodes", "electric bass", "drums"],
  },
];

export const STEM_METADATA: Record<
  string,
  { label: string; subtitle: string; color: string; channelTag: string }
> = {
  bass: {
    label: "Bass",
    subtitle: "Dedicated Low-End Stem (20–120 Hz)",
    color: "#E6A94E",
    channelTag: "CH 01",
  },
  drums: {
    label: "Drums",
    subtitle: "Dedicated Percussion & Transients",
    color: "#C87A42",
    channelTag: "CH 02",
  },
  harmony: {
    label: "Harmony",
    subtitle: "Grouped Pitched Ensemble Bed",
    color: "#F1E5D0",
    channelTag: "CH 03",
  },
  guitar: {
    label: "Guitar",
    subtitle: "Dedicated Guitar Stem (6-Stem)",
    color: "#D5C09C",
    channelTag: "CH 04",
  },
  piano: {
    label: "Piano",
    subtitle: "Dedicated Piano Stem (6-Stem)",
    color: "#A94E35",
    channelTag: "CH 05",
  },
  vocals_residual: {
    label: "Vocals Mask",
    subtitle: "Separation Residual Mask",
    color: "#8A3F40",
    channelTag: "CH 06",
  },
};
