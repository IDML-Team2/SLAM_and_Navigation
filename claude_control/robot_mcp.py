#!/usr/bin/env python3
"""MCP server that lets Claude drive the robot with a few high-level tools.

    python3 robot_mcp.py        (started by Claude Code through .mcp.json)

Claude only decides and calls tools. Everything real-time stays in ROS:
localization (AMCL), planning, obstacle avoidance and motor control (Nav2).
Every movement goes through Nav2, so it is checked against the costmap and
works the same on the real robot and in the simulator:

    go_to / go_to_place / drive   -> Nav2 action navigate_to_pose (like the RViz "Nav2 Goal")
    rotate                        -> Nav2 action spin (stops if a collision is predicted)
    stop                          -> cancel all goals + publish zero velocity

One rclpy node runs the whole time; it spins in a background thread. The MCP
part (stdio) runs in the main thread. stdout belongs to MCP: never print().
ROS log messages go to stderr, which is fine.
"""

import asyncio
import json
import math
import os
import threading
from pathlib import Path

import rclpy
from action_msgs.msg import GoalStatus
from action_msgs.srv import CancelGoal
from builtin_interfaces.msg import Duration
from geometry_msgs.msg import PoseStamped, PoseWithCovarianceStamped, Twist
from mcp.server.mcpserver import MCPServer   # mcp >= 2 (was FastMCP in 1.x)
from nav2_msgs.action import NavigateToPose, Spin
from rclpy.action import ActionClient
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.qos import DurabilityPolicy, QoSProfile
from rclpy.time import Time
from tf2_ros import Buffer, TransformListener

# ---------------------------------------------------------------------------
# Names and limits – everything you may want to change is here
# ---------------------------------------------------------------------------
ROBOT_NAMESPACE = '/Robi2'                    # same as config/robot.yaml
MAP_FRAME = 'map'
BASE_FRAME = 'base_link'
NAV_ACTION = '/navigate_to_pose'              # Nav2 bt_navigator
SPIN_ACTION = '/spin'                         # Nav2 behavior_server
AMCL_POSE_TOPIC = '/amcl_pose'                # fallback if TF is not available
CMD_VEL_TOPIC = ROBOT_NAMESPACE + '/cmd_vel'  # only used by stop()

GO_TO_TIMEOUT_S = 120.0     # default for go_to / go_to_place
GO_TO_MAX_TIMEOUT_S = 600.0
DRIVE_TIMEOUT_S = 30.0
ROTATE_TIMEOUT_S = 30.0
MAX_DRIVE_M = 1.0           # drive() distance is clamped to 0 ... MAX_DRIVE_M (forward only)
MAX_ROTATE_RAD = 2 * math.pi
MAX_WAIT_S = 60.0
SERVER_WAIT_S = 5.0         # how long to wait for an action server to appear
ACCEPT_WAIT_S = 10.0        # how long to wait for a goal to be accepted
# Speeds are limited by Nav2 itself (config/nav2.yaml): driving 0.18 m/s
# (controller_server), rotating max_rotational_vel 0.8 rad/s (behavior_server).

PLACES_FILE = Path(__file__).resolve().parent / 'places.json'
USE_SIM_TIME = os.environ.get('USE_SIM_TIME', 'false').lower() == 'true'  # set by start.sh --sim

STATUS_TEXT = {
    GoalStatus.STATUS_SUCCEEDED: 'succeeded',
    GoalStatus.STATUS_ABORTED: 'failed (aborted by Nav2)',
    GoalStatus.STATUS_CANCELED: 'canceled',
}


# ---------------------------------------------------------------------------
# ROS side
# ---------------------------------------------------------------------------
def yaw_from_quaternion(q):
    """Rotation about the vertical axis (rad, counterclockwise positive)."""
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


class RobotNode(Node):

    def __init__(self):
        super().__init__('claude_robot_mcp', parameter_overrides=[
            Parameter('use_sim_time', Parameter.Type.BOOL, USE_SIM_TIME)])
        self.nav_client = ActionClient(self, NavigateToPose, NAV_ACTION)
        self.spin_client = ActionClient(self, Spin, SPIN_ACTION)
        self.cmd_vel_pub = self.create_publisher(Twist, CMD_VEL_TOPIC, 10)
        self.cancel_all_services = [
            self.create_client(CancelGoal, action + '/_action/cancel_goal')
            for action in (NAV_ACTION, SPIN_ACTION)]

        self.tf_buffer = Buffer()
        self.tf_listener = TransformListener(self.tf_buffer, self)

        # AMCL publishes its pose "latched" (transient local)
        self.amcl_pose = None
        self.create_subscription(
            PoseWithCovarianceStamped, AMCL_POSE_TOPIC, self.on_amcl_pose,
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))

        self.active_goals = set()   # goal handles that stop() must cancel
        self.lock = threading.Lock()

    def on_amcl_pose(self, msg):
        self.amcl_pose = msg

    def pose(self):
        """(x, y, yaw, source) in the map frame, or None if unknown."""
        try:
            t = self.tf_buffer.lookup_transform(MAP_FRAME, BASE_FRAME, Time())
            tr = t.transform
            return tr.translation.x, tr.translation.y, yaw_from_quaternion(tr.rotation), 'tf'
        except Exception:
            pass
        if self.amcl_pose is not None:
            p = self.amcl_pose.pose.pose
            return p.position.x, p.position.y, yaw_from_quaternion(p.orientation), AMCL_POSE_TOPIC
        return None

    def publish_zero_velocity(self):
        for _ in range(3):
            self.cmd_vel_pub.publish(Twist())


rclpy.init()
node = RobotNode()
executor = MultiThreadedExecutor()
executor.add_node(node)
spin_thread = threading.Thread(target=executor.spin, daemon=True)
spin_thread.start()


# ---------------------------------------------------------------------------
# Helpers for actions (no call here can wait forever)
# ---------------------------------------------------------------------------
async def wait_future(future, timeout_s):
    """Wait for an rclpy future without blocking the MCP event loop. True if done."""
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout_s
    while not future.done():
        if loop.time() > end:
            return False
        await asyncio.sleep(0.05)
    return True


async def wait_server(client, timeout_s=SERVER_WAIT_S):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout_s
    while not client.server_is_ready():
        if loop.time() > end:
            return False
        await asyncio.sleep(0.1)
    return True


async def run_action(client, goal, timeout_s, name):
    """Send a goal, wait for the result, cancel on timeout. Returns a text result."""
    if not await wait_server(client):
        return f'{name}: failed – action server not available (is navigation.launch.py running?)'

    send_future = client.send_goal_async(goal)
    if not await wait_future(send_future, ACCEPT_WAIT_S):
        return f'{name}: failed – no answer from the action server'
    handle = send_future.result()
    if not handle.accepted:
        return f'{name}: failed – goal rejected'

    with node.lock:
        node.active_goals.add(handle)
    try:
        result_future = handle.get_result_async()
        if not await wait_future(result_future, timeout_s):
            cancel_future = handle.cancel_goal_async()
            await wait_future(cancel_future, 3.0)
            return f'{name}: timeout after {timeout_s:.0f} s – goal canceled'
        status = result_future.result().status
        return f'{name}: {STATUS_TEXT.get(status, f"ended with status {status}")}'
    finally:
        with node.lock:
            node.active_goals.discard(handle)


def make_pose(x, y, yaw):
    pose = PoseStamped()
    pose.header.frame_id = MAP_FRAME
    pose.header.stamp = node.get_clock().now().to_msg()
    pose.pose.position.x = float(x)
    pose.pose.position.y = float(y)
    pose.pose.orientation.z = math.sin(yaw / 2.0)
    pose.pose.orientation.w = math.cos(yaw / 2.0)
    return pose


async def navigate(x, y, yaw, timeout_s, name):
    goal = NavigateToPose.Goal()
    goal.pose = make_pose(x, y, yaw)
    result = await run_action(node.nav_client, goal, timeout_s, name)
    return f'{result}. {pose_text()}'


def pose_text():
    p = node.pose()
    if p is None:
        return 'Pose unknown (no TF map->base_link and no /amcl_pose yet).'
    x, y, yaw, source = p
    return f'Pose: x={x:.2f} m, y={y:.2f} m, yaw={yaw:.2f} rad ({math.degrees(yaw):.0f} deg) [from {source}]'


def load_places():
    if PLACES_FILE.exists():
        return json.loads(PLACES_FILE.read_text())
    return {}


# ---------------------------------------------------------------------------
# MCP tools
# ---------------------------------------------------------------------------
mcp = MCPServer('robot')


@mcp.tool()
async def get_pose() -> str:
    """Current robot pose in the map frame: x, y in meters, yaw in radians (counterclockwise positive)."""
    return pose_text()


@mcp.tool()
async def go_to(x: float, y: float, yaw: float = 0.0, timeout_s: float = GO_TO_TIMEOUT_S) -> str:
    """Drive to (x, y) [m] in the map frame and end with heading yaw [rad], using Nav2
    (planned path, obstacle avoidance). Waits for the result: succeeded / failed / timeout.
    The goal is canceled on timeout."""
    timeout_s = min(max(timeout_s, 1.0), GO_TO_MAX_TIMEOUT_S)
    return await navigate(x, y, yaw, timeout_s, f'go_to({x:.2f}, {y:.2f}, {yaw:.2f})')


@mcp.tool()
async def rotate(angle_rad: float) -> str:
    """Turn in place by angle_rad (positive = counterclockwise / left), clamped to +-2*pi.
    Uses Nav2 spin, which stops if a collision is predicted. Speed max 0.8 rad/s (Nav2)."""
    angle = max(-MAX_ROTATE_RAD, min(MAX_ROTATE_RAD, angle_rad))
    goal = Spin.Goal()
    goal.target_yaw = float(angle)
    goal.time_allowance = Duration(sec=int(ROTATE_TIMEOUT_S))
    result = await run_action(node.spin_client, goal, ROTATE_TIMEOUT_S + 2.0, f'rotate({angle:.2f} rad)')
    note = f' (requested {angle_rad:.2f}, clamped)' if angle != angle_rad else ''
    return f'{result}{note}. {pose_text()}'


@mcp.tool()
async def drive(distance_m: float) -> str:
    """Drive straight FORWARD by distance_m meters (0 < distance <= 1.0, clamped).
    The robot cannot drive backward. Implemented as a Nav2 goal straight ahead,
    so it plans around obstacles and fails if the target is blocked."""
    if distance_m <= 0:
        return 'drive: refused – only forward (positive) distances are allowed'
    distance = min(distance_m, MAX_DRIVE_M)
    p = node.pose()
    if p is None:
        return 'drive: failed – pose unknown'
    x, y, yaw, _ = p
    target_x = x + distance * math.cos(yaw)
    target_y = y + distance * math.sin(yaw)
    note = f' (requested {distance_m:.2f}, clamped)' if distance != distance_m else ''
    return await navigate(target_x, target_y, yaw, DRIVE_TIMEOUT_S, f'drive({distance:.2f} m){note}')


@mcp.tool()
async def wait(seconds: float) -> str:
    """Do nothing for some seconds (max 60)."""
    seconds = min(max(seconds, 0.0), MAX_WAIT_S)
    await asyncio.sleep(seconds)
    return f'waited {seconds:.1f} s'


@mcp.tool()
async def stop() -> str:
    """Cancel all active goals and publish a zero velocity."""
    with node.lock:
        handles = list(node.active_goals)
    for handle in handles:
        await wait_future(handle.cancel_goal_async(), 3.0)
    # Also cancel goals started elsewhere (e.g. RViz). Every action has a
    # cancel service; an empty request (zero goal id + zero stamp) = cancel all.
    for service in node.cancel_all_services:
        if service.service_is_ready():
            await wait_future(service.call_async(CancelGoal.Request()), 3.0)
    node.publish_zero_velocity()
    return (f'stopped: canceled {len(handles)} own goal(s), sent cancel-all to Nav2, '
            f'published zero velocity. {pose_text()}')


@mcp.tool()
async def save_place(name: str) -> str:
    """Save the current pose under a name (stored in places.json)."""
    p = node.pose()
    if p is None:
        return 'save_place: failed – pose unknown'
    x, y, yaw, _ = p
    places = load_places()
    places[name] = {'x': round(x, 3), 'y': round(y, 3), 'yaw': round(yaw, 3)}
    PLACES_FILE.write_text(json.dumps(places, indent=2) + '\n')
    return f'saved place "{name}": x={x:.2f}, y={y:.2f}, yaw={yaw:.2f}'


@mcp.tool()
async def list_places() -> str:
    """List all saved places with their coordinates."""
    places = load_places()
    if not places:
        return 'no places saved yet'
    return '\n'.join(f'{n}: x={p["x"]}, y={p["y"]}, yaw={p["yaw"]}' for n, p in places.items())


@mcp.tool()
async def go_to_place(name: str, timeout_s: float = GO_TO_TIMEOUT_S) -> str:
    """Drive to a saved place (see list_places) with Nav2."""
    places = load_places()
    if name not in places:
        return f'go_to_place: unknown place "{name}". Known: {", ".join(places) or "none"}'
    p = places[name]
    timeout_s = min(max(timeout_s, 1.0), GO_TO_MAX_TIMEOUT_S)
    return await navigate(p['x'], p['y'], p['yaw'], timeout_s, f'go_to_place("{name}")')


if __name__ == '__main__':
    try:
        mcp.run()   # stdio
    finally:
        # Stop ROS first, so the spin thread ends before Python exits
        rclpy.try_shutdown()
        spin_thread.join(timeout=2.0)
