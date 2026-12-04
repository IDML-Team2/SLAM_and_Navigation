## Context
Robot uses a RealSense D455f. Cube detection runs in
~/…/repos/perception-and-navigation/cube_vision/pc_cube_detector.py (ROS 2 Humble).
It HSV-segments coloured cubes in /camera/camera/color/image_raw, takes the median of
/camera/camera/aligned_depth_to_color/image_raw inside the cube's mask, and publishes
XYZ on /cube_detections, /cube_positions, /cube_positions/cube_point.

## Problem
When a cube is ~50 cm from the camera, the reported distance is ~1 m (way off).

## Diagnosis (hypothesis, not yet verified on hardware)
1. Camera limit: the D455 has a 95 mm stereo baseline, so its minimum depth (Min-Z) is
   large. It depends on depth resolution: ~52 cm @1280x720, ~35-40 cm @848x480,
   ~25 cm @640x360. At ~50 cm the cube is at or past the limit, so its depth pixels are
   invalid (0) or wrongly matched (stereo aliasing, usually reads too far).
2. Code makes it worse: zeros are filtered out, but aligned_depth_to_color maps
   background points (wall/floor the depth camera sees beside the cube but the RGB camera
   cannot) into the cube's outline. With the cube's own depth missing, the median ends
   up on the background (~1 m). If the 21x21 centre patch has <5 valid pixels, the code
   falls back to the whole contour (lines ~200-206), whose edges are exactly where the
   background points land. Nothing checks what fraction of the mask had valid depth.

## Verification to do
Start the camera at the default resolution and at 640x360. Hold a cube at ~40-50 cm and view
the aligned depth:
  ros2 run rqt_image_view rqt_image_view /camera/camera/aligned_depth_to_color/image_raw
- Cube black, with lighter pixels near its edges → invalid depth + background points (hypothesis confirmed)
- Cube a uniform ~1 m → wrong stereo matching
Compare with /cube_detections (and the overlay on /cube_detection/image) at both resolutions.
Also check if the IR image is overexposed at close range.

## Recommended fix
1. (Main) Lower the depth sensor resolution, which lowers Min-Z:
   ros2 launch realsense2_camera rs_launch.py \
     enable_color:=true enable_depth:=true \
     align_depth.enable:=true enable_sync:=true pointcloud.enable:=false \
     depth_module.depth_profile:=640x360x30
   (Older realsense-ros 4.x: param is depth_module.profile.
    Check:  ros2 param get /camera/camera depth_module.depth_profile
    Supported modes: rs-enumerate-devices | grep -i z16)
   Do NOT use decimation_filter for this. It downsamples after stereo and does not change Min-Z.
   No detector code change needed: aligned depth stays at colour resolution.
2. (Robustness, code) In pc_cube_detector.py, reject a detection when fewer than ~50% of
   the cube's mask pixels have valid depth, instead of reporting the background.
   Optional: fall back to a size-based distance estimate (known cube size vs pixel size).
3. (Mechanical/planning) Keep cubes ≥ ~40 cm from the camera.

## Run commands
T1: camera launch above (with source /opt/ros/humble/setup.bash)
T2: cd …/repos/perception-and-navigation && python3 cube_vision/pc_cube_detector.py
T3: ros2 topic echo /cube_detections

## Task
Run the verification, apply fix 1, test at 30/40/50/60 cm, and write the results (measured
vs reported distance per resolution, and whether the hypothesis held) to the transfer medium.