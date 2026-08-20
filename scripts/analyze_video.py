#!/usr/bin/env python3
"""Create an evidence manifest for a video shot-analysis task.

The script deliberately separates deterministic extraction (timecodes, cut
candidates, frames, audio clips) from creative interpretation performed by a
vision-capable model or a human reviewer.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any


@dataclass
class Shot:
    shot_id: int
    start_s: float
    end_s: float
    duration_s: float
    transition_in: str
    evidence: dict[str, Any]
    observation_facts: dict[str, Any]
    creative_inference: dict[str, Any]
    ai_video_prompt: dict[str, Any]


def run(command: list[str], *, text: bool = True) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(command, check=True, capture_output=True, text=text)
    except subprocess.CalledProcessError as exc:
        message = exc.stderr.strip() if exc.stderr else str(exc)
        raise RuntimeError(f"Command failed: {' '.join(command)}\n{message}") from exc


def ensure_binary(name: str) -> None:
    if not shutil.which(name):
        raise RuntimeError(f"{name} was not found on PATH. Install FFmpeg and try again.")


def probe(video: Path) -> dict[str, Any]:
    raw = run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration:stream=index,codec_type,codec_name,width,height,r_frame_rate",
        "-of", "json", str(video),
    ])
    data = json.loads(raw.stdout)
    streams = data.get("streams", [])
    video_stream = next((item for item in streams if item.get("codec_type") == "video"), {})
    audio_stream = next((item for item in streams if item.get("codec_type") == "audio"), None)
    return {
        "duration_s": round(float(data["format"]["duration"]), 3),
        "video": video_stream,
        "has_audio": audio_stream is not None,
        "audio": audio_stream,
    }


def detect_cuts(video: Path, threshold: float) -> list[float]:
    # showinfo prints pts_time only for selected frames. This detects hard cuts
    # reliably; fades and dissolves remain review candidates, not false facts.
    filter_graph = f"select='gt(scene,{threshold})',showinfo"
    process = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(video), "-vf", filter_graph, "-an", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    if process.returncode != 0:
        raise RuntimeError(process.stderr.strip())
    cuts: list[float] = []
    for line in process.stderr.splitlines():
        marker = "pts_time:"
        if marker not in line:
            continue
        value = line.split(marker, 1)[1].split()[0]
        try:
            cuts.append(round(float(value), 3))
        except ValueError:
            continue
    return sorted(set(cuts))


def valid_boundaries(duration: float, candidates: list[float], minimum: float) -> list[float]:
    values = [0.0]
    for point in candidates:
        if point - values[-1] >= minimum and duration - point >= 0.08:
            values.append(point)
    if duration - values[-1] < minimum and len(values) > 1:
        values[-1] = duration
    elif values[-1] != duration:
        values.append(duration)
    return values


def make_frame(video: Path, time_s: float, destination: Path) -> None:
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{time_s:.3f}",
        "-i", str(video), "-frames:v", "1", "-vf", "scale=1280:-2:force_original_aspect_ratio=decrease",
        str(destination),
    ])


def make_audio(video: Path, start_s: float, duration_s: float, destination: Path) -> None:
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{start_s:.3f}",
        "-t", f"{duration_s:.3f}", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000",
        "-c:a", "pcm_s16le", str(destination),
    ])


def blank_observation() -> dict[str, Any]:
    return {
        "shot_size": {"value": "待确认", "confidence": "low"},
        "scene_art": {"value": "待视觉分析", "confidence": "low"},
        "composition": {"value": "待视觉分析", "confidence": "low"},
        "subjects_actions": {"value": "待视觉分析", "confidence": "low"},
        "camera_movement_blocking": {"value": "待连续帧分析", "confidence": "low"},
        "lighting_color": {"value": "待视觉分析", "confidence": "low"},
        "dialogue_sound": {"value": "待音频转写", "confidence": "low"},
    }


def blank_inference() -> dict[str, Any]:
    return {
        "estimated_focal_length": {"value": "待推断", "confidence": "low"},
        "estimated_aperture_depth": {"value": "待推断", "confidence": "low"},
        "camera_height_angle": {"value": "待推断", "confidence": "low"},
        "suggested_camera_rig": {"value": "待推断", "confidence": "low"},
        "recreation_parameters": {"value": "待推断", "confidence": "low"},
    }


def blank_prompt() -> dict[str, Any]:
    return {
        "generic_zh": "待根据已确认的观察事实和创作推断生成。",
        "negative_zh": "字幕，水印，过曝，过饱和，夸张表演，剧烈抖动。",
        "targets": {"sora": "", "runway": "", "veo": "", "kling": ""},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract evidence for two-layer video shot analysis.")
    parser.add_argument("video", type=Path, help="Input video file")
    parser.add_argument("--output", "-o", type=Path, default=Path("shot-analysis-output"))
    parser.add_argument("--scene-threshold", type=float, default=0.12, help="FFmpeg scene-cut threshold")
    parser.add_argument("--min-shot-duration", type=float, default=0.8, help="Merge cut candidates closer than this")
    parser.add_argument("--no-audio-clips", action="store_true", help="Skip per-shot WAV extraction")
    args = parser.parse_args()

    ensure_binary("ffmpeg")
    ensure_binary("ffprobe")
    video = args.video.expanduser().resolve()
    if not video.is_file():
        raise RuntimeError(f"Video not found: {video}")
    if args.min_shot_duration <= 0:
        raise RuntimeError("--min-shot-duration must be greater than zero")

    output = args.output.expanduser().resolve()
    frames_dir = output / "evidence" / "frames"
    audio_dir = output / "evidence" / "audio"
    frames_dir.mkdir(parents=True, exist_ok=True)
    if not args.no_audio_clips:
        audio_dir.mkdir(parents=True, exist_ok=True)

    media = probe(video)
    boundaries = valid_boundaries(
        media["duration_s"], detect_cuts(video, args.scene_threshold), args.min_shot_duration
    )
    shots: list[Shot] = []
    for index, (start, end) in enumerate(zip(boundaries, boundaries[1:]), start=1):
        duration = round(end - start, 3)
        safe_end = max(start, end - min(0.04, duration / 3))
        samples = {"start": start, "middle": round((start + end) / 2, 3), "end": safe_end}
        frame_paths: dict[str, str] = {}
        for label, time_s in samples.items():
            frame = frames_dir / f"shot_{index:03d}_{label}.jpg"
            make_frame(video, time_s, frame)
            frame_paths[label] = str(frame.relative_to(output)).replace("\\", "/")
        evidence: dict[str, Any] = {"frame_times_s": samples, "frames": frame_paths}
        if media["has_audio"] and not args.no_audio_clips:
            audio = audio_dir / f"shot_{index:03d}.wav"
            make_audio(video, start, duration, audio)
            evidence["audio"] = str(audio.relative_to(output)).replace("\\", "/")
        shots.append(Shot(
            shot_id=index,
            start_s=start,
            end_s=end,
            duration_s=duration,
            transition_in="片头" if index == 1 else "硬切候选（需复核）",
            evidence=evidence,
            observation_facts=blank_observation(),
            creative_inference=blank_inference(),
            ai_video_prompt=blank_prompt(),
        ))

    manifest = {
        "schema_version": "1.0.0",
        "purpose": "Evidence-backed two-layer shot analysis",
        "source": {"path": str(video), **media},
        "analysis_settings": {
            "scene_threshold": args.scene_threshold,
            "min_shot_duration_s": args.min_shot_duration,
            "important_note": "Cut boundaries are candidates. Verify fades, dissolves, and shots with heavy camera motion.",
        },
        "shots": [asdict(shot) for shot in shots],
    }
    manifest_path = output / "analysis_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    review_brief = output / "AI_REVIEW_BRIEF.md"
    review_brief.write_text(
        "# AI 审阅任务\n\n"
        "请逐镜审阅 `evidence/frames` 的首、中、尾帧和可用音频，补全 `analysis_manifest.json`。\n\n"
        "- `observation_facts` 只能写可见/可听事实，并填写 high / medium / low 置信度。\n"
        "- `creative_inference` 是复刻建议，必须使用推测性表述，不得伪称原片元数据。\n"
        "- `ai_video_prompt.generic_zh` 要涵盖场景、人物动作、构图、机位/镜头、运镜、光色和风格。\n"
        "- 若台词或音效无法可靠辨识，写“无法可靠辨识”，不要编造。\n",
        encoding="utf-8",
    )
    print(json.dumps({"shots": len(shots), "manifest": str(manifest_path), "output": str(output)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(2)
