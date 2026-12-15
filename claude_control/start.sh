#!/usr/bin/env bash
# Source ROS 2 Humble and our workspace, then start Claude Code in this folder
# (so it picks up .mcp.json, CLAUDE.md and .claude/settings.json).
#
#   ./start.sh          real robot (Jetson or desktop, native Humble)
#   ./start.sh --sim    simulation (use_sim_time for the MCP server)
# Other arguments are passed on to claude.

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ "${1:-}" == "--sim" ]]; then
    export USE_SIM_TIME=true
    shift
fi

if [[ ! -f /opt/ros/humble/setup.bash ]]; then
    echo "ROS 2 Humble not found. Run this on the Jetson/desktop, or in the Docker container (docker/run.sh)." >&2
    exit 1
fi
source /opt/ros/humble/setup.bash

# Workspace: next to this folder (native), or /nav_ws (Docker container)
for ws in "${DIR}/../imdl_nav_ws" /nav_ws; do
    if [[ -f "${ws}/install/setup.bash" ]]; then
        source "${ws}/install/setup.bash"
        break
    fi
done

# Must match the Jetson and the Create3
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-2}"

export PATH="${HOME}/.local/bin:${PATH}"   # where the Claude Code installer puts it
if ! command -v claude >/dev/null; then
    echo "Claude Code CLI not found. Install it: curl -fsSL https://claude.ai/install.sh | bash" >&2
    exit 1
fi

cd "${DIR}"
exec claude "$@"
