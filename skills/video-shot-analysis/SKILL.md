---
name: video-shot-analysis
description: Reverse-engineer a local reference video into an evidence-backed two-layer shot list and per-shot AI-video prompts. Use when the user asks to analyze video shots, extract a storyboard, identify shot composition/camera/lighting, or create video-generation prompts from a reference clip.
---

# Video Shot Analysis

Use this workflow to analyze a locally available video. The output must always distinguish what is visible in the reference from what is a creative reconstruction recommendation.

## Workflow

1. Run `scripts/analyze_video.py <video> --output <output-folder>` to create a checkpointed `analysis_manifest.json`, frame triplets, and per-shot audio clips.
2. Review the first, middle, and end frame for every shot. Use the corresponding audio clip for dialogue and sound. Treat the detected boundaries as candidates and correct them when a fade, dissolve, or fast camera motion caused a false cut.
3. Enrich every `observation_facts` field with only visible or audible information. State uncertainty in the field's `confidence`.
4. Add `creative_inference` as reproduction advice, never as a claim about the original metadata. Use ranges for estimated focal length and aperture.
5. Generate a Chinese AI-video prompt per shot. It should include: scene and subject, action, composition, camera placement/lens, camera trajectory, light/color, cinematic texture, temporal constraints, and requested aspect ratio/frame rate when known.
6. Run `scripts/render_exports.py <analysis_manifest.json>` to create `storyboard.md` and `ai-video-prompts.md`.

## Resume interrupted extraction

Use the same video and output directory with `--resume` after a failure or interruption:

`scripts/analyze_video.py <video> --output <output-folder> --resume`

The extractor checks the source-file fingerprint, retains completed evidence and all reviewer-provided fields, then retries only incomplete or failed shots. Do not delete or hand-edit `workflow` status fields. Review `workflow.log.jsonl` for per-shot recovery events.

## Output rules

Observation facts include: shot number, timing, duration, shot size, scene/art direction, composition, visible action, observable camera movement/blocking, lighting/color, explicit transition, dialogue/sound.

Creative inference includes: estimated focal length, aperture/depth, camera height/angle, likely rig, and recreation settings. Prefix uncertain descriptions with `推测` or use the structured confidence field.

Do not invent dialogue, sound effects, camera metadata, or off-screen action. If audio is unclear, write `无法可靠辨识`.

## Prompt template

`[场景与美术]，[人物与动作]，[构图与景别]，[摄影机机位、等效焦段、景深]，[明确运镜轨迹]，[光线与色彩]，[风格、画幅、帧率]。`

Use a short negative prompt: `字幕，水印，过曝，过饱和，夸张表演，剧烈抖动，镜头畸变。`
