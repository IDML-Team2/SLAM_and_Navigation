# claude_control – drive the robot through Claude

Claude Code calls high-level tools from an MCP server (`robot_mcp.py`). All
movements go through Nav2, so the same code works on the real robot and in
the simulator. Rules for Claude are in [CLAUDE.md](CLAUDE.md).

## Setup

**Native Humble (Jetson or desktop):**

```bash
git fetch && git checkout feature/claude-control    # until it is merged
cd claude_control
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
2. Call each tool by hand with `call_tool.py`. It talks to `robot_mcp.py` the same way Claude does:
   ```bash
   python3 call_tool.py                       # list the tools
   python3 call_tool.py get_pose              # should match the robot in RViz
   python3 call_tool.py rotate '{"angle_rad": 0.5}'                 # small turn left
   python3 call_tool.py drive '{"distance_m": 0.3}'                 # 30 cm forward
   python3 call_tool.py drive '{"distance_m": -0.3}'                # must be refused
   python3 call_tool.py go_to '{"x": 0.5, "y": 0.0}'                # free spot close by
   python3 call_tool.py go_to '{"x": 3.0, "y": 0.0, "timeout_s": 3}'  # must return timeout, goal canceled in RViz
   python3 call_tool.py save_place '{"name": "test"}'
   python3 call_tool.py list_places
   python3 call_tool.py go_to_place '{"name": "test"}'
   python3 call_tool.py wait '{"seconds": 2}'
   ```
   Test `stop`: start a far `go_to` in one terminal, then run `python3 call_tool.py stop`
   in a second terminal. The robot must stop.
   In the simulator, put `USE_SIM_TIME=true` in front of each command.

   Optional, with a web UI: the MCP Inspector, which needs Node.js 18 or newer:
   `npx @modelcontextprotocol/inspector python3 robot_mcp.py`
3. Only after all of this works, start Claude (next section).

## Start Claude

**Real robot.** Run each command in its own terminal:

```bash
# Jetson
ros2 launch imdl_nav robot.launch.py
# PC, terminal 1
ros2 launch imdl_nav rviz.launch.py
# PC, terminal 2 – robot is standing on the start mark
ros2 launch imdl_nav navigation.launch.py map:=$HOME/maps/my_map.yaml
# PC, terminal 3 – Claude
cd claude_control
./start.sh
```

**Simulation.** With the simulator running, inside the Docker container (`cd docker && ./run.sh`):

```bash
# terminal 1
ros2 launch imdl_nav robot.launch.py sim:=true use_sim_time:=true
# terminal 2
ros2 launch imdl_nav rviz.launch.py use_sim_time:=true
# terminal 3
ros2 launch imdl_nav navigation.launch.py map:=$HOME/maps/sim_map.yaml use_sim_time:=true
# terminal 4 – Claude
cd /claude_control
./start.sh --sim
```

`start.sh` sources ROS and the workspace, then starts `claude` in this folder.
Claude Code then reads three files from here on its own:
`.mcp.json` (starts `robot_mcp.py`), `CLAUDE.md` (rules) and `.claude/settings.json` (permissions).

The first time, `claude` asks you to log in. After that:

1. Type `/mcp`. `robot` must show as connected. If it doesn't, check `pip show mcp` and
   that navigation is running.
2. Give it a task, for example:
   - `Where is the robot?`
   - `Save this spot as "start".`
   - `Drive 0.5 m forward, then turn left 90 degrees.`
   - `Go to x=1.0, y=0.5, then come back to "start".`
3. To stop the robot, type `stop`. Claude then calls the `stop()` tool.
   If Claude doesn't react, press `Esc` to interrupt it and cancel the goal in RViz,
   or lift the robot.
4. To quit Claude, press `Ctrl-C` twice or type `/exit`.

## Files

| File | Content |
| --- | --- |
| `robot_mcp.py` | the MCP server. Names and limits are constants at the top |
| `.mcp.json` | registers the server for Claude Code in this folder |
| `CLAUDE.md` | robot description and rules for Claude |
| `.claude/settings.json` | allows the robot tools, denies `ros2 topic pub`, `ros2 lifecycle`, `kill`, ... |
| `call_tool.py` | call one tool by hand, for testing |
| `start.sh` | sources ROS and the workspace, starts `claude` here |
| `places.json` | named places, created by `save_place` |
| `COLCON_IGNORE` | keeps colcon out of this folder |
