import { afterEach, describe, expect, it, vi } from "vitest";
import { getDisplayBackendTarget, moodSyncApi, resolveBackendUrl } from "../api";
import { isTerminalStatus } from "../../hooks/useJobPolling";
import { computeStemEffectiveGains } from "../stemMixerEngine";
import { classifyStemStatus, resolveStemAudioUrls } from "../stemStatus";
import type { JobResultUrls, JobStatusResponse, ManifestStemDetail } from "../../types/api";

function makeBaseJob(overrides: Partial<JobStatusResponse> = {}): JobStatusResponse {
  return {
    job_id: "e423cf3b-1361-43e6-9dde-86acf0d1f14d",
    status: "validation_failed",
    processing_status: "completed",
    validation_status: "failed",
    validation_passed: false,
    requested_instruments: ["upright bass", "drums", "piano"],
    detected_instruments: ["drums", "harmonic_group"],
    missing_required_instruments: ["upright bass"],
    instrument_presence_checks: [],
    validation_errors: [],
    warnings: [],
    progress: 100,
    created_at: "2026-12-23T00:00:00Z",
    updated_at: "2026-12-23T00:01:00Z",
    ...overrides,
  };
}

describe("MoodSync API client & separated-stem console", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("resolves relative paths and local Spring Boot URLs consistently", () => {
    expect(resolveBackendUrl("/api/v1/jobs/abc")).toContain("/api/v1/jobs/abc");
    expect(resolveBackendUrl("http://127.0.0.1:8090/api/v1/jobs/abc/files/mix_wav")).toContain(
      "/api/v1/jobs/abc/files/mix_wav"
    );
    expect(getDisplayBackendTarget()).toContain("8090");
  });

  it("surfaces Spring Boot 503 readiness when Python audio engine is unavailable", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          ready: false,
          checks: {
            spring_backend: true,
            python_engine_reachable: false,
            python_database: false,
            python_storage: false,
          },
        }),
        { status: 503, headers: { "Content-Type": "application/json" } }
      )
    );
    vi.stubGlobal("fetch", fetchMock);

    const readiness = await moodSyncApi.getReady();
    expect(readiness.ready).toBe(false);
    expect(readiness.checks.spring_backend).toBe(true);
    expect(readiness.checks.python_engine_reachable).toBe(false);
  });

  it("recognizes terminal job lifecycle states so polling stops", () => {
    expect(isTerminalStatus("queued")).toBe(false);
    expect(isTerminalStatus("processing")).toBe(false);
    expect(isTerminalStatus("completed")).toBe(true);
    expect(isTerminalStatus("validation_failed")).toBe(true);
    expect(isTerminalStatus("failed")).toBe(true);
  });

  it("loads distinct individual stem URLs and rejects any accidental full-mix alias", () => {
    const urls: JobResultUrls = {
      mix_wav: "/api/v1/jobs/1/files/mix_wav",
      mix_mp3: "/api/v1/jobs/1/files/mix_mp3",
      drums: "/api/v1/jobs/1/files/drums",
      bass: "/api/v1/jobs/1/files/bass",
      harmony: "/api/v1/jobs/1/files/harmony",
    };
    const resolved = resolveStemAudioUrls(urls, (p) => p);
    expect(resolved).toEqual([
      { key: "bass", url: "/api/v1/jobs/1/files/bass" },
      { key: "drums", url: "/api/v1/jobs/1/files/drums" },
      { key: "harmony", url: "/api/v1/jobs/1/files/harmony" },
    ]);

    // Guard: if a malformed response pointed a stem key to mix_wav/mix_mp3, reject it
    const badUrls: JobResultUrls = {
      bass: "/api/v1/jobs/1/files/mix_wav",
      drums: "/api/v1/jobs/1/files/drums",
      harmony: "/api/v1/jobs/1/files/mix_mp3",
    };
    expect(resolveStemAudioUrls(badUrls, (p) => p)).toEqual([
      { key: "drums", url: "/api/v1/jobs/1/files/drums" },
    ]);
  });

  it("enforces Solo, Mute, and independent Channel Volume routing", () => {
    const base = {
      bass: { volume: 0.4, muted: false, solo: false },
      drums: { volume: 0.8, muted: false, solo: false },
      harmony: { volume: 0.65, muted: false, solo: false },
    };

    // Normal unmuted mix preserves independent per-channel volumes
    expect(computeStemEffectiveGains(base)).toEqual({
      bass: 0.4,
      drums: 0.8,
      harmony: 0.65,
    });

    // Mute affects only the muted channel without altering others
    expect(
      computeStemEffectiveGains({
        ...base,
        drums: { ...base.drums, muted: true },
      })
    ).toEqual({
      bass: 0.4,
      drums: 0,
      harmony: 0.65,
    });

    // Solo mutes all non-soloed channels while honoring each channel's independent volume
    expect(
      computeStemEffectiveGains({
        ...base,
        harmony: { ...base.harmony, solo: true },
      })
    ).toEqual({
      bass: 0,
      drums: 0,
      harmony: 0.65,
    });

    // Master mute silences all stems cleanly
    expect(computeStemEffectiveGains(base, true)).toEqual({
      bass: 0,
      drums: 0,
      harmony: 0,
    });
  });

  it("displays warnings instead of Active for -90.27 dBFS separation failures and misassigned bass", () => {
    const e423BassDetail: ManifestStemDetail = {
      sample_rate: 48000,
      duration_s: 30.0,
      duration_error_s: 0.0,
      rms_dbfs: -90.27,
      peak_dbfs: -60.96,
      is_silent: true,
      status: "separation_failure",
    };
    const e423Job = makeBaseJob();
    const res1 = classifyStemStatus("bass", e423BassDetail, e423Job);
    expect(res1.severity).toBe("warning");
    expect(res1.badgeLabel).not.toBe("Active");
    expect(res1.isUnusableOrSilent).toBe(true);
    expect(res1.rmsDisplay).toBe("-90.27 dBFS");

    // Non-silent (-40.49 dBFS) misassigned bass where manifest had stale 'active' but presence check failed
    const misassignedJob = makeBaseJob({
      job_id: "9ac63d67-057f-4eb8-9501-35f1183718ce",
      instrument_presence_checks: [
        {
          instrument: "upright bass",
          required: true,
          mapped_stem: "bass",
          source_present: true,
          stem_present: false,
          present: false,
          status: "separation_failure_misassigned",
          confidence: 0.3,
          verification_level: "dedicated_stem_and_source_acoustics",
          evidence: { bass_misassigned_to_harmony_ratio: 0.8995 },
        },
      ],
    });
    const staleDetail: ManifestStemDetail = {
      sample_rate: 48000,
      duration_s: 30.0,
      duration_error_s: 0.0,
      rms_dbfs: -40.49,
      peak_dbfs: -12.6,
      is_silent: false,
      status: "active",
      misassigned_to_harmony_ratio: 0.8995,
    };
    const res2 = classifyStemStatus("bass", staleDetail, misassignedJob);
    expect(res2.severity).toBe("warning");
    expect(res2.badgeLabel).toBe("Warning: Misassigned");
    expect(res2.isUnusableOrSilent).toBe(true);

    // Without manifest yet, never falsely mark Active
    const resPending = classifyStemStatus("harmony", undefined, makeBaseJob({ instrument_presence_checks: [] }));
    expect(resPending.badgeLabel).not.toBe("Active");
    expect(resPending.severity).toBe("pending");
  });

  it("never marks nearly silent (-58.12 dBFS) or unrequested stems as Active", () => {
    const cccDrumsLegacy: ManifestStemDetail = {
      sample_rate: 48000,
      duration_s: 30.0,
      duration_error_s: 0.0,
      rms_dbfs: -58.12,
      peak_dbfs: -25.37,
      is_silent: false,
      status: "active",
    };
    const legacyDrums = classifyStemStatus("drums", cccDrumsLegacy, makeBaseJob({ status: "completed" }));
    expect(legacyDrums.badgeLabel).toBe("Nearly Silent Residual");
    expect(legacyDrums.badgeLabel).not.toBe("Active");
    expect(legacyDrums.severity).toBe("warning");
    expect(legacyDrums.isUnusableOrSilent).toBe(true);

    const notReqDrums: ManifestStemDetail = {
      sample_rate: 48000,
      duration_s: 30.0,
      duration_error_s: 0.0,
      rms_dbfs: -58.12,
      peak_dbfs: -25.37,
      is_silent: false,
      is_nearly_silent: true,
      requested: false,
      excluded: true,
      status: "not_requested",
    };
    const unreqRes = classifyStemStatus("drums", notReqDrums, makeBaseJob({ status: "completed", validation_passed: true }));
    expect(unreqRes.badgeLabel).toBe("Not Requested (Nearly Silent)");
    expect(unreqRes.severity).toBe("muted_info");
    expect(unreqRes.isUnusableOrSilent).toBe(true);

    const notReqBass: ManifestStemDetail = {
      sample_rate: 48000,
      duration_s: 30.0,
      duration_error_s: 0.0,
      rms_dbfs: -35.56,
      peak_dbfs: -14.15,
      is_silent: false,
      is_nearly_silent: false,
      requested: false,
      excluded: false,
      status: "not_requested",
    };
    const unreqBassRes = classifyStemStatus("bass", notReqBass, makeBaseJob({ status: "completed", validation_passed: true }));
    expect(unreqBassRes.badgeLabel).toBe("Not Requested");
    expect(unreqBassRes.severity).toBe("muted_info");
  });
});
