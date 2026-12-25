import React, { Component, useEffect, useMemo, useRef, useState } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import * as THREE from "three";
import type { AudioEnergyLevels } from "../services/audioAnalyzer";

export interface MoodVisualIdentity {
  colorHex: string;
  secondaryHex: string;
  speedMultiplier: number;
  ringSpread: number;
}

interface WorkspaceSculpture3DProps {
  moodIdentity: MoodVisualIdentity;
  instrumentCount: number;
  hasBass: boolean;
  hasPercussion: boolean;
  isAudioPlaying: boolean;
  audioEnergyRef?: React.MutableRefObject<AudioEnergyLevels | null>;
}

function supportsWebGL(): boolean {
  if (typeof window === "undefined") return false;
  try {
    const c = document.createElement("canvas");
    return Boolean(window.WebGLRenderingContext && (c.getContext("webgl2") || c.getContext("webgl")));
  } catch {
    return false;
  }
}

class MiniWebGLErrorBoundary extends Component<
  { children: React.ReactNode; fallback: React.ReactNode },
  { hasError: boolean }
> {
  constructor(props: { children: React.ReactNode; fallback: React.ReactNode }) {
    super(props);
    this.state = { hasError: false };
  }
  static getDerivedStateFromError(): { hasError: boolean } {
    return { hasError: true };
  }
  render() {
    return this.state.hasError ? this.props.fallback : this.props.children;
  }
}

const MiniCssFallback: React.FC<{ moodHex: string }> = ({ moodHex }) => (
  <div className="relative flex h-full w-full items-center justify-center overflow-hidden bg-[#0C0B09]">
    <div
      style={{ borderColor: moodHex }}
      className="vinyl-spinning flex h-24 w-24 items-center justify-center rounded-full border border-dashed opacity-75"
    >
      <div
        style={{ backgroundColor: moodHex }}
        className="h-5 w-5 rounded-full opacity-80 shadow-amberGlow"
      />
    </div>
  </div>
);

interface InnerSceneProps {
  moodIdentity: MoodVisualIdentity;
  instrumentCount: number;
  hasBass: boolean;
  hasPercussion: boolean;
  hovered: boolean;
  isAudioPlaying: boolean;
  audioEnergyRef?: React.MutableRefObject<AudioEnergyLevels | null>;
}

const CompactSculptureMesh: React.FC<InnerSceneProps> = ({
  moodIdentity,
  instrumentCount,
  hasBass,
  hasPercussion,
  hovered,
  isAudioPlaying,
  audioEnergyRef,
}) => {
  const rootRef = useRef<THREE.Group>(null);
  const coreRef = useRef<THREE.Mesh>(null);
  const cageRef = useRef<THREE.Mesh>(null);
  const ringRefs = useRef<Array<THREE.Mesh | null>>([]);
  const pulseRef = useRef<THREE.Mesh>(null);
  const particlesRef = useRef<THREE.Points>(null);
  const accentLightRef = useRef<THREE.PointLight>(null);

  const particlePositions = useMemo(() => {
    const count = 120;
    const arr = new Float32Array(count * 3);
    for (let i = 0; i < count; i += 1) {
      const radius = 1.15 + (((i * 31) % 100) / 100) * 1.45;
      const angle = ((i * 137.5) % 360) * (Math.PI / 180);
      const y = ((((i * 47) % 100) / 100) - 0.5) * 1.3;
      arr[i * 3] = Math.cos(angle) * radius;
      arr[i * 3 + 1] = y;
      arr[i * 3 + 2] = Math.sin(angle) * radius;
    }
    return arr;
  }, []);

  const smoothed = useRef({
    color: new THREE.Color(moodIdentity.colorHex),
    secColor: new THREE.Color(moodIdentity.secondaryHex),
    hoverGain: 0,
    bass: 0.1,
    mid: 0.1,
    high: 0.1,
  });

  useFrame((state, delta) => {
    const t = state.clock.elapsedTime;
    const live = isAudioPlaying ? audioEnergyRef?.current : null;
    const targetBass = live ? live.bass : hasBass ? 0.24 : 0.1;
    const targetMid = live ? live.mid : Math.min(0.45, 0.08 + instrumentCount * 0.05);
    const targetHigh = live ? live.high : hasPercussion ? 0.22 : 0.08;

    const rate = Math.min(1, delta * 7.0);
    smoothed.current.bass = THREE.MathUtils.lerp(smoothed.current.bass, targetBass, rate);
    smoothed.current.mid = THREE.MathUtils.lerp(smoothed.current.mid, targetMid, rate);
    smoothed.current.high = THREE.MathUtils.lerp(smoothed.current.high, targetHigh, rate);
    smoothed.current.hoverGain = THREE.MathUtils.lerp(smoothed.current.hoverGain, hovered ? 1 : 0, rate);

    const targetPrimary = new THREE.Color(moodIdentity.colorHex);
    const targetSec = new THREE.Color(moodIdentity.secondaryHex);
    smoothed.current.color.lerp(targetPrimary, Math.min(1, delta * 4.5));
    smoothed.current.secColor.lerp(targetSec, Math.min(1, delta * 4.5));

    const { bass, mid, high, hoverGain } = smoothed.current;
    const speed = moodIdentity.speedMultiplier * (1 + hoverGain * 0.45 + bass * 0.8);

    // Subtle pointer parallax
    if (rootRef.current) {
      rootRef.current.rotation.y = THREE.MathUtils.lerp(
        rootRef.current.rotation.y,
        state.pointer.x * (0.28 + hoverGain * 0.24),
        0.07
      );
      rootRef.current.rotation.x = THREE.MathUtils.lerp(
        rootRef.current.rotation.x,
        -state.pointer.y * (0.2 + hoverGain * 0.15),
        0.07
      );
      rootRef.current.scale.setScalar(1 + hoverGain * 0.06);
    }

    if (coreRef.current) {
      coreRef.current.rotation.y += delta * 0.42 * speed;
      coreRef.current.rotation.x += delta * 0.24 * speed;
      coreRef.current.scale.setScalar(1 + mid * 0.24 + hoverGain * 0.07);
      const mat = coreRef.current.material as THREE.MeshStandardMaterial;
      mat.color.copy(smoothed.current.color);
      mat.emissive.copy(smoothed.current.secColor);
      mat.emissiveIntensity = 0.28 + hoverGain * 0.25 + mid * 0.2;
    }

    if (cageRef.current) {
      cageRef.current.rotation.y -= delta * 0.26 * speed;
      cageRef.current.rotation.z += delta * 0.18 * speed;
      cageRef.current.scale.setScalar(1 + bass * 0.16);
    }

    const spread = moodIdentity.ringSpread + Math.min(0.24, instrumentCount * 0.03);
    ringRefs.current.forEach((mesh, idx) => {
      if (!mesh) return;
      const dir = idx % 2 === 0 ? 1 : -1;
      mesh.rotation.z += delta * (0.24 + idx * 0.09) * dir * speed;
      mesh.rotation.x = (idx - 1) * 0.72 * spread + Math.sin(t * 0.8 + idx) * 0.15;
      mesh.scale.setScalar(1 + bass * (0.09 + idx * 0.03));
      const mat = mesh.material as THREE.MeshStandardMaterial;
      mat.color.copy(idx === 1 ? smoothed.current.secColor : smoothed.current.color);
      mat.emissive.copy(smoothed.current.secColor);
    });

    if (pulseRef.current) {
      const ph = (t * (0.42 * speed)) % 1;
      pulseRef.current.scale.setScalar(0.9 + ph * 1.35);
      const mat = pulseRef.current.material as THREE.MeshBasicMaterial;
      mat.color.copy(smoothed.current.color);
      mat.opacity = (1 - ph) * (0.3 + high * 0.4 + hoverGain * 0.18);
    }

    if (particlesRef.current) {
      particlesRef.current.rotation.y += delta * (0.09 + high * 0.22);
      const pMat = particlesRef.current.material as THREE.PointsMaterial;
      pMat.color.copy(smoothed.current.color);
      pMat.size = 0.042 + high * 0.025 + hoverGain * 0.015;
    }

    if (accentLightRef.current) {
      accentLightRef.current.color.copy(smoothed.current.color);
      accentLightRef.current.intensity = 10 + hoverGain * 8 + bass * 8;
    }
  });

  return (
    <>
      <ambientLight intensity={0.42} color="#F1E5D0" />
      <pointLight ref={accentLightRef} position={[2.6, 2.2, 2.8]} intensity={12} decay={2} />
      <pointLight position={[-2.6, -1.8, 2.0]} intensity={8} color="#C87A42" decay={2} />

      <group ref={rootRef}>
        <mesh ref={coreRef}>
          <octahedronGeometry args={[0.42, 0]} />
          <meshStandardMaterial metalness={0.92} roughness={0.16} flatShading />
        </mesh>

        <mesh ref={cageRef}>
          <icosahedronGeometry args={[0.62, 1]} />
          <meshStandardMaterial
            color="#F1E5D0"
            metalness={0.82}
            roughness={0.22}
            emissive="#C87A42"
            emissiveIntensity={0.2}
            wireframe
          />
        </mesh>

        {[1.02, 1.28, 1.54].map((radius, idx) => (
          <mesh
            key={radius}
            ref={(el) => {
              ringRefs.current[idx] = el;
            }}
          >
            <torusGeometry args={[radius, 0.022 - idx * 0.003, 18, 78]} />
            <meshStandardMaterial metalness={0.88} roughness={0.2} emissiveIntensity={0.22} />
          </mesh>
        ))}

        <mesh ref={pulseRef} rotation={[Math.PI * 0.45, 0, 0]}>
          <ringGeometry args={[0.92, 0.95, 64]} />
          <meshBasicMaterial transparent opacity={0.25} side={THREE.DoubleSide} />
        </mesh>

        <points ref={particlesRef}>
          <bufferGeometry>
            <bufferAttribute
              attach="attributes-position"
              count={particlePositions.length / 3}
              array={particlePositions}
              itemSize={3}
            />
          </bufferGeometry>
          <pointsMaterial
            size={0.042}
            sizeAttenuation
            transparent
            opacity={0.78}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </points>
      </group>
    </>
  );
};

export const WorkspaceSculpture3D: React.FC<WorkspaceSculpture3DProps> = ({
  moodIdentity,
  instrumentCount,
  hasBass,
  hasPercussion,
  isAudioPlaying,
  audioEnergyRef,
}) => {
  const [canWebGL, setCanWebGL] = useState(false);
  const [hovered, setHovered] = useState(false);
  const [visible, setVisible] = useState(true);

  useEffect(() => {
    setCanWebGL(supportsWebGL());
    const onVis = () => setVisible(!document.hidden);
    document.addEventListener("visibilitychange", onVis);
    return () => document.removeEventListener("visibilitychange", onVis);
  }, []);

  return (
    <div
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      className="relative h-36 w-full overflow-hidden rounded border border-[#362C22] bg-[#0C0B09] shadow-inner transition-colors hover:border-[#C87A42]/60 sm:h-40 sm:w-64 lg:w-72"
    >
      {/* Subtle Copper Top-Edge Light Strip */}
      <div
        aria-hidden="true"
        style={{ background: `linear-gradient(90deg, transparent, ${moodIdentity.colorHex}, transparent)` }}
        className="pointer-events-none absolute inset-x-0 top-0 z-10 h-[1px] opacity-65 transition-all duration-500"
      />

      {!canWebGL ? (
        <MiniCssFallback moodHex={moodIdentity.colorHex} />
      ) : (
        <MiniWebGLErrorBoundary fallback={<MiniCssFallback moodHex={moodIdentity.colorHex} />}>
          <Canvas
            frameloop={visible ? "always" : "demand"}
            dpr={[1, 1.5]}
            camera={{ position: [0, 0, 3.8], fov: 40 }}
            gl={{ antialias: true, alpha: true, powerPreference: "high-performance" }}
          >
            <CompactSculptureMesh
              moodIdentity={moodIdentity}
              instrumentCount={instrumentCount}
              hasBass={hasBass}
              hasPercussion={hasPercussion}
              hovered={hovered}
              isAudioPlaying={isAudioPlaying}
              audioEnergyRef={audioEnergyRef}
            />
          </Canvas>
        </MiniWebGLErrorBoundary>
      )}

      {/* Telemetry Overlay */}
      <div className="pointer-events-none absolute inset-x-2.5 bottom-2 flex items-center justify-between font-mono text-[9px] uppercase tracking-[0.18em] text-[#D5C09C]/75">
        <span>{hovered ? "Sculpture Focus" : "Resonance Bay"}</span>
        <span style={{ color: moodIdentity.colorHex }}>
          {isAudioPlaying ? "● Audio Sync" : `${instrumentCount} Inst`}
        </span>
      </div>
    </div>
  );
};
