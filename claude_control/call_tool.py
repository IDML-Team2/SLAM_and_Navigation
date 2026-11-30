#!/usr/bin/env python3
"""Call one tool of robot_mcp.py by hand, the same way Claude does (no Node.js needed).

    python3 call_tool.py                              # list the tools
    python3 call_tool.py get_pose
    python3 call_tool.py rotate '{"angle_rad": 0.5}'
    python3 call_tool.py go_to '{"x": 1.0, "y": 0.5, "yaw": 1.57}'

Starts robot_mcp.py, calls the tool, prints the result, exits.
Needs ROS 2 Humble sourced (and USE_SIM_TIME=true in the simulator).
"""

import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER = Path(__file__).resolve().parent / 'robot_mcp.py'


async def main():
    tool = sys.argv[1] if len(sys.argv) > 1 else None
    args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}

    # env: pass on the ROS environment (the client strips it by default)
    params = StdioServerParameters(command='python3', args=[str(SERVER)], env=dict(os.environ))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            if tool is None:
                for t in (await session.list_tools()).tools:
                    print(f'{t.name}: {t.description.splitlines()[0]}')
                return
            result = await session.call_tool(tool, args)
            print(result.content[0].text)


asyncio.run(main())
