#!/usr/bin/env python3
"""Render editable Markdown and per-shot prompt files from an enriched manifest."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def tc(seconds: float) -> str:
    milliseconds = round((seconds % 1) * 1000)
    total = int(seconds)
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{milliseconds:03d}"


def field(data: dict[str, Any], key: str) -> str:
    value = data.get(key, {})
    if isinstance(value, dict):
        return str(value.get("value", "—"))
    return str(value or "—")


def escape(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", "<br>")


def main() -> int:
    parser = argparse.ArgumentParser(description="Render storyboard and prompt exports.")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output", "-o", type=Path, default=None)
    args = parser.parse_args()
    manifest_path = args.manifest.resolve()
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    output = (args.output or manifest_path.parent).resolve()
    output.mkdir(parents=True, exist_ok=True)

    lines = [
        "# 视频分镜拆解", "",
        "## 观察事实", "",
        "| 镜号 | 时间码 | 时长(s) | 景别 | 场景 / 美术 | 画面内容 / 构图 | 人物动作 | 运镜 / 镜头调度 | 光线 / 色彩 | 画面包装 / 转场 | 台词 / 音效 |",
        "|---:|---|---:|---|---|---|---|---|---|---|---|",
    ]
    prompts = ["# 按镜头 AI 视频提示词", ""]
    for shot in data["shots"]:
        facts = shot["observation_facts"]
        timecode = f"{tc(shot['start_s'])}–{tc(shot['end_s'])}"
        row = [
            str(shot["shot_id"]), timecode, f"{shot['duration_s']:.3f}",
            field(facts, "shot_size"), field(facts, "scene_art"), field(facts, "composition"),
            field(facts, "subjects_actions"), field(facts, "camera_movement_blocking"),
            field(facts, "lighting_color"), shot.get("transition_in", "—"), field(facts, "dialogue_sound"),
        ]
        lines.append("| " + " | ".join(escape(value) for value in row) + " |")
        inference = shot["creative_inference"]
        prompt = shot["ai_video_prompt"]
        prompts.extend([
            f"## 镜头 {shot['shot_id']}｜{timecode}", "",
            "**复刻推断**：" + "；".join([
                field(inference, "estimated_focal_length"), field(inference, "estimated_aperture_depth"),
                field(inference, "camera_height_angle"), field(inference, "suggested_camera_rig"),
                field(inference, "recreation_parameters"),
            ]), "",
            "**通用中文 Prompt**：", "", prompt.get("generic_zh", ""), "",
            "**负面提示词**：", "", prompt.get("negative_zh", ""), "",
        ])
    (output / "storyboard.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (output / "ai-video-prompts.md").write_text("\n".join(prompts) + "\n", encoding="utf-8")
    print(json.dumps({"storyboard": str(output / 'storyboard.md'), "prompts": str(output / 'ai-video-prompts.md')}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
