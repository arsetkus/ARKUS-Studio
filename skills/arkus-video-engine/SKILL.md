---
name: arkus-video-engine
description: Author, validate, render, and check local ARKUS videos from storyboard JSON. Use for ARKUS templates, preview renders, MP4 exports, and repeatable AI-agent workflows.
---

# ARKUS Video Engine

Open the workspace `README.md`, then inspect `engine/project.schema.json` and the closest template in `demos/`. Work locally and use asset paths relative to `assets/`. Use licensed assets. Label simulated news, data, or gameplay in the video itself.

1. Translate the prompt into scene durations, frame rate, resolution, and on-screen text. Choose a template with `python arkus_video.py templates`.
2. Place permitted local assets in `assets/`. Keep narration cues within the scene.
3. Save storyboard JSON and run `python arkus_video.py validate projects/storyboard.json`. Read the JSON error location and revise if validation fails.
4. Use `python arkus_video.py preview projects/storyboard.json -o output/preview.mp4` for a lower-resolution review. Extract frames at shot changes and captions, inspect them, and compare audio and video durations with FFprobe.
5. Render with `python arkus_video.py render projects/storyboard.json -o output/final.mp4`. Confirm the actual frame count, streams, and resolution. Report the chosen backend and encoder.

Exit code `0` indicates success, `2` invalid input, `3` a tool/render failure, and `130` interruption. Read progress NDJSON on stderr and final result JSON on stdout.
