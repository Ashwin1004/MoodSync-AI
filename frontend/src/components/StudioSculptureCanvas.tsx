import React, { Component, useEffect, useMemo, useRef, useState } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import * as THREE from "three";
import type { AudioEnergyLevels } from "../services/audioAnalyzer";

interface StudioSculptureCanvasProps {
  active?: boolean;
  intense?: boolean;
  audioEnergyRef?: React.MutableRefObject<AudioEnergyLevels | null>;
  className?: string;
}

function supportsWebGL(): boolean {
  if (typeof window === "undefined") return false;
  try {
    const canvas = document.createElement("canvas");
    return Boolean(
      window.WebGLRenderingContext &&
        (canvas.getContext("webgl2") || canvas.getContext("webgl"))
    );
  } catch {
    return false;
  }
}

class WebGLErrorBoundary extends Component<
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
    if (this.state.hasError) {
      return this.props.fallback;
    }
    return this.props.children;
  }
}

const CssSculptureFallback: React.FC<{ active?: boolean; intense?: boolean }> = ({
  active,
  intense,
}) => (
  <div className="relative flex h-full w-full items-center justify-center overflow-hidden">
    <div
      className={`absolute h-72 w-72 rounded-full border border-[#E6A94E]/25 ${
        active || intense ? "animate-ping" : ""
      }`}
      style={{ animationDuration: intense ? "2.2s" : "4.2s" }}
    />
    <div className="relative flex h-60 w-60 items-center justify-center rounded-full border border-[#C87A42]/45 bg-[radial-gradient(circle_at_center,rgba(230,169,78,0.22)_0%,rgba(12,11,9,0.95)_72%)] shadow-[0_0_70px_rgba(230,169,78,0.16)]">
      <div className="vinyl-spinning flex h-44 w-44 items-center justify-center rounded-full border border-dashed border-[#E6A94E]/50">
        <div className="flex h-24 w-24 items-center justify-center rounded-full border border-[#F1E5D0]/25 bg-[#211C17]">
          <div className="h-4 w-4 rounded-full bg-[#E6A94E]" />
        </div>
      </div>
    </div>
  </div>
);

const WAVE_VERTEX_SHADER = `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

const WAVE_FRAGMENT_SHADER = `
  uniform float uTime;
  uniform float uBass;
  uniform float uMid;
  uniform float uHigh;
  uniform float uIntensity;
  varying vec2 vUv;

  void main() {
    vec2 centered = (vUv - 0.5) * 2.0;
    float r = length(centered);
    if (r > 1.0) discard;

    float freq = 14.0 + uHigh * 12.0;
    float waveA = sin(r * freq - uTime * (1.8 + uBass * 3.0));
    float waveB = sin(r * (freq * 1.65) - uTime * (1.2 + uMid * 2.4));
    float rings = smoothstep(0.65, 0.98, 0.5 + 0.35 * waveA + 0.25 * waveB);

    float fadeEdge = pow(max(0.0, 1.0 - r), 1.45);
    float coreGlow = exp(-r * 3.2) * (0.35 + uBass * 0.55);

    vec3 amber = vec3(0.902, 0.663, 0.306);
    vec3 copper = vec3(0.784, 0.478, 0.259);
    vec3 burgundy = vec3(0.541, 0.247, 0.251);

    vec3 col = mix(copper, amber, rings * 0.8 + coreGlow * 0.5);
    col = mix(col, burgundy, smoothstep(0.55, 0.95, r) * 0.45);

    float alpha = (rings * 0.42 * fadeEdge + coreGlow * 0.45) * (0.55 + uIntensity * 0.85);
    gl_FragColor = vec4(col, clamp(alpha, 0.0, 0.88));
  }
`;

function createVolumetricGlowTexture(): THREE.CanvasTexture | null {
  if (typeof document === "undefined") return null;
  const canvas = document.createElement("canvas");
  canvas.width = 128;
  canvas.height = 128;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  const grad = ctx.createRadialGradient(64, 64, 2, 64, 64, 64);
  grad.addColorStop(0, "rgba(230, 169, 78, 0.55)");
  grad.addColorStop(0.35, "rgba(200, 122, 66, 0.22)");
  grad.addColorStop(0.75, "rgba(138, 63, 64, 0.06)");
  grad.addColorStop(1, "rgba(12, 11, 9, 0)");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 128, 128);
  const tex = new THREE.CanvasTexture(canvas);
  tex.needsUpdate = true;
  return tex;
}

interface SceneProps {
  intense?: boolean;
  isMobile: boolean;
  audioEnergyRef?: React.MutableRefObject<AudioEnergyLevels | null>;
}

const AcousticSculptureScene: React.FC<SceneProps> = ({
  intense,
  isMobile,
  audioEnergyRef,
}) => {
  const rootRef = useRef<THREE.Group>(null);
  const ringRefs = useRef<Array<THREE.Mesh | null>>([]);
  const coreSolidRef = useRef<THREE.Mesh>(null);
  const coreCageRef = useRef<THREE.Mesh>(null);
  const waveRingRefs = useRef<Array<THREE.Mesh | null>>([]);
  const particlesRef = useRef<THREE.Points>(null);
  const orbitingLightRef = useRef<THREE.PointLight>(null);

  const glowTexture = useMemo(() => createVolumetricGlowTexture(), []);

  const waveShaderMaterial = useMemo(
    () =>
      new THREE.ShaderMaterial({
        vertexShader: WAVE_VERTEX_SHADER,
        fragmentShader: WAVE_FRAGMENT_SHADER,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        side: THREE.DoubleSide,
        uniforms: {
          uTime: { value: 0 },
          uBass: { value: 0.1 },
          uMid: { value: 0.1 },
          uHigh: { value: 0.1 },
          uIntensity: { value: 0.4 },
        },
      }),
    []
  );

  const particleData = useMemo(() => {
    const count = isMobile ? 160 : 380;
    const positions = new Float32Array(count * 3);
    const colors = new Float32Array(count * 3);
    const amber = new THREE.Color("#E6A94E");
    const copper = new THREE.Color("#C87A42");
    const ivory = new THREE.Color("#F1E5D0");

    for (let i = 0; i < count; i += 1) {
      const r = 1.4 + (((i * 41) % 100) / 100) * 2.55;
      const theta = ((i * 137.508) % 360) * (Math.PI / 180);
      const y = ((((i * 67) % 100) / 100) - 0.5) * 2.4;
      positions[i * 3] = Math.cos(theta) * r;
      positions[i * 3 + 1] = y;
      positions[i * 3 + 2] = Math.sin(theta) * r;

      const c = i % 5 === 0 ? ivory : i % 2 === 0 ? amber : copper;
      colors[i * 3] = c.r;
      colors[i * 3 + 1] = c.g;
      colors[i * 3 + 2] = c.b;
    }
    return { count, positions, colors };
  }, [isMobile]);

  useEffect(() => {
    return () => {
      waveShaderMaterial.dispose();
      glowTexture?.dispose();
    };
  }, [glowTexture, waveShaderMaterial]);

  const smoothedEnergy = useRef({ bass: 0.08, mid: 0.08, high: 0.06, overall: 0.08 });

  useFrame((state, delta) => {
    const t = state.clock.elapsedTime;
    const live = audioEnergyRef?.current;
    const targetBass = live ? live.bass : intense ? 0.58 : 0.1;
    const targetMid = live ? live.mid : intense ? 0.48 : 0.08;
    const targetHigh = live ? live.high : intense ? 0.36 : 0.06;
    const targetOverall = live ? live.overall : intense ? 0.52 : 0.08;

    const lerpRate = Math.min(1, delta * 8.5);
    smoothedEnergy.current.bass = THREE.MathUtils.lerp(smoothedEnergy.current.bass, targetBass, lerpRate);
    smoothedEnergy.current.mid = THREE.MathUtils.lerp(smoothedEnergy.current.mid, targetMid, lerpRate);
    smoothedEnergy.current.high = THREE.MathUtils.lerp(smoothedEnergy.current.high, targetHigh, lerpRate);
    smoothedEnergy.current.overall = THREE.MathUtils.lerp(smoothedEnergy.current.overall, targetOverall, lerpRate);

    const { bass, mid, high, overall } = smoothedEnergy.current;

    // Gentle camera drift + mouse-controlled parallax
    const camTargetX = state.pointer.x * 0.36 + Math.sin(t * 0.18) * 0.14;
    const camTargetY = state.pointer.y * 0.24 + Math.cos(t * 0.22) * 0.09;
    state.camera.position.x = THREE.MathUtils.lerp(state.camera.position.x, camTargetX, 0.045);
    state.camera.position.y = THREE.MathUtils.lerp(state.camera.position.y, camTargetY, 0.045);
    state.camera.lookAt(0, 0, 0);

    if (rootRef.current) {
      rootRef.current.rotation.y = THREE.MathUtils.lerp(
        rootRef.current.rotation.y,
        state.pointer.x * 0.32,
        0.05
      );
      rootRef.current.rotation.x = THREE.MathUtils.lerp(
        rootRef.current.rotation.x,
        -state.pointer.y * 0.18,
        0.05
      );
    }

    // 1. Slow central resonator rotation modulated by Mid frequencies
    const midBoost = 1 + mid * 1.4 + (intense ? 0.65 : 0);
    if (coreSolidRef.current) {
      coreSolidRef.current.rotation.y += delta * 0.32 * midBoost;
      coreSolidRef.current.rotation.x += delta * 0.16 * midBoost;
      coreSolidRef.current.scale.setScalar(1 + mid * 0.22 + Math.sin(t * 1.9) * 0.025);
    }
    if (coreCageRef.current) {
      coreCageRef.current.rotation.y -= delta * 0.22 * midBoost;
      coreCageRef.current.rotation.z += delta * 0.18;
      coreCageRef.current.scale.setScalar(1 + mid * 0.14 + bass * 0.08);
    }

    // 2. Oscillating concentric metallic rings influenced by Bass frequencies
    const ringConfigs = [
      { speedZ: 0.16, speedX: 0.32, baseTiltX: 0.95, amp: 0.14, bassScale: 0.11 },
      { speedZ: -0.22, speedX: 0.44, baseTiltX: -0.78, amp: 0.18, bassScale: 0.09 },
      { speedZ: 0.28, speedX: 0.56, baseTiltX: 0.48, amp: 0.12, bassScale: 0.075 },
      { speedZ: -0.34, speedX: 0.68, baseTiltX: -1.15, amp: 0.15, bassScale: 0.06 },
      { speedZ: 0.19, speedX: 0.38, baseTiltX: 1.38, amp: 0.1, bassScale: 0.13 },
    ];
    ringRefs.current.forEach((mesh, idx) => {
      if (!mesh) return;
      const cfg = ringConfigs[idx];
      mesh.rotation.z += delta * cfg.speedZ * (1 + bass * 1.35 + (intense ? 0.5 : 0));
      mesh.rotation.x = cfg.baseTiltX + Math.sin(t * cfg.speedX + idx * 1.2) * cfg.amp;
      mesh.rotation.y = Math.cos(t * cfg.speedX * 0.8 + idx) * (cfg.amp * 0.8);
      mesh.scale.setScalar(1 + bass * cfg.bassScale);
    });

    // 3. Expanding circular sound wave rings
    waveRingRefs.current.forEach((mesh, idx) => {
      if (!mesh) return;
      const phase = (t * (0.26 + overall * 0.28 + (intense ? 0.2 : 0)) + idx * 0.333) % 1;
      const scale = 0.85 + phase * 1.95;
      mesh.scale.setScalar(scale);
      const mat = mesh.material as THREE.MeshBasicMaterial;
      mat.opacity = Math.pow(1 - phase, 1.4) * (0.22 + high * 0.38);
    });

    // 4. Shader floor ripples
    waveShaderMaterial.uniforms.uTime.value = t;
    waveShaderMaterial.uniforms.uBass.value = bass;
    waveShaderMaterial.uniforms.uMid.value = mid;
    waveShaderMaterial.uniforms.uHigh.value = high;
    waveShaderMaterial.uniforms.uIntensity.value = Math.min(1.2, overall + (intense ? 0.35 : 0.05));

    // 5. Floating particles influenced by High frequencies
    if (particlesRef.current) {
      particlesRef.current.rotation.y += delta * (0.055 + high * 0.22);
      particlesRef.current.position.y = Math.sin(t * 0.4) * 0.08;
      const pMat = particlesRef.current.material as THREE.PointsMaterial;
      pMat.size = 0.032 + high * 0.028;
      pMat.opacity = 0.58 + high * 0.35;
    }

    // 6. Subtle moving studio spotlight
    if (orbitingLightRef.current) {
      orbitingLightRef.current.position.x = Math.cos(t * 0.35) * 3.4;
      orbitingLightRef.current.position.z = Math.sin(t * 0.35) * 3.0 + 1.2;
      orbitingLightRef.current.intensity = 14 + overall * 18 + (intense ? 8 : 0);
    }
  });

  const ringSpecs = [
    { radius: 2.05, tube: 0.024, color: "#E6A94E", metalness: 0.9, roughness: 0.18, emissive: "#C87A42" },
    { radius: 1.72, tube: 0.032, color: "#C87A42", metalness: 0.86, roughness: 0.24, emissive: "#A94E35" },
    { radius: 1.38, tube: 0.018, color: "#D5C09C", metalness: 0.88, roughness: 0.2, emissive: "#E6A94E" },
    { radius: 1.06, tube: 0.022, color: "#A94E35", metalness: 0.82, roughness: 0.28, emissive: "#8A3F40" },
    { radius: 2.34, tube: 0.012, color: "#F1E5D0", metalness: 0.92, roughness: 0.16, emissive: "#E6A94E" },
  ];

  return (
    <>
      <ambientLight intensity={0.38} color="#F1E5D0" />
      <pointLight
        ref={orbitingLightRef}
        position={[3.2, 2.4, 3.2]}
        intensity={16}
        color="#E6A94E"
        decay={2}
      />
      <pointLight position={[-3.6, -2.2, 2.4]} intensity={11} color="#C87A42" decay={2} />
      <pointLight position={[0.4, 1.2, -3.2]} intensity={8} color="#8A3F40" decay={2} />

      <group ref={rootRef}>
        {/* Volumetric Warm Backlight Halo */}
        {glowTexture && (
          <sprite scale={[5.6, 5.6, 1]} position={[0, 0, -0.9]}>
            <spriteMaterial
              map={glowTexture}
              transparent
              depthWrite={false}
              blending={THREE.AdditiveBlending}
              opacity={0.75}
            />
          </sprite>
        )}

        {/* Concentric Metallic Acoustic Rings */}
        {ringSpecs.map((spec, idx) => (
          <mesh
            key={spec.radius}
            ref={(el) => {
              ringRefs.current[idx] = el;
            }}
          >
            <torusGeometry args={[spec.radius, spec.tube, 24, 112]} />
            <meshStandardMaterial
              color={spec.color}
              metalness={spec.metalness}
              roughness={spec.roughness}
              emissive={spec.emissive}
              emissiveIntensity={0.2}
            />
          </mesh>
        ))}

        {/* Rotating Central Geometric Resonator */}
        <mesh ref={coreSolidRef}>
          <icosahedronGeometry args={[0.52, 0]} />
          <meshStandardMaterial
            color="#E6A94E"
            metalness={0.92}
            roughness={0.14}
            emissive="#A94E35"
            emissiveIntensity={0.28}
            flatShading
          />
        </mesh>

        {/* Outer Harmonic Lattice */}
        <mesh ref={coreCageRef}>
          <icosahedronGeometry args={[0.74, 1]} />
          <meshStandardMaterial
            color="#F1E5D0"
            metalness={0.8}
            roughness={0.22}
            emissive="#E6A94E"
            emissiveIntensity={0.24}
            wireframe
          />
        </mesh>

        {/* Shader-Driven Standing Wave Disc */}
        <mesh
          rotation={[-Math.PI * 0.44, 0, 0]}
          position={[0, -0.95, 0]}
          material={waveShaderMaterial}
        >
          <planeGeometry args={[5.4, 5.4, 1, 1]} />
        </mesh>

        {/* 3 Expanding Pulse Wave Rings */}
        {[0, 1, 2].map((idx) => (
          <mesh
            key={idx}
            ref={(el) => {
              waveRingRefs.current[idx] = el;
            }}
            rotation={[Math.PI * 0.44, 0, 0]}
          >
            <ringGeometry args={[1.05, 1.075, 96]} />
            <meshBasicMaterial
              color={idx % 2 === 0 ? "#E6A94E" : "#C87A42"}
              transparent
              opacity={0.24}
              side={THREE.DoubleSide}
            />
          </mesh>
        ))}

        {/* Hundreds of Optimized Warm Studio Particles */}
        <points ref={particlesRef}>
          <bufferGeometry>
            <bufferAttribute
              attach="attributes-position"
              count={particleData.count}
              array={particleData.positions}
              itemSize={3}
            />
            <bufferAttribute
              attach="attributes-color"
              count={particleData.count}
              array={particleData.colors}
              itemSize={3}
            />
          </bufferGeometry>
          <pointsMaterial
            vertexColors
            size={0.036}
            sizeAttenuation
            transparent
            opacity={0.74}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </points>
      </group>
    </>
  );
};

export const StudioSculptureCanvas: React.FC<StudioSculptureCanvasProps> = ({
  active,
  intense,
  audioEnergyRef,
  className = "h-full w-full",
}) => {
  const [canRenderWebGL, setCanRenderWebGL] = useState(false);
  const [isMobile, setIsMobile] = useState(false);
  const [pageVisible, setPageVisible] = useState(true);

  useEffect(() => {
    setCanRenderWebGL(supportsWebGL());
    const updateSize = () => setIsMobile(window.innerWidth < 768);
    updateSize();
    window.addEventListener("resize", updateSize);

    const onVisibility = () => setPageVisible(!document.hidden);
    document.addEventListener("visibilitychange", onVisibility);

    return () => {
      window.removeEventListener("resize", updateSize);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);

  if (!canRenderWebGL) {
    return (
      <div className={className}>
        <CssSculptureFallback active={active} intense={intense} />
      </div>
    );
  }

  return (
    <WebGLErrorBoundary
      fallback={
        <div className={className}>
          <CssSculptureFallback active={active} intense={intense} />
        </div>
      }
    >
      <div className={className} data-testid="threejs-canvas-container">
        <Canvas
          frameloop={pageVisible ? "always" : "demand"}
          dpr={isMobile ? [1, 1.35] : [1, 1.75]}
          camera={{ position: [0, 0.25, 5.4], fov: 42 }}
          gl={{ antialias: !isMobile, alpha: true, powerPreference: "high-performance" }}
        >
          <AcousticSculptureScene
            intense={intense}
            isMobile={isMobile}
            audioEnergyRef={audioEnergyRef}
          />
        </Canvas>
      </div>
    </WebGLErrorBoundary>
  );
};
