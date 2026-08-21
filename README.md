<div align="center">

# 🎬 Video Shot Analyzer

**把参考视频转化为可复核的镜头证据、双层分镜表与逐镜头 AI 视频提示词。**

<p>
  <img src="https://img.shields.io/badge/Codex-Plugin-0A7BDE?style=flat-square" alt="Codex Plugin" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/FFmpeg-required-007808?style=flat-square" alt="FFmpeg required" />
  <img src="https://img.shields.io/badge/License-MIT-2EA44F?style=flat-square" alt="MIT License" />
</p>

[快速开始](#快速开始) · [工作流程](#工作流程) · [输出结构](#输出结构) · [准确性与隐私](#准确性与隐私) · [路线图](#路线图)

</div>

---

## 它解决什么问题

制作 AI 视频时，参考片往往只有成片，没有镜头表、摄影参数或提示词。本插件先提取可以复核的视觉与音频证据，再把每个镜头整理为：

1. **观察事实**：可从画面或音频直接验证的内容，例如时间码、景别、人物动作、构图、光色、台词和明确转场。
2. **创作推断**：用于复刻的建议，例如焦段范围、景深、机位、运镜器材和生成参数；这些内容始终是推测，不会被表述为原片元数据。
3. **AI 视频提示词**：以两层信息为依据，生成可编辑的中文逐镜头 Prompt 与负面提示词。

## 当前能力

| 能力 | 当前状态 | 说明 |
|---|---|---|
| 视频元数据读取 | 已实现 | 时长、分辨率、帧率、音轨存在与否。 |
| 硬切候选检测 | 已实现 | 基于 FFmpeg 的场景变化检测；结果需对淡入淡出、叠化和强运镜复核。 |
| 每镜头证据提取 | 已实现 | 输出首帧、中帧、尾帧；可选输出每镜头 WAV 音频。 |
| 双层镜头 JSON | 已实现 | 统一的 `analysis_manifest.json`，包含置信度字段。 |
| Markdown 导出 | 已实现 | 生成分镜表与逐镜头 AI 视频提示词文件。 |
| Codex 审阅工作流 | 已实现 | 插件 skill 指导 AI 或人工依据证据补全结构化字段。 |
| 自动语音转写 | 计划中 | 将接入 Whisper / faster-whisper。 |
| 专业镜头语义识别 | 计划中 | 将接入 PySceneDetect、FilmOps 或视觉模型。 |

## 工作流程

```mermaid
flowchart LR
    A[参考视频] --> B[FFprobe 元数据]
    A --> C[FFmpeg 切镜候选]
    C --> D[每镜头首/中/尾帧]
    A --> E[每镜头音频切片]
    B --> F[analysis_manifest.json]
    D --> F
    E --> F
    F --> G[观察事实：可验证]
    G --> H[创作推断：复刻建议]
    H --> I[逐镜头 AI 视频提示词]
    I --> J[storyboard.md / ai-video-prompts.md]
```

## 快速开始

### 1. 准备环境

- Python 3.10 或更高版本。
- FFmpeg 与 FFprobe 已加入系统 `PATH`。

本 MVP 的核心脚本仅依赖 Python 标准库与 FFmpeg；不需要 API Key，也不会自动上传视频。

### 2. 提取镜头证据

在仓库根目录运行：

```powershell
python scripts/analyze_video.py "<视频文件路径>" --output "<分析输出目录>"
```

例如，若不需要单独导出每镜头音频：

```powershell
python scripts/analyze_video.py "<视频文件路径>" --output "<分析输出目录>" --no-audio-clips
```

### 3. 审阅并补全分析

打开输出目录中的 `AI_REVIEW_BRIEF.md`、证据帧、音频切片和 `analysis_manifest.json`。

- 在 `observation_facts` 填写可见、可听、可验证的信息。
- 在 `creative_inference` 填写复刻建议与 `high` / `medium` / `low` 置信度。
- 在 `ai_video_prompt` 填写逐镜头通用中文 Prompt、负面提示词及可选平台版本。

在 Codex 中使用本插件时，`skills/video-shot-analysis/SKILL.md` 提供相同的审阅规则。

### 4. 导出可读分镜表与提示词

```powershell
python scripts/render_exports.py "<分析输出目录>\analysis_manifest.json"
```

### 中断后恢复

发生中断、FFmpeg 失败或需要稍后继续时，使用**相同的视频路径与输出目录**运行：

```powershell
python scripts/analyze_video.py "<视频文件路径>" --output "<分析输出目录>" --resume
```

`--resume` 会验证源视频的路径、大小和修改时间；只补做缺失或失败镜头的证据文件，不会覆盖已完成镜头、人工填写内容或后续 AI 回填结果。任务状态保存在 `analysis_manifest.json`，过程事件写入 `workflow.log.jsonl`。

## 命令参数

### `analyze_video.py`

| 参数 | 默认值 | 说明 |
|---|---:|---|
| `video` | 必填 | 输入视频路径。 |
| `--output`, `-o` | `shot-analysis-output` | 分析结果目录。 |
| `--scene-threshold` | `0.12` | 场景变化灵敏度；较小值会产生更多切镜候选。 |
| `--min-shot-duration` | `0.8` | 小于该秒数的相邻候选会被合并。 |
| `--no-audio-clips` | 关闭 | 跳过每镜头 WAV 音频切片。 |
| `--resume` | 关闭 | 从已有 Manifest 恢复；保留已完成镜头与全部审阅字段。 |

### `render_exports.py`

| 参数 | 默认值 | 说明 |
|---|---|---|
| `manifest` | 必填 | 已补全的 `analysis_manifest.json` 路径。 |
| `--output`, `-o` | Manifest 所在目录 | Markdown 导出目录。 |

## 输出结构

```text
<分析输出目录>/
├─ analysis_manifest.json       # 可编辑的双层镜头数据
├─ AI_REVIEW_BRIEF.md           # AI / 人工审阅说明
├─ workflow.log.jsonl            # 可追加的镜头级恢复事件日志
├─ storyboard.md                # 观察事实分镜表（导出后生成）
├─ ai-video-prompts.md          # 逐镜头提示词（导出后生成）
└─ evidence/
   ├─ frames/
   │  ├─ shot_001_start.jpg
   │  ├─ shot_001_middle.jpg
   │  └─ shot_001_end.jpg
   └─ audio/
      └─ shot_001.wav
```

### 观察事实层

| 字段 | 内容 |
|---|---|
| 时间与时长 | 镜号、起止时间码、时长。 |
| 视觉内容 | 景别、场景/美术、构图、人物动作。 |
| 影像语言 | 可直接观察到的运镜/调度、光线/色彩、明确转场。 |
| 声音 | 台词、环境声、动作音、音乐；不清晰时明确标为无法可靠辨识。 |

### 创作推断层

| 字段 | 内容 |
|---|---|
| 摄影建议 | 推测焦段、光圈/景深、机位高度/角度、可能的运镜器材。 |
| 生成建议 | 帧率、快门感、对焦策略、胶片颗粒、画幅和提示词约束。 |
| 置信度 | `high`、`medium` 或 `low`，便于人工优先复核不确定项。 |

## 准确性与隐私

### 准确性边界

- 切镜结果是候选边界，不保证自动识别所有叠化、淡入淡出、闪白或复杂特效转场。
- 焦段、光圈、机型、ISO 和运镜器材无法从普通成片中可靠读取，只能作为复刻推断。
- 不清晰的台词、音效和画外动作必须标为无法可靠辨识，不能补写或编造。

### 隐私保护

- 核心脚本只在本地调用 FFmpeg / FFprobe，不自动上传视频、音频或抽帧。
- `.gitignore` 默认排除原始视频、音频切片、证据帧、分析结果、`.env` 和证书/密钥文件。
- 发布到 GitHub 前仍建议执行一次本地密钥扫描，并确认没有把测试素材加入暂存区。

## 仓库结构

```text
.
├─ .codex-plugin/plugin.json    # Codex 插件清单
├─ skills/                      # Codex 工作流说明
├─ scripts/                     # 本地分析与导出脚本
├─ assets/                      # 统一 JSON Schema
├─ README.md
├─ CHANGELOG.md
├─ LICENSE
└─ .gitignore
```

## 路线图

- [ ] 接入 Whisper / faster-whisper，实现台词转写与时间对齐。
- [ ] 接入 PySceneDetect，提高复杂转场的识别质量。
- [ ] 接入 FilmOps / 视觉模型，自动补全景别、构图、机位、光色与运镜。
- [ ] 支持 Sora、Runway、Veo、可灵等平台的独立 Prompt 格式化器。
- [ ] 增加可编辑网页界面、镜头合并/拆分及 CSV 导出。

## 贡献

欢迎提交 Issue 和 Pull Request。请勿提交原视频、抽帧、音频切片、密钥或其他含有个人信息的测试资料。

## 开源协议

本项目采用 [MIT License](LICENSE)。详见 [CHANGELOG.md](CHANGELOG.md)。
