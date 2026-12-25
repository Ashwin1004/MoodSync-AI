# Disclosed Sources, Models, APIs & Commercial Licensing

| Component | Provider / Author | License / Terms | Commercial Use | Notes |
|---|---|---|---|---|
| **ElevenLabs Music API** (`POST /v1/music`, `music_v1`) | ElevenLabs | ElevenLabs Service-Specific & Music Terms (`https://elevenlabs.io/service-specific-terms`) | Yes (paid plans: Starter, Creator, Pro, Scale, Enterprise; Free plan is non-commercial) | `force_instrumental=true` guarantees instrumental-only output. |
| **Deezer Spleeter** (`spleeter:4stems`, v2.4.2) | Deezer SA | MIT License (`https://github.com/deezer/spleeter/blob/master/LICENSE`) | Yes | Both source code and pre-trained U-Net weights are released under the MIT License. |
| **ElevenLabs Stem Separation API** (`six_stems_v1`, optional) | ElevenLabs | ElevenLabs Service-Specific Terms (`https://elevenlabs.io/service-specific-terms`) | Yes (paid plans) | Optional hosted stem separator selectable via `SEPARATION_PROVIDER=elevenlabs`. |
| **Meta Demucs** (`htdemucs`, **NOT USED**) | Meta / Facebook Research | Code: MIT; Weights: Research-only (`https://github.com/facebookresearch/demucs/issues/327`) | **No** (excluded) | Evaluated in Phase 0 and excluded from the default commercial path because pre-trained weights rely on MUSDB18-HQ (CC BY-NC-SA). |
| **FFmpeg** | FFmpeg Project | LGPL/GPL CLI tool | Yes (external media transcoding binary) | Used for WAV/MP3 transcoding and resampling. |
| **librosa / scipy / numpy / pyloudnorm / soundfile / pydantic / httpx** | Open-source Python ecosystem | ISC / BSD / MIT | Yes | Audio DSP, ITU-R BS.1770 loudness metering, HTTP client, validation. |
