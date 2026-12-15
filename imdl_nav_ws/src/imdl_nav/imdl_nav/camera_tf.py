"""Publish where the camera is mounted (TF base_link -> camera_link), adjustable live.

Runs on the Jetson (started by robot.launch.py with the values from robot.yaml).

    publishes:   /tf_static    base_link -> <frame> (default camera_link)

Parameters (can be changed while running):
    x_cm, y_cm, z_cm               position of camera_link relative to base_link
    yaw_deg, pitch_deg, roll_deg   orientation (positive pitch = looking down)

Adjust live with sliders:   ros2 run rqt_reconfigure rqt_reconfigure
or on the command line:     ros2 param set /camera_tf pitch_deg 12.0
Changes are lost on restart: copy the final values into robot.yaml.
"""

import math

import rclpy
from geometry_msgs.msg import TransformStamped
from rcl_interfaces.msg import FloatingPointRange, ParameterDescriptor, SetParametersResult
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from tf2_msgs.msg import TFMessage

# name: (slider min, slider max)
PARAMS = {
    'x_cm': (-50.0, 50.0),
    'y_cm': (-50.0, 50.0),
    'z_cm': (-50.0, 50.0),
    'yaw_deg': (-180.0, 180.0),
    'pitch_deg': (-90.0, 90.0),
    'roll_deg': (-180.0, 180.0),
}


class CameraTf(Node):

    def __init__(self):
        super().__init__('camera_tf')
        self.frame = self.declare_parameter('frame', 'camera_link').value
        for name, (lo, hi) in PARAMS.items():
            self.declare_parameter(name, 0.0, ParameterDescriptor(
                floating_point_range=[FloatingPointRange(from_value=lo, to_value=hi)]))
        # Own publisher instead of tf2_ros.StaticTransformBroadcaster: that one
        # ignores updates to a frame it has already sent. Same QoS as /tf_static
        # (latched), so each new message replaces the old one.
        self.pub = self.create_publisher(
            TFMessage, '/tf_static', QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.publish({name: self.get_parameter(name).value for name in PARAMS})
        self.add_on_set_parameters_callback(self.on_set)

    def on_set(self, params):
        values = {name: self.get_parameter(name).value for name in PARAMS}
        values.update({p.name: p.value for p in params if p.name in PARAMS})
        self.publish(values)
        return SetParametersResult(successful=True)

    def publish(self, v):
        yaw, pitch, roll = (math.radians(v[k]) for k in ('yaw_deg', 'pitch_deg', 'roll_deg'))
        # Quaternion of yaw -> pitch -> roll (same convention as static_transform_publisher)
        cy, sy = math.cos(yaw / 2), math.sin(yaw / 2)
        cp, sp = math.cos(pitch / 2), math.sin(pitch / 2)
        cr, sr = math.cos(roll / 2), math.sin(roll / 2)

        t = TransformStamped()
        t.header.stamp = self.get_clock().now().to_msg()
        t.header.frame_id = 'base_link'
        t.child_frame_id = self.frame
        t.transform.translation.x = v['x_cm'] / 100.0
        t.transform.translation.y = v['y_cm'] / 100.0
        t.transform.translation.z = v['z_cm'] / 100.0
        t.transform.rotation.w = cr * cp * cy + sr * sp * sy
        t.transform.rotation.x = sr * cp * cy - cr * sp * sy
        t.transform.rotation.y = cr * sp * cy + sr * cp * sy
        t.transform.rotation.z = cr * cp * sy - sr * sp * cy
        self.pub.publish(TFMessage(transforms=[t]))
        self.get_logger().info(
            f'base_link -> {self.frame}: x={v["x_cm"]} y={v["y_cm"]} z={v["z_cm"]} cm, '
            f'yaw={v["yaw_deg"]} pitch={v["pitch_deg"]} roll={v["roll_deg"]} deg')


def main():
    rclpy.init()
    node = CameraTf()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.try_shutdown()
