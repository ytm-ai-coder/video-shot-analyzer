#!/usr/bin/env python3
"""Extract resumable, evidence-backed video shot-analysis manifests.

Only deterministic media processing happens here.  Semantic analysis stays in
the manifest for Codex, a vision model, or a human reviewer to enrich later.
Every completed shot is checkpointed atomically, so ``--resume`` never resets
the reviewer-provided fields.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCHEMA_VERSION = "1.1.0"
MANIFEST_NAME = "analysis_manifest.json"
LOG_NAME = "workflow.log.jsonl"


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def run(command: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(command, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as exc:
        message = exc.stderr.strip() if exc.stderr else str(exc)
        raise RuntimeError(f"Command failed: {' '.join(command)}\n{message}") from exc


def ensure_binary(name: str) -> None:
    if not shutil.which(name):
        raise RuntimeError(f"{name} was not found on PATH. Install FFmpeg and try again.")


def atomic_write_json(path: Path, value: dict[str, Any]) -> None:
    """Write a checkpoint without leaving a partially written manifest."""
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)


def emit(log_path: Path, event: str, **fields: Any) -> None:
    record = {"at": now_utc(), "event": event, **fields}
    with log_path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(json.dumps(record, ensure_ascii=False), flush=True)


def file_ready(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def source_fingerprint(video: Path) -> dict[str, Any]:
    metadata = video.stat()
    return {
        "resolved_path": str(video),
        "size_bytes": metadata.st_size,
        "mtime_ns": metadata.st_mtime_ns,
    }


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
        try:
            cuts.append(round(float(line.split(marker, 1)[1].split()[0]), 3))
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
    destination.parent.mkdir(parents=True, exist_ok=True)
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{time_s:.3f}",
        "-i", str(video), "-frames:v", "1", "-vf", "scale=1280:-2:force_original_aspect_ratio=decrease",
        str(destination),
    ])


def make_audio(video: Path, start_s: float, duration_s: float, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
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


def relative_asset(output: Path, relative: str) -> Path:
    destination = (output / relative).resolve()
    try:
        destination.relative_to(output)
    except ValueError as exc:
        raise RuntimeError(f"Unsafe evidence path outside output directory: {relative}") from exc
    return destination


def shot_is_complete(shot: dict[str, Any], output: Path, extract_audio: bool) -> bool:
    evidence = shot.get("evidence", {})
    frames = evidence.get("frames", {})
    if set(frames) != {"start", "middle", "end"}:
        return False
    if not all(file_ready(relative_asset(output, item)) for item in frames.values()):
        return False
    if extract_audio and evidence.get("audio"):
        return file_ready(relative_asset(output, evidence["audio"]))
    return not extract_audio or "audio" not in evidence


def refresh_progress(manifest: dict[str, Any], output: Path) -> None:
    settings = manifest["analysis_settings"]
    extract_audio = bool(settings.get("extract_audio", False))
    completed = 0
    failed = 0
    for shot in manifest["shots"]:
        workflow = shot.setdefault("workflow", {})
        if shot_is_complete(shot, output, extract_audio):
            workflow["evidence_status"] = "completed"
            completed += 1
        elif workflow.get("evidence_status") == "failed":
            failed += 1
        elif workflow.get("evidence_status") == "running":
            continue
        else:
            workflow["evidence_status"] = "pending"
    workflow = manifest.setdefault("workflow", {})
    workflow["progress"] = {
        "total_shots": len(manifest["shots"]),
        "completed_shots": completed,
        "failed_shots": failed,
    }
    workflow["updated_at"] = now_utc()


def planned_shot(index: int, start: float, end: float, output: Path, extract_audio: bool) -> dict[str, Any]:
    duration = round(end - start, 3)
    safe_end = max(start, end - min(0.04, duration / 3))
    samples = {"start": start, "middle": round((start + end) / 2, 3), "end": safe_end}
    frames = {
        label: str((Path("evidence") / "frames" / f"shot_{index:03d}_{label}.jpg").as_posix())
        for label in samples
    }
    evidence: dict[str, Any] = {"frame_times_s": samples, "frames": frames}
    if extract_audio:
        evidence["audio"] = str((Path("evidence") / "audio" / f"shot_{index:03d}.wav").as_posix())
    return {
        "shot_id": index,
        "start_s": start,
        "end_s": end,
        "duration_s": duration,
        "transition_in": "片头" if index == 1 else "硬切候选（需复核）",
        "evidence": evidence,
        "observation_facts": blank_observation(),
        "creative_inference": blank_inference(),
        "ai_video_prompt": blank_prompt(),
        "workflow": {"evidence_status": "pending", "last_error": None, "updated_at": now_utc()},
    }


def new_manifest(video: Path, media: dict[str, Any], boundaries: list[float], output: Path, settings: dict[str, Any]) -> dict[str, Any]:
    created_at = now_utc()
    return {
        "schema_version": SCHEMA_VERSION,
        "purpose": "Evidence-backed two-layer shot analysis",
        "source": {"path": str(video), "fingerprint": source_fingerprint(video), **media},
        "analysis_settings": settings,
        "workflow": {
            "status": "running",
            "stage": "evidence_extraction",
            "created_at": created_at,
            "updated_at": created_at,
            "run_count": 1,
            "last_error": None,
            "progress": {"total_shots": len(boundaries) - 1, "completed_shots": 0, "failed_shots": 0},
        },
        "shots": [
            planned_shot(index, start, end, output, bool(settings["extract_audio"]))
            for index, (start, end) in enumerate(zip(boundaries, boundaries[1:]), start=1)
        ],
    }


def migrate_for_resume(manifest: dict[str, Any], video: Path, output: Path) -> dict[str, Any]:
    source = manifest.setdefault("source", {})
    original_path = source.get("path")
    if original_path and Path(original_path).expanduser().resolve() != video:
        raise RuntimeError("--resume input video does not match the manifest source. Use the original video or a new output directory.")
    current_fingerprint = source_fingerprint(video)
    stored_fingerprint = source.get("fingerprint")
    if stored_fingerprint and stored_fingerprint != current_fingerprint:
        raise RuntimeError("The source video changed since this workflow started. Use a new output directory to avoid mixing evidence.")
    source["path"] = str(video)
    source["fingerprint"] = current_fingerprint
    settings = manifest.setdefault("analysis_settings", {})
    if "extract_audio" not in settings:
        settings["extract_audio"] = any("audio" in shot.get("evidence", {}) for shot in manifest.get("shots", []))
    workflow = manifest.setdefault("workflow", {})
    workflow.setdefault("created_at", now_utc())
    workflow["run_count"] = int(workflow.get("run_count", 0)) + 1
    workflow["status"] = "running"
    workflow["stage"] = "evidence_extraction"
    workflow["last_error"] = None
    for shot in manifest.get("shots", []):
        shot.setdefault("observation_facts", blank_observation())
        shot.setdefault("creative_inference", blank_inference())
        shot.setdefault("ai_video_prompt", blank_prompt())
        shot.setdefault("workflow", {"evidence_status": "pending", "last_error": None, "updated_at": now_utc()})
    manifest["schema_version"] = SCHEMA_VERSION
    refresh_progress(manifest, output)
    return manifest


def write_review_brief_if_missing(output: Path) -> None:
    brief = output / "AI_REVIEW_BRIEF.md"
    if brief.exists():
        return
    brief.write_text(
        "# AI 审阅任务\n\n"
        "请逐镜审阅 `evidence/frames` 的首、中、尾帧和可用音频，补全 `analysis_manifest.json`。\n\n"
        "- `observation_facts` 只能写可见/可听事实，并填写 high / medium / low 置信度。\n"
        "- `creative_inference` 是复刻建议，必须使用推测性表述，不得伪称原片元数据。\n"
        "- `ai_video_prompt.generic_zh` 要涵盖场景、人物动作、构图、机位/镜头、运镜、光色和风格。\n"
        "- 若台词或音效无法可靠辨识，写“无法可靠辨识”，不要编造。\n"
        "- 若任务中断，请使用相同的视频和输出目录加 `--resume` 继续；已完成镜头和人工回填内容会被保留。\n",
        encoding="utf-8",
    )


def process_shot(manifest: dict[str, Any], shot: dict[str, Any], video: Path, output: Path, manifest_path: Path, log_path: Path) -> str:
    settings = manifest["analysis_settings"]
    extract_audio = bool(settings["extract_audio"])
    shot_id = shot["shot_id"]
    workflow = shot.setdefault("workflow", {})
    if shot_is_complete(shot, output, extract_audio):
        workflow["evidence_status"] = "completed"
        workflow["updated_at"] = now_utc()
        refresh_progress(manifest, output)
        atomic_write_json(manifest_path, manifest)
        emit(log_path, "shot_skipped", shot_id=shot_id, reason="evidence_already_complete", **manifest["workflow"]["progress"])
        return "skipped"

    workflow.update({"evidence_status": "running", "last_error": None, "updated_at": now_utc()})
    refresh_progress(manifest, output)
    atomic_write_json(manifest_path, manifest)
    emit(log_path, "shot_started", shot_id=shot_id, **manifest["workflow"]["progress"])
    try:
        evidence = shot["evidence"]
        for label, time_s in evidence["frame_times_s"].items():
            frame = relative_asset(output, evidence["frames"][label])
            if file_ready(frame):
                emit(log_path, "asset_skipped", shot_id=shot_id, asset=f"frame:{label}")
            else:
                make_frame(video, float(time_s), frame)
                emit(log_path, "asset_completed", shot_id=shot_id, asset=f"frame:{label}")
        if extract_audio and evidence.get("audio"):
            audio = relative_asset(output, evidence["audio"])
            if file_ready(audio):
                emit(log_path, "asset_skipped", shot_id=shot_id, asset="audio")
            else:
                make_audio(video, float(shot["start_s"]), float(shot["duration_s"]), audio)
                emit(log_path, "asset_completed", shot_id=shot_id, asset="audio")
        if not shot_is_complete(shot, output, extract_audio):
            raise RuntimeError("Evidence extraction completed without all expected assets.")
        workflow.update({"evidence_status": "completed", "last_error": None, "updated_at": now_utc()})
        result = "completed"
    except (OSError, RuntimeError) as exc:
        workflow.update({"evidence_status": "failed", "last_error": str(exc), "updated_at": now_utc()})
        emit(log_path, "shot_failed", shot_id=shot_id, error=str(exc))
        result = "failed"
    refresh_progress(manifest, output)
    atomic_write_json(manifest_path, manifest)
    emit(log_path, f"shot_{result}", shot_id=shot_id, **manifest["workflow"]["progress"])
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract resumable evidence for two-layer video shot analysis.")
    parser.add_argument("video", type=Path, help="Input video file; must match the existing manifest when using --resume")
    parser.add_argument("--output", "-o", type=Path, default=Path("shot-analysis-output"), help="Analysis output directory")
    parser.add_argument("--scene-threshold", type=float, default=0.12, help="FFmpeg scene-cut threshold for a new workflow")
    parser.add_argument("--min-shot-duration", type=float, default=0.8, help="Merge new cut candidates closer than this")
    parser.add_argument("--no-audio-clips", action="store_true", default=None, help="Skip audio clips for a new workflow")
    parser.add_argument("--resume", action="store_true", help="Resume an existing manifest without overwriting completed shots or reviewer fields")
    args = parser.parse_args()

    ensure_binary("ffmpeg")
    ensure_binary("ffprobe")
    video = args.video.expanduser().resolve()
    if not video.is_file():
        raise RuntimeError(f"Video not found: {video}")
    if args.min_shot_duration <= 0:
        raise RuntimeError("--min-shot-duration must be greater than zero")

    output = args.output.expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / MANIFEST_NAME
    log_path = output / LOG_NAME
    if args.resume:
        if not manifest_path.is_file():
            raise RuntimeError(f"Cannot resume because no manifest exists: {manifest_path}")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Manifest is not valid JSON: {manifest_path}") from exc
        manifest = migrate_for_resume(manifest, video, output)
        atomic_write_json(manifest_path, manifest)
        emit(log_path, "run_resumed", output=str(output), **manifest["workflow"]["progress"])
    else:
        if manifest_path.exists():
            raise RuntimeError(f"Manifest already exists: {manifest_path}. Use --resume to continue without overwriting it.")
        media = probe(video)
        settings = {
            "scene_threshold": args.scene_threshold,
            "min_shot_duration_s": args.min_shot_duration,
            "extract_audio": bool(media["has_audio"] and not args.no_audio_clips),
            "important_note": "Cut boundaries are candidates. Verify fades, dissolves, and shots with heavy camera motion.",
        }
        boundaries = valid_boundaries(media["duration_s"], detect_cuts(video, args.scene_threshold), args.min_shot_duration)
        manifest = new_manifest(video, media, boundaries, output, settings)
        atomic_write_json(manifest_path, manifest)
        emit(log_path, "run_started", output=str(output), **manifest["workflow"]["progress"])

    write_review_brief_if_missing(output)
    failures = 0
    for shot in manifest["shots"]:
        if process_shot(manifest, shot, video, output, manifest_path, log_path) == "failed":
            failures += 1

    refresh_progress(manifest, output)
    manifest["workflow"]["status"] = "failed" if failures else "completed"
    manifest["workflow"]["stage"] = "evidence_extraction"
    manifest["workflow"]["last_error"] = "One or more shots failed; use --resume to retry." if failures else None
    atomic_write_json(manifest_path, manifest)
    event = "run_failed" if failures else "run_completed"
    emit(log_path, event, output=str(output), failures=failures, **manifest["workflow"]["progress"])
    return 2 if failures else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as exc:
        print(json.dumps({"event": "run_error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(2)
