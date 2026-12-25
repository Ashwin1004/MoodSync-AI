export interface StemChannelMeter {
  rms: number;
  peak: number;
}

export interface StemChannelMixInput {
  volume: number;
  muted: boolean;
  solo: boolean;
}

/**
 * Pure Web Audio routing calculation for Solo, Mute, and Channel Volume.
 * - If one or more stems are Soloed, non-soloed stems are muted (`gain = 0`).
 * - Mute always attenuates only the muted channel without stopping others.
 * - Volume adjusts only that stem's GainNode.
 */
export function computeStemEffectiveGains(
  channels: Record<string, StemChannelMixInput>,
  masterMuted = false
): Record<string, number> {
  const keys = Object.keys(channels);
  const anySolo = keys.some((k) => channels[k].solo);
  const result: Record<string, number> = {};

  for (const key of keys) {
    const ch = channels[key];
    const audible = !masterMuted && !ch.muted && (!anySolo || ch.solo);
    result[key] = audible ? Math.max(0, Math.min(1, ch.volume)) : 0;
  }
  return result;
}

interface InternalStemNode {
  audio: HTMLAudioElement;
  source: MediaElementAudioSourceNode | null;
  gainNode: GainNode | null;
  analyser: AnalyserNode | null;
  bins: Uint8Array<ArrayBuffer> | null;
  volume: number;
  muted: boolean;
  solo: boolean;
}

export class StemMixerEngine {
  private ctx: AudioContext | null = null;
  private masterGain: GainNode | null = null;
  private masterAnalyser: AnalyserNode | null = null;
  private masterBins: Uint8Array<ArrayBuffer> | null = null;
  private channels = new Map<string, InternalStemNode>();
  private connectedElements = new WeakMap<
    HTMLAudioElement,
    { source: MediaElementAudioSourceNode; gainNode: GainNode; analyser: AnalyserNode; bins: Uint8Array<ArrayBuffer> }
  >();
  private masterVolume = 0.92;
  private masterMuted = false;

  private ensureContext(): AudioContext | null {
    if (typeof window === "undefined") return null;
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return null;

    if (!this.ctx) {
      this.ctx = new AudioCtx();
      this.masterGain = this.ctx.createGain();
      this.masterGain.gain.value = this.masterMuted ? 0 : this.masterVolume;
      this.masterAnalyser = this.ctx.createAnalyser();
      this.masterAnalyser.fftSize = 256;
      this.masterAnalyser.smoothingTimeConstant = 0.8;
      this.masterBins = new Uint8Array(new ArrayBuffer(this.masterAnalyser.frequencyBinCount));
      this.masterGain.connect(this.masterAnalyser);
      this.masterAnalyser.connect(this.ctx.destination);
    }
    return this.ctx;
  }

  private async resumeContext(): Promise<void> {
    const ctx = this.ensureContext();
    if (ctx && ctx.state === "suspended") {
      try {
        await ctx.resume();
      } catch {
        // Ignore autoplay resume errors; element.play() surfaces real failure
      }
    }
  }

  registerStem(key: string, audio: HTMLAudioElement): void {
    const existing = this.channels.get(key);
    if (existing && existing.audio === audio) return;

    const ctx = this.ensureContext();
    let source: MediaElementAudioSourceNode | null = null;
    let gainNode: GainNode | null = null;
    let analyser: AnalyserNode | null = null;
    let bins: Uint8Array<ArrayBuffer> | null = null;

    if (ctx && this.masterGain) {
      const cached = this.connectedElements.get(audio);
      if (cached) {
        source = cached.source;
        gainNode = cached.gainNode;
        analyser = cached.analyser;
        bins = cached.bins;
      } else {
        try {
          source = ctx.createMediaElementSource(audio);
          gainNode = ctx.createGain();
          analyser = ctx.createAnalyser();
          analyser.fftSize = 128;
          analyser.smoothingTimeConstant = 0.78;
          bins = new Uint8Array(new ArrayBuffer(analyser.frequencyBinCount));

          source.connect(gainNode);
          gainNode.connect(analyser);
          analyser.connect(this.masterGain);
          this.connectedElements.set(audio, { source, gainNode, analyser, bins });
        } catch {
          source = null;
          gainNode = null;
          analyser = null;
          bins = null;
        }
      }
    }

    this.channels.set(key, {
      audio,
      source,
      gainNode,
      analyser,
      bins,
      volume: existing?.volume ?? 0.9,
      muted: existing?.muted ?? false,
      solo: existing?.solo ?? false,
    });
    this.recomputeAllGains();
  }

  setStemMixState(key: string, state: StemChannelMixInput): void {
    const ch = this.channels.get(key);
    if (!ch) return;
    ch.volume = state.volume;
    ch.muted = state.muted;
    ch.solo = state.solo;
    this.recomputeAllGains();
  }

  setMasterMixState(volume: number, muted: boolean): void {
    this.masterVolume = volume;
    this.masterMuted = muted;
    if (this.masterGain && this.ctx) {
      const target = muted ? 0 : Math.max(0, Math.min(1, volume));
      this.masterGain.gain.setTargetAtTime(target, this.ctx.currentTime, 0.015);
    }
    this.recomputeAllGains();
  }

  private recomputeAllGains(): void {
    const mixInputs: Record<string, StemChannelMixInput> = {};
    this.channels.forEach((ch, key) => {
      mixInputs[key] = { volume: ch.volume, muted: ch.muted, solo: ch.solo };
    });
    const gains = computeStemEffectiveGains(mixInputs, false);

    this.channels.forEach((ch, key) => {
      const effectiveChannelGain = gains[key] ?? 0;

      if (ch.gainNode && this.ctx) {
        ch.gainNode.gain.setTargetAtTime(effectiveChannelGain, this.ctx.currentTime, 0.015);
        ch.audio.volume = 1;
        ch.audio.muted = false;
      } else {
        const masterScale = this.masterMuted ? 0 : this.masterVolume;
        const scalar = effectiveChannelGain * masterScale;
        ch.audio.volume = Math.max(0, Math.min(1, scalar));
        ch.audio.muted = scalar <= 0.0001;
      }
    });
  }

  getMasterAnalyser(): AnalyserNode | null {
    return this.masterAnalyser;
  }

  sampleStemMeter(key: string): StemChannelMeter {
    const ch = this.channels.get(key);
    if (!ch || !ch.analyser || !ch.bins || ch.audio.paused) {
      return { rms: 0, peak: 0 };
    }
    ch.analyser.getByteFrequencyData(ch.bins);
    let sum = 0;
    let peak = 0;
    for (let i = 0; i < ch.bins.length; i += 1) {
      const v = ch.bins[i] / 255;
      sum += v * v;
      if (v > peak) peak = v;
    }
    return {
      rms: Math.sqrt(sum / Math.max(1, ch.bins.length)),
      peak,
    };
  }

  sampleMasterMeter(): StemChannelMeter {
    if (!this.masterAnalyser || !this.masterBins) {
      return { rms: 0, peak: 0 };
    }
    let anyPlaying = false;
    this.channels.forEach((ch) => {
      if (!ch.audio.paused) anyPlaying = true;
    });
    if (!anyPlaying) return { rms: 0, peak: 0 };

    this.masterAnalyser.getByteFrequencyData(this.masterBins);
    let sum = 0;
    let peak = 0;
    for (let i = 0; i < this.masterBins.length; i += 1) {
      const v = this.masterBins[i] / 255;
      sum += v * v;
      if (v > peak) peak = v;
    }
    return {
      rms: Math.sqrt(sum / Math.max(1, this.masterBins.length)),
      peak,
    };
  }

  async playAllSynced(): Promise<Record<string, string | null>> {
    await this.resumeContext();
    const entries = Array.from(this.channels.entries());
    const errors: Record<string, string | null> = {};
    if (entries.length === 0) return errors;

    const anchorTime = entries[0][1].audio.currentTime || 0;
    entries.forEach(([, ch]) => {
      if (Math.abs((ch.audio.currentTime || 0) - anchorTime) > 0.08) {
        ch.audio.currentTime = anchorTime;
      }
    });

    await Promise.all(
      entries.map(async ([key, ch]) => {
        try {
          await ch.audio.play();
          errors[key] = null;
        } catch (err) {
          errors[key] = err instanceof Error ? err.message : "Failed to play stem audio.";
        }
      })
    );
    return errors;
  }

  pauseAll(): void {
    this.channels.forEach((ch) => {
      ch.audio.pause();
    });
  }

  async toggleSingleStem(key: string): Promise<boolean> {
    await this.resumeContext();
    const ch = this.channels.get(key);
    if (!ch) throw new Error(`Stem audio element '${key}' is not ready.`);
    if (ch.audio.paused) {
      await ch.audio.play();
      return true;
    }
    ch.audio.pause();
    return false;
  }

  dispose(): void {
    this.channels.forEach((ch) => {
      ch.audio.pause();
      try {
        ch.source?.disconnect();
        ch.gainNode?.disconnect();
        ch.analyser?.disconnect();
      } catch {
        // Ignore cleanup exceptions
      }
    });
    this.channels.clear();
    if (this.ctx) {
      void this.ctx.close();
      this.ctx = null;
      this.masterGain = null;
      this.masterAnalyser = null;
      this.masterBins = null;
    }
  }
}
