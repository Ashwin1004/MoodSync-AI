export type JobLifecycleStatus =
  | "queued"
  | "processing"
  | "completed"
  | "validation_failed"
  | "failed";

export type ProcessingStatus = "queued" | "processing" | "completed" | "failed";
export type ValidationStatus = "pending" | "passed" | "failed" | "not_run";

export interface ErrorDetail {
  code: string;
  message: string;
  retryable: boolean;
  details?: unknown;
}

export interface ErrorResponse {
  error: ErrorDetail;
}

export interface CreateMusicJobRequest {
  prompt: string;
  duration_seconds: number;
  instrumental: boolean;
  requested_bpm?: number | null;
  requested_key?: string | null;
  callback_url?: string | null;
}

export interface CreateMusicJobResponse {
  job_id: string;
  status: JobLifecycleStatus;
  created_at: string;
  status_url: string;
}

export type StemArtifactKey =
  | "drums"
  | "bass"
  | "harmony"
  | "guitar"
  | "piano"
  | "vocals_residual";

export interface JobResultUrls {
  mix_wav?: string | null;
  mix_mp3?: string | null;
  drums?: string | null;
  bass?: string | null;
  guitar?: string | null;
  piano?: string | null;
  harmony?: string | null;
  vocals_residual?: string | null;
  manifest?: string | null;
}

export interface InstrumentPresenceCheck {
  instrument: string;
  requested?: boolean;
  required: boolean;
  excluded?: boolean;
  mapped_stem: string;
  extracted_stem?: string;
  source_present: boolean;
  stem_active?: boolean;
  stem_present: boolean;
  extracted?: boolean;
  misassigned_to_other_stem?: boolean;
  harmonic_group_detected?: boolean | null;
  individual_instrument_verified?: boolean;
  group_only_verification?: boolean;
  present: boolean;
  status: string;
  confidence: number;
  confidence_basis?: string;
  verification_level: string;
  evidence?: Record<string, unknown>;
  limitation_note?: string;
}

export interface JobStatusResponse {
  job_id: string;
  status: JobLifecycleStatus;
  processing_status: ProcessingStatus;
  validation_status: ValidationStatus;
  validation_passed?: boolean | null;
  technical_validation_passed?: boolean | null;
  stem_separation_passed?: boolean | null;
  source_presence_passed?: boolean | null;
  prompt_fidelity_passed?: boolean | null;
  vocal_compliance_passed?: boolean | null;
  requested_instruments: string[];
  detected_instruments: string[];
  missing_required_instruments: string[];
  instrument_presence_checks: InstrumentPresenceCheck[];
  validation_errors: string[];
  validation_checks?: Record<string, boolean> | null;
  warnings: string[];
  progress: number;
  created_at: string;
  updated_at: string;
  error?: ErrorDetail | null;
  result_urls?: JobResultUrls | null;
  retry_url?: string | null;
}

export interface HealthResponse {
  status: "ok";
  service: string;
  version: string;
}

export interface ReadyResponse {
  ready: boolean;
  checks: Record<string, boolean>;
}

export interface ManifestStemDetail {
  sample_rate: number;
  duration_s: number;
  duration_error_s: number;
  rms_dbfs: number;
  peak_dbfs: number;
  source_role_rms_dbfs?: number;
  is_silent: boolean;
  is_nearly_silent?: boolean;
  requested?: boolean;
  excluded?: boolean;
  status: string;
  extraction_ratio?: number;
  misassigned_to_harmony_ratio?: number;
  corr_with_mix_20_120hz?: number;
  spectral_cosine_20_120hz?: number;
}

export interface MusicManifest {
  schema_version?: string;
  generated_at?: string;
  prompt?: string;
  provider_prompt?: string;
  duration?: {
    requested_s: number;
    actual_s: number;
    max_stem_duration_error_s: number;
    ending_style?: string;
  };
  sample_rate?: number;
  tempo?: {
    requested_bpm?: number | null;
    planned_bpm?: number | null;
    measured_bpm?: number | null;
    verified?: boolean;
  };
  key?: {
    requested?: string | null;
    planned?: string | null;
    measured_estimate?: string | null;
    verified?: boolean;
  };
  stem_names?: string[];
  stem_gains?: Record<string, number>;
  stem_details?: Record<string, ManifestStemDetail>;
  providers?: {
    music_generation?: { provider: string; model: string; seed?: number };
    stem_separation?: { provider: string; model: string };
  };
  loudness?: {
    target_lufs: number;
    integrated_lufs: number;
    true_peak_dbtp: number;
    max_true_peak_dbtp: number;
    clipped_samples: number;
  };
  reconstruction_error?: {
    rmse: number;
    snr_db: number;
    max_abs_error: number;
  };
  music_plan?: {
    mood?: string;
    genre?: string;
    energy?: string;
    musical_style?: string;
    tempo_bpm?: number;
    key?: string;
    sections?: Array<{
      role?: string;
      start_s: number;
      end_s: number;
      mood: string;
      energy?: string;
      instruments?: string[];
    }>;
  };
}

export interface SessionCreationRecord {
  jobId: string;
  prompt: string;
  mood: string;
  durationSeconds: number;
  createdAt: string;
  status: JobLifecycleStatus;
}
