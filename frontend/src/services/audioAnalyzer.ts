export interface AudioEnergyLevels {
  overall: number;
  bass: number;
  mid: number;
  high: number;
}

export class StudioAudioAnalyzer {
  private ctx: AudioContext | null = null;
  private analyser: AnalyserNode | null = null;
  private gainNode: GainNode | null = null;
  private sourceMap = new WeakMap<HTMLMediaElement, MediaElementAudioSourceNode>();
  private externalAnalyser: AnalyserNode | null = null;
  private bins: Uint8Array<ArrayBuffer> | null = null;
  private extBins: Uint8Array<ArrayBuffer> | null = null;
  private connected = false;

  attachMediaElement(audioEl: HTMLMediaElement): boolean {
    if (typeof window === "undefined") return false;
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return false;

    try {
      if (!this.ctx) {
        this.ctx = new AudioCtx();
      }
      if (this.ctx.state === "suspended") {
        void this.ctx.resume();
      }
      if (!this.analyser) {
        this.analyser = this.ctx.createAnalyser();
        this.analyser.fftSize = 256;
        this.analyser.smoothingTimeConstant = 0.8;
        this.bins = new Uint8Array(new ArrayBuffer(this.analyser.frequencyBinCount));
      }
      if (!this.gainNode) {
        this.gainNode = this.ctx.createGain();
        this.gainNode.gain.value = 1;
        this.analyser.connect(this.gainNode);
        this.gainNode.connect(this.ctx.destination);
      }
      if (!this.sourceMap.has(audioEl)) {
        const src = this.ctx.createMediaElementSource(audioEl);
        src.connect(this.analyser);
        this.sourceMap.set(audioEl, src);
      }
      this.connected = true;
      return true;
    } catch {
      this.connected = false;
      return false;
    }
  }

  setVolume(linearGain: number): void {
    if (this.gainNode && this.ctx) {
      this.gainNode.gain.setTargetAtTime(Math.max(0, Math.min(1, linearGain)), this.ctx.currentTime, 0.015);
    }
  }

  setExternalAnalyser(node: AnalyserNode | null): void {
    this.externalAnalyser = node;
    if (node) {
      this.extBins = new Uint8Array(new ArrayBuffer(node.frequencyBinCount));
    } else {
      this.extBins = null;
    }
  }

  getActiveAnalyser(): AnalyserNode | null {
    return this.externalAnalyser || (this.connected ? this.analyser : null);
  }

  sampleLevels(): AudioEnergyLevels | null {
    const activeNode = this.externalAnalyser || (this.connected ? this.analyser : null);
    const targetBins = this.externalAnalyser ? this.extBins : this.bins;
    if (!activeNode || !targetBins) return null;

    try {
      activeNode.getByteFrequencyData(targetBins);
      const n = targetBins.length;
      if (n === 0) return null;
      const bassEnd = Math.max(1, Math.floor(n * 0.16));
      const midEnd = Math.max(bassEnd + 1, Math.floor(n * 0.56));

      let bSum = 0;
      let mSum = 0;
      let hSum = 0;
      for (let i = 0; i < n; i += 1) {
        const v = targetBins[i] / 255;
        if (i < bassEnd) bSum += v;
        else if (i < midEnd) mSum += v;
        else hSum += v;
      }

      const bass = bSum / bassEnd;
      const mid = mSum / Math.max(1, midEnd - bassEnd);
      const high = hSum / Math.max(1, n - midEnd);
      const overall = bass * 0.45 + mid * 0.35 + high * 0.2;
      return { overall, bass, mid, high };
    } catch {
      return null;
    }
  }

  dispose(): void {
    this.externalAnalyser = null;
    this.extBins = null;
    if (this.ctx) {
      void this.ctx.close();
      this.ctx = null;
      this.analyser = null;
      this.gainNode = null;
      this.connected = false;
    }
  }
}

export async function decodeAudioWaveformPeaks(
  audioUrl: string,
  bucketCount = 96,
  signal?: AbortSignal,
  normalizeToPeak = true
): Promise<number[] | null> {
  if (typeof window === "undefined") return null;
  const AudioCtx =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!AudioCtx) return null;

  let tempCtx: AudioContext | null = null;
  try {
    const res = await fetch(audioUrl, { signal });
    if (!res.ok) return null;
    const arrBuf = await res.arrayBuffer();
    tempCtx = new AudioCtx();
    const decoded = await tempCtx.decodeAudioData(arrBuf);
    const channel = decoded.getChannelData(0);
    if (!channel || channel.length === 0) return null;

    const step = Math.max(1, Math.floor(channel.length / bucketCount));
    const peaks: number[] = [];
    let maxPeak = 0.001;
    for (let i = 0; i < bucketCount; i += 1) {
      const start = i * step;
      const end = Math.min(channel.length, start + step);
      let peak = 0;
      const innerStep = Math.max(1, Math.floor((end - start) / 48));
      for (let j = start; j < end; j += innerStep) {
        const amp = Math.abs(channel[j]);
        if (amp > peak) peak = amp;
      }
      if (peak > maxPeak) maxPeak = peak;
      peaks.push(peak);
    }
    if (!normalizeToPeak) {
      // Scale stems using true dBFS amplitude (-65 dBFS .. 0 dBFS) so silent -90 dBFS noise never inflates to full height
      return peaks.map((p) => {
        const db = 20 * Math.log10(p + 1e-7);
        if (db <= -65) return 0.04;
        return Math.max(0.04, Math.min(1, (db + 65) / 65));
      });
    }
    return peaks.map((p) => Math.max(0.06, Math.min(1, p / maxPeak)));
  } catch {
    return null;
  } finally {
    if (tempCtx) {
      void tempCtx.close();
    }
  }
}
