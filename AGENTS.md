# ARKUS Video Engine

- Run `python arkus_video.py validate project.json` before rendering. The CLI returns JSON on stdout and progress events on stderr.
- Use `engine/project.schema.json` and the authored `demos/*.json` as the source of truth for storyboard fields. Use paths relative to `assets/`.
- Keep work and generated media in this project. Keep the control panel on IPv4 loopback. Treat a requested render as authorization to write local output only.
- Run `python demos/verify.py` after regenerating the six demo exports. Inspect the resulting contact sheet and any flagged cues.
- Record backend and encoder independently. Benchmarks from the FFmpeg CPU adapter cannot establish fframes performance.
- Use the pinned commit in the repository audit for upstream fframes checks. Keep upstream code and this Python application separately identifiable.
