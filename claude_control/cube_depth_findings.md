# Cube depth at close range – findings (2026-12-04)

## Problem
`pc_cube_detector.py` (repo `perception-and-navigation`, not on this PC) reports cubes
that are close to the RealSense D455f much too far away (e.g. ~1 m instead of ~30-50 cm).

## Results so far – round 1, default depth profile 848x480x30
Colour 1280x720x30, aligned depth at 1280x720. Red cube, centred, distance measured
from the camera front glass to the cube's front face. Reported value = `xyz_m[2]` (z,
straight-ahead depth) from `/cube_detections`, median over ~5 s (~120 frames).

| Measured | Reported z | Spread        | Error     |
| -------- | ---------- | ------------- | --------- |
| 30 cm    | 1.128 m    | 1.126–1.129   | +83 cm ✗  |
| 40 cm    | 0.407 m    | 0.407–0.407   | +0.7 cm ✓ |
| 50 cm    | 0.558 m    | 0.557–0.558   | +5.8 cm (tape re-checked, judged OK) |
| 60 cm    | not recorded (user: works from 40 cm on) | | |

Conclusion: at 848x480 depth fails between 30 and 40 cm. This matches the predicted
D455 minimum depth (Min-Z ≈ 35–40 cm at 848x480). The wrong value is very stable
(~1.13 m), i.e. the detector locks onto the background behind the cube.

**Not yet done:** looking at the aligned depth image at 30 cm, to tell *why* it fails:
- cube black (maybe lighter edges) → no valid depth, background leaks into the mask (hypothesis)
- cube a uniform ~1.1 m → wrong stereo matching (aliasing)

## Next steps (resume here)
1. Round 2 – fix 1, lower depth resolution. Restart the camera:
   ```bash
   source /opt/ros/humble/setup.bash
   ros2 launch realsense2_camera rs_launch.py \
     enable_color:=true enable_depth:=true \
     align_depth.enable:=true enable_sync:=true pointcloud.enable:=true \
     depth_module.depth_profile:=640x360x30
   ros2 param get /camera/camera depth_module.depth_profile   # must print 640x360x30
   ```
   Then start the detector and measure 30 / 40 / 50 / 60 cm again. **30 cm is the key test**
   (expected Min-Z ≈ 25 cm at 640x360). Do not use the decimation filter for this.
2. At 30 cm (both resolutions) look at the depth image:
   `ros2 run rqt_image_view rqt_image_view /camera/camera/aligned_depth_to_color/image_raw`
3. Fix 2 (code, either way): in `pc_cube_detector.py`, reject a detection when < ~50 % of
   the cube's mask pixels have valid depth, instead of falling back to the whole contour
   (lines ~200-206), so a too-close cube gives "no reading" instead of a wrong one.
4. Fix 3 (planning): approach cubes only to ≥ 40 cm (≥ 30 cm if round 2 succeeds).
5. Write the final table + verdict into `imdl_nav_ws/transfermedium.md`.

## Setup notes from today
- The RealSense must be plugged into **USB 3**. "No RealSense devices were found" meant the
  camera was not connected to that computer (`lsusb | grep 8086` shows nothing).
  `rs-enumerate-devices` also says "No device detected" while the ROS node holds the camera – normal.
- The static TF `base_link -> camera_link` (`camera_tf` node) was missing because the Jetson
  ran an old `robot.launch.py`/`robot.yaml` (needs commit 95e9b39). Fixed; now published.
- `robot.yaml` camera `z_cm: 0` is still a TODO: measure the camera height above the floor,
  otherwise the point cloud sits too low in the costmap.
- Other cubes in view occasionally produce single stray detections (blue); the recorder
  reports each colour separately.

## Recorder used (read-only, subscribes to /cube_detections)
Save as `rec.py`, run `python3 rec.py "<label>" 5` while the cube is in place.
```python
import sys, json, time, statistics as st, math
import rclpy
from std_msgs.msg import String
label = sys.argv[1]; dur = float(sys.argv[2]) if len(sys.argv) > 2 else 5.0
rclpy.init(); n = rclpy.create_node('cube_rec_readonly')
z = {}; r = {}; cnt = [0]
def cb(m):
    cnt[0] += 1
    for d in json.loads(m.data).get('detections', []):
        x, y, zz = d['xyz_m']; c = d.get('color', '?')
        z.setdefault(c, []).append(zz); r.setdefault(c, []).append(math.sqrt(x*x+y*y+zz*zz))
n.create_subscription(String, '/cube_detections', cb, 10)
t = time.time()
while time.time() - t < dur: rclpy.spin_once(n, timeout_sec=0.1)
print(f"[{label}] msgs={cnt[0]}")
for c in z:
    print(f"  {c}: n={len(z[c])} z median={st.median(z[c]):.3f} min={min(z[c]):.3f} "
          f"max={max(z[c]):.3f} | range median={st.median(r[c]):.3f}")
n.destroy_node(); rclpy.shutdown()
```
