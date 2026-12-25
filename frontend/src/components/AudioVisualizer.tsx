import React, { useEffect, useRef } from "react";
import type { StudioAudioAnalyzer } from "../services/audioAnalyzer";

interface AudioVisualizerProps {
  analyzer: StudioAudioAnalyzer;
  isPlaying: boolean;
  heightPx?: number;
  barCount?: number;
  className?: string;
}

/**
 * Real-time Web Audio API AnalyserNode spectrum visualizer.
 * Renders actual FFT frequency bins when playing and transitions cleanly
 * to a resting analog horizon line when paused or idle (never fabricates fake data).
 */
export const AudioVisualizer: React.FC<AudioVisualizerProps> = ({
  analyzer,
  isPlaying,
  heightPx = 68,
  barCount = 48,
  className = "",
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const smoothedBarsRef = useRef<Float32Array>(new Float32Array(barCount));
  const binsRef = useRef<Uint8Array<ArrayBuffer> | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let rafId = 0;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);

    const drawFrame = () => {
      const width = canvas.clientWidth || 400;
      const height = heightPx;
      if (canvas.width !== Math.floor(width * dpr) || canvas.height !== Math.floor(height * dpr)) {
        canvas.width = Math.floor(width * dpr);
        canvas.height = Math.floor(height * dpr);
      }

      ctx.save();
      ctx.scale(dpr, dpr);
      ctx.clearRect(0, 0, width, height);

      const node = isPlaying ? analyzer.getActiveAnalyser() : null;
      let fftBins: Uint8Array<ArrayBuffer> | null = null;
      if (node && isPlaying) {
        if (!binsRef.current || binsRef.current.length !== node.frequencyBinCount) {
          binsRef.current = new Uint8Array(new ArrayBuffer(node.frequencyBinCount));
        }
        fftBins = binsRef.current;
        node.getByteFrequencyData(fftBins);
      }

      // Draw fine analog baseline
      ctx.strokeStyle = "rgba(213, 192, 156, 0.14)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, height - 3);
      ctx.lineTo(width, height - 3);
      ctx.stroke();

      const gap = 3;
      const totalGap = gap * (barCount - 1);
      const barWidth = Math.max(2, (width - totalGap) / barCount);

      for (let i = 0; i < barCount; i += 1) {
        let targetVal = 0;
        if (fftBins && fftBins.length > 0) {
          // Focus across audible bins with slight log emphasis on bass/mids
          const idx = Math.min(
            fftBins.length - 1,
            Math.floor(Math.pow(i / barCount, 1.25) * fftBins.length)
          );
          targetVal = fftBins[idx] / 255;
        }
        const prev = smoothedBarsRef.current[i] || 0;
        const next = targetVal > prev ? prev * 0.35 + targetVal * 0.65 : prev * 0.84;
        smoothedBarsRef.current[i] = next < 0.004 ? 0 : next;

        const barH = Math.max(3, smoothedBarsRef.current[i] * (height - 8));
        const x = i * (barWidth + gap);
        const y = height - 3 - barH;

        const grad = ctx.createLinearGradient(0, y, 0, height - 3);
        grad.addColorStop(0, "#E6A94E");
        grad.addColorStop(0.6, "#C87A42");
        grad.addColorStop(1, "#8A3F40");

        ctx.fillStyle = smoothedBarsRef.current[i] > 0.01 ? grad : "rgba(54, 44, 34, 0.55)";
        ctx.beginPath();
        ctx.roundRect(x, y, barWidth, barH, 1.5);
        ctx.fill();
      }

      ctx.restore();
      const stillDecaying = smoothedBarsRef.current.some((v) => v > 0.005);
      if (isPlaying || stillDecaying) {
        rafId = requestAnimationFrame(drawFrame);
      }
    };

    rafId = requestAnimationFrame(drawFrame);
    return () => cancelAnimationFrame(rafId);
  }, [analyzer, barCount, heightPx, isPlaying]);

  return (
    <div className={`w-full ${className}`}>
      <canvas
        ref={canvasRef}
        style={{ height: `${heightPx}px` }}
        className="block w-full"
        aria-label={isPlaying ? "Live audio frequency spectrum" : "Audio spectrum idle"}
      />
    </div>
  );
};
