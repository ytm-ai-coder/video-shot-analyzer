# Changelog

All notable changes to this project are documented in this file.

## Unreleased

### Added

- Manifest 原子检查点、镜头级证据状态和 `workflow.log.jsonl` 事件日志。
- `--resume`：保留已完成镜头与审阅字段，仅重试不完整或失败的证据提取。
- 源视频指纹校验，防止恢复时混用不同视频。

## 0.1.0 — 2026-08-21

### Added

- FFprobe metadata extraction for local reference videos.
- FFmpeg hard-cut candidate detection and minimum-duration merging.
- Per-shot start, middle, and end evidence-frame extraction.
- Optional per-shot 16 kHz mono WAV audio extraction.
- Two-layer `analysis_manifest.json` for observation facts and creative inference.
- Markdown exports for shot tables and per-shot Chinese AI-video prompts.
- Codex skill instructions for evidence-backed analysis.
- Privacy-focused `.gitignore`, MIT license, and publication documentation.

### Known limitations

- Shot-boundary candidates require review for fades, dissolves, flash frames, and heavy camera motion.
- The MVP does not yet include automatic speech transcription or vision-model enrichment.
- Camera metadata and photography parameters are reconstruction suggestions, not recovered source metadata.
