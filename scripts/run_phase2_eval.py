"""Run all Phase 2 evaluation prompts (10 core styles + 6 edge cases) and print/save results."""

from __future__ import annotations

import json
import sys
from pathlib import Path

if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.planner import MusicPlanner

EVAL_CASES = [
    {"id": "01_cinematic", "prompt": "Create cinematic suspense music that builds towards an exciting ending.", "duration_s": 30.0},
    {"id": "02_lofi", "prompt": "Create lo-fi music with soft drums and relaxing piano.", "duration_s": 30.0},
    {"id": "03_corporate", "prompt": "Generate uplifting corporate background music for a product launch.", "duration_s": 30.0},
    {"id": "04_electronic", "prompt": "Generate energetic electronic music for a product advertisement.", "duration_s": 30.0},
    {"id": "05_acoustic", "prompt": "Generate cheerful acoustic music with a warm feeling.", "duration_s": 30.0},
    {"id": "06_suspense", "prompt": "Create dark tense thriller underscore with deep bass.", "duration_s": 30.0},
    {"id": "07_playful", "prompt": "Create playful bouncy marimba music for an animated explainer.", "duration_s": 20.0},
    {"id": "08_meditation", "prompt": "Create calm piano music for a meditation video.", "duration_s": 45.0},
    {"id": "09_emotional", "prompt": "Create emotional heartfelt piano and strings music.", "duration_s": 30.0},
    {"id": "10_energetic", "prompt": "Generate high-energy driving synth music for a sports highlight.", "duration_s": 30.0},
    {"id": "11_contradictory", "prompt": "Create calm but aggressive electronic background music.", "duration_s": 30.0},
    {"id": "12_non_english", "prompt": "Música relajante con piano suave y guitarra acústica para meditación.", "duration_s": 30.0},
    {"id": "13_vocals_request", "prompt": "Cheerful pop music with singing and choir vocals.", "duration_s": 30.0},
    {"id": "14_copyright_artist", "prompt": "Epic soundtrack like Hans Zimmer and Blinding Lights.", "duration_s": 30.0},
    {"id": "15_missing_tempo_key", "prompt": "Warm ambient background track.", "duration_s": 25.0},
    {"id": "16_user_tempo_key", "prompt": "Energetic electronic track at 128 bpm in D minor.", "duration_s": 30.0},
]


def main() -> int:
    planner = MusicPlanner()
    results = []
    for case in EVAL_CASES:
        plan = planner.create_plan(prompt=case["prompt"], duration_s=case["duration_s"])
        results.append(
            {
                "id": case["id"],
                "original_prompt": case["prompt"],
                "structured_plan": plan.to_compact_json_dict(),
                "provider_prompt": plan.provider_prompt,
                "validation_passed": plan.validation_passed,
                "validation_errors": plan.validation_errors,
                "safety_flags": plan.safety_flags,
                "warnings": plan.warnings,
            }
        )

    out_path = Path("outputs/phase2_eval_report.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Evaluated {len(results)} Phase 2 prompts -> {out_path}")
    for item in results:
        sp = item["structured_plan"]
        print(
            f"[{item['id']}] genre={sp['genre']} mood={sp['mood']} bpm={sp['tempo_bpm']}({sp['tempo_source']}) "
            f"key={sp['key']}({sp['key_source']}) valid={item['validation_passed']} warnings={len(item['warnings'])}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
