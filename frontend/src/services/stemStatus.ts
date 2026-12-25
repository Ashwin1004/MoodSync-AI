import { resolveBackendUrl } from "./api";
import type {
  JobResultUrls,
  JobStatusResponse,
  ManifestStemDetail,
  StemArtifactKey,
} from "../types/api";

export const ORDERED_STEM_KEYS: StemArtifactKey[] = [
  "bass",
  "drums",
  "harmony",
  "guitar",
  "piano",
  "vocals_residual",
];

export const CORE_EXPECTED_STEMS: StemArtifactKey[] = ["bass", "drums", "harmony"];

export interface ResolvedStemChannel {
  key: StemArtifactKey;
  url: string;
}

export interface StemStatusAssessment {
  badgeLabel: string;
  severity: "active" | "warning" | "muted_info" | "pending";
  isUnusableOrSilent: boolean;
  rmsDisplay: string | null;
  warningDetail: string | null;
}

/**
 * Extracts strictly the individual stem WAV URLs returned by `job.result_urls`.
 * Explicitly rejects any full-mix URL (`mix_wav`, `mix_mp3`) so stems never alias the mix.
 */
export function resolveStemAudioUrls(
  urls: JobResultUrls | null | undefined,
  urlResolver: (raw: string) => string = resolveBackendUrl
): ResolvedStemChannel[] {
  if (!urls) return [];
  const channels: ResolvedStemChannel[] = [];
  for (const key of ORDERED_STEM_KEYS) {
    const raw = urls[key];
    if (!raw || typeof raw !== "string") continue;
    const lowered = raw.toLowerCase();
    if (lowered.includes("/files/mix_wav") || lowered.includes("/files/mix_mp3")) {
      continue;
    }
    channels.push({ key, url: urlResolver(raw) });
  }
  return channels;
}

/**
 * Evaluates a stem's honest operational status using manifest stem_details AND
 * backend validation checks — never labeling a stem Active merely because its URL exists.
 */
export function classifyStemStatus(
  stemKey: StemArtifactKey,
  detail: ManifestStemDetail | undefined,
  job: JobStatusResponse
): StemStatusAssessment {
  const rmsVal = detail?.rms_dbfs;
  const rmsDisplay = typeof rmsVal === "number" ? `${rmsVal.toFixed(2)} dBFS` : null;

  const matchingPresenceFailure = (job.instrument_presence_checks || []).find(
    (chk) =>
      chk.mapped_stem === stemKey &&
      (chk.status === "separation_failure" ||
        chk.status === "separation_failure_misassigned" ||
        chk.status === "extraction_inconclusive")
  );

  const matchingValidationError = (job.validation_errors || []).find((msg) =>
    msg.toLowerCase().includes(stemKey)
  );

  if (detail) {
    const isSilent = Boolean(detail.is_silent) || (typeof rmsVal === "number" && rmsVal <= -60.0);
    const isNearlySilent =
      Boolean(detail.is_nearly_silent) || (!isSilent && typeof rmsVal === "number" && rmsVal < -48.0);
    const status = detail.status || "";

    if (
      status === "separation_failure" ||
      status === "separation_failure_misassigned" ||
      matchingPresenceFailure
    ) {
      const misRatio =
        detail.misassigned_to_harmony_ratio ??
        (matchingPresenceFailure?.evidence?.bass_misassigned_to_harmony_ratio as number | undefined);
      return {
        badgeLabel:
          status === "separation_failure_misassigned" ||
          matchingPresenceFailure?.status === "separation_failure_misassigned"
            ? "Warning: Misassigned"
            : "Warning: Separation Failure",
        severity: "warning",
        isUnusableOrSilent: true,
        rmsDisplay,
        warningDetail:
          misRatio && misRatio >= 0.5
            ? `Stem measured ${rmsDisplay || "silent"}; ${(misRatio * 100).toFixed(0)}% of source energy stayed in harmony.wav.`
            : `Stem measured ${rmsDisplay || "below -60 dBFS"} and failed source extraction.`,
      };
    }

    if (status === "not_requested") {
      const quietLabel = isSilent
        ? "Not Requested (Silent)"
        : isNearlySilent
          ? "Not Requested (Nearly Silent)"
          : "Not Requested";
      return {
        badgeLabel: quietLabel,
        severity: "muted_info",
        isUnusableOrSilent: isSilent || isNearlySilent,
        rmsDisplay,
        warningDetail: detail.excluded
          ? `Excluded by prompt (${rmsDisplay || "silent"}; low-level residual bleed).`
          : `Not requested in prompt (${rmsDisplay || "residual"}).`,
      };
    }

    if (status === "instrument_absent_in_source" || isSilent) {
      return {
        badgeLabel: isSilent ? "Silent Stem" : "Absent in Source",
        severity: "warning",
        isUnusableOrSilent: true,
        rmsDisplay,
        warningDetail: `Stem RMS is ${rmsDisplay || "below -60 dBFS"} (effectively silent or absent in source audio).`,
      };
    }

    if (status === "extraction_inconclusive") {
      return {
        badgeLabel: "Warning: Inconclusive",
        severity: "warning",
        isUnusableOrSilent: true,
        rmsDisplay,
        warningDetail: `Stem level (${rmsDisplay || "low"}) does not correlate cleanly with source acoustics.`,
      };
    }

    if (isNearlySilent) {
      return {
        badgeLabel: "Nearly Silent Residual",
        severity: "warning",
        isUnusableOrSilent: true,
        rmsDisplay,
        warningDetail: `Stem RMS is ${rmsDisplay} (< -48 dBFS); nearly silent residual bleed rather than an active instrument.`,
      };
    }

    if (status === "active") {
      return {
        badgeLabel: "Active",
        severity: "active",
        isUnusableOrSilent: false,
        rmsDisplay,
        warningDetail: null,
      };
    }
  }

  if (matchingPresenceFailure || matchingValidationError) {
    return {
      badgeLabel: "Warning: Separation Issue",
      severity: "warning",
      isUnusableOrSilent: true,
      rmsDisplay,
      warningDetail:
        matchingValidationError ||
        `Validation flagged '${stemKey}' (${matchingPresenceFailure?.status}).`,
    };
  }

  return {
    badgeLabel: "Unverified (Manifest Pending)",
    severity: "pending",
    isUnusableOrSilent: false,
    rmsDisplay: null,
    warningDetail: null,
  };
}
