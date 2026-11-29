# claude_control – drive the robot through Claude

Claude Code calls high-level tools from an MCP server (`robot_mcp.py`). All
movements go through Nav2, so the same code works on the real robot and in
the simulator. Rules for Claude are in [CLAUDE.md](CLAUDE.md).

## Setup

**Native Humble (Jetson or desktop):**

```bash
pip install "mcp>=2"                                # Python >= 3.10 (Humble: 3.10)
curl -fsSL https://claude.ai/install.sh | bash   # Claude Code, if not installed
chmod +x start.sh
```

**Docker (simulation):** the image already has `mcp` and `claude`. Rebuild it once
with `cd docker && ./run.sh --build`. Inside the container this folder is mounted
at `/claude_control`. The container is removed when it exits, so you have to log
in to `claude` again after every start.

## Before Claude drives: test every tool by hand

Navigation must be running (see [imdl_nav_ws/README.md](../imdl_nav_ws/README.md)) and
the robot must be localized in RViz. Keep a hand near the robot's power button or
`Ctrl-C`, and test in an open area.

1. Check that the server starts and finds Nav2:
   ```bash
   source /opt/ros/humble/setup.bash
   ros2 action list | grep -E "navigate_to_pose|spin"   # both must be listed
   ```
2. Use the MCP Inspector to call each tool by hand (needs Node.js, or use the Docker container):
   ```bash
   npx @modelcontextprotocol/inspector python3 robot_mcp.py
   # in the container / sim:  USE_SIM_TIME=true npx @modelcontextprotocol/inspector python3 robot_mcp.py
   ```
   Then try them in this order and compare with RViz:
   - `get_pose`: should match the robot in RViz
   - `rotate` with `0.5`: a small turn to the left
   - `drive` with `0.3`: 30 cm forward. `-0.3` must be refused
   - `go_to` to a free spot close to the robot
   - `go_to` far away, then `stop` while it drives: the robot must stop
   - `go_to` with `timeout_s: 3` to a far spot: should return timeout, and the goal must be canceled in RViz
   - `save_place` with `test`, then `list_places`, then `go_to_place` with `test`
   - `wait` with `2`
3. Only after all of this works:
   ```bash
   ./start.sh          # real robot
   ./start.sh --sim    # simulation
   ```
   Then run `/mcp` inside Claude and check that `robot` is connected.

## Files

| File | Content |
| --- | --- |
| `robot_mcp.py` | the MCP server. Names and limits are constants at the top |
| `.mcp.json` | registers the server for Claude Code in this folder |
| `CLAUDE.md` | robot description and rules for Claude |
| `.claude/settings.json` | allows the robot tools, denies `ros2 topic pub`, `ros2 lifecycle`, `kill`, ... |
| `start.sh` | sources ROS and the workspace, starts `claude` here |
| `places.json` | named places, created by `save_place` |
| `COLCON_IGNORE` | keeps colcon out of this folder |
