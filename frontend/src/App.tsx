import { useCallback, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { AboutView } from "./components/AboutView";
import { CreationStudio } from "./components/CreationStudio";
import { GenerationStage } from "./components/GenerationStage";
import { HeroStage } from "./components/HeroStage";
import { InstrumentLibraryView } from "./components/InstrumentLibraryView";
import { MixPlayer } from "./components/MixPlayer";
import { MyCreationsView } from "./components/MyCreationsView";
import { SettingsModal } from "./components/SettingsModal";
import { Sidebar, type StudioView } from "./components/Sidebar";
import { StemsConsole } from "./components/StemsConsole";
import { useBackendHealth } from "./hooks/useBackendHealth";
import { useJobPolling } from "./hooks/useJobPolling";
import { StudioAudioAnalyzer, type AudioEnergyLevels } from "./services/audioAnalyzer";

export function App() {
  const [activeView, setActiveView] = useState<StudioView>("studio");
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [mixPlaying, setMixPlaying] = useState(false);
  const [stemsPlaying, setStemsPlaying] = useState(false);
  const [mixPauseSignal, setMixPauseSignal] = useState(0);
  const [stemsPauseSignal, setStemsPauseSignal] = useState(0);

  const handleMixPlaybackChange = useCallback((playing: boolean) => {
    setMixPlaying(playing);
    if (playing) {
      setStemsPauseSignal((n) => n + 1);
    }
  }, []);

  const handleStemPlaybackChange = useCallback((playing: boolean) => {
    setStemsPlaying(playing);
    if (playing) {
      setMixPauseSignal((n) => n + 1);
    }
  }, []);

  const connection = useBackendHealth();
  const jobWorkflow = useJobPolling();
  const analyzer = useMemo(() => new StudioAudioAnalyzer(), []);
  const audioEnergyRef = useRef<AudioEnergyLevels | null>(null);

  const isAnyAudioPlaying = mixPlaying || stemsPlaying;

  const scrollToStudioPanel = () => {
    setActiveView("studio");
    window.setTimeout(() => {
      document.getElementById("creation-studio")?.scrollIntoView({ behavior: "smooth" });
    }, 60);
  };

  const activeJob = jobWorkflow.activeJob;
  const isJobBusy = Boolean(
    activeJob && (activeJob.status === "queued" || activeJob.status === "processing")
  );
  const showPlayerAndStems = Boolean(
    activeJob &&
      (activeJob.status === "completed" || activeJob.status === "validation_failed") &&
      activeJob.result_urls
  );

  // Real session navigation index for Previous/Next controls
  const creations = jobWorkflow.creations;
  const activeCreationIndex = activeJob
    ? creations.findIndex((c) => c.jobId === activeJob.job_id)
    : -1;
  const canGoPrevious = activeCreationIndex >= 0 && activeCreationIndex < creations.length - 1;
  const canGoNext = activeCreationIndex > 0;

  return (
    <div className="relative min-h-screen bg-[#0C0B09] text-[#F1E5D0]">
      {/* Subtle analog studio film grain overlay */}
      <div aria-hidden="true" className="studio-grain pointer-events-none fixed inset-0 z-50" />

      <Sidebar
        activeView={activeView}
        onSelectView={setActiveView}
        onOpenSettings={() => setSettingsOpen(true)}
        connection={connection}
        creationsCount={creations.length}
        mobileOpen={mobileMenuOpen}
        onToggleMobile={setMobileMenuOpen}
      />

      <main className="lg:pl-64">
        {connection.status === "degraded" && connection.ready && !connection.ready.ready && (
          <div
            role="status"
            className="border-b border-[#8A3F40] bg-[#211C17] px-6 py-2.5 font-mono text-xs text-[#F1E5D0]"
          >
            <span className="font-semibold text-[#C87A42]">Service Degraded (503):</span>{" "}
            {connection.errorMessage ||
              "Spring Boot backend is online, but the internal Python audio engine is currently unavailable."}
          </div>
        )}
        <AnimatePresence mode="wait">
          {activeView === "studio" && (
            <motion.div
              key="view-studio"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.2 }}
            >
              <HeroStage
                onJumpToStudio={scrollToStudioPanel}
                isGenerating={isJobBusy}
                isAudioPlaying={isAnyAudioPlaying}
                analyzer={analyzer}
                audioEnergyRef={audioEnergyRef}
              />

              <div className="mx-auto max-w-6xl space-y-8 px-6 py-8 md:px-10 md:py-10">
                <CreationStudio
                  isSubmitting={jobWorkflow.isSubmitting}
                  isBusy={isJobBusy}
                  submitError={jobWorkflow.submitError}
                  isAudioPlaying={isAnyAudioPlaying}
                  audioEnergyRef={audioEnergyRef}
                  onGenerate={async (req, meta) => {
                    await jobWorkflow.submitJob(req, meta);
                  }}
                />

                {activeJob && (
                  <GenerationStage
                    job={activeJob}
                    isPolling={jobWorkflow.isPolling}
                    pollingError={jobWorkflow.pollingError}
                    audioEnergyRef={audioEnergyRef}
                    onRetry={jobWorkflow.retryActiveJob}
                    onDismiss={jobWorkflow.clearActiveJob}
                  />
                )}

                {showPlayerAndStems && activeJob && (
                  <>
                    <MixPlayer
                      job={activeJob}
                      manifest={jobWorkflow.activeManifest}
                      analyzer={analyzer}
                      pauseSignal={mixPauseSignal}
                      onPlaybackStateChange={handleMixPlaybackChange}
                      audioEnergyRef={audioEnergyRef}
                      canGoPrevious={canGoPrevious}
                      canGoNext={canGoNext}
                      onPreviousTrack={() => {
                        if (canGoPrevious) {
                          void jobWorkflow.loadExistingJob(creations[activeCreationIndex + 1].jobId);
                        }
                      }}
                      onNextTrack={() => {
                        if (canGoNext) {
                          void jobWorkflow.loadExistingJob(creations[activeCreationIndex - 1].jobId);
                        }
                      }}
                    />
                    <StemsConsole
                      job={activeJob}
                      manifest={jobWorkflow.activeManifest}
                      analyzer={analyzer}
                      pauseSignal={stemsPauseSignal}
                      onStemPlaybackChange={handleStemPlaybackChange}
                      audioEnergyRef={audioEnergyRef}
                    />
                  </>
                )}
              </div>
            </motion.div>
          )}

          {activeView === "creations" && (
            <motion.div
              key="view-creations"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.2 }}
            >
              <MyCreationsView
                creations={creations}
                pollingError={jobWorkflow.pollingError}
                onLoadJob={async (jobId) => {
                  const loaded = await jobWorkflow.loadExistingJob(jobId);
                  if (loaded) {
                    setActiveView("studio");
                  }
                  return loaded;
                }}
              />
            </motion.div>
          )}

          {activeView === "instruments" && (
            <motion.div
              key="view-instruments"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.2 }}
            >
              <InstrumentLibraryView />
            </motion.div>
          )}

          {activeView === "about" && (
            <motion.div
              key="view-about"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.2 }}
            >
              <AboutView />
            </motion.div>
          )}
        </AnimatePresence>
      </main>

      <SettingsModal
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        onSaved={connection.refresh}
        connection={connection}
      />
    </div>
  );
}

export default App;
