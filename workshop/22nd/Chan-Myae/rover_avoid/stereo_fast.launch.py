# Fast stereo pipeline for the RDK X5 + GS130W (copied to the RDK as ~/stereo_test/stereo_fast.launch.py)
#
# Camera, StereoNet and the hardware H.264 encoder run as components in ONE process, so the
# 1920x1080 stereo frames are passed in memory (no 6 MB copy per frame through DDS).
#
#   camera (mipi_cam) ──/image_combine_raw──▶ StereoNet ──▶ /StereoNetNode/stereonet_depth (bridge)
#          └──────────/image_left_raw──────▶ hobot_codec (H.264) ──▶ /image_h264 (stereo_video.py → Mission Planner)
#
# The video comes straight from the camera, so it runs at the camera rate (default 15 fps),
# not at the StereoNet rate (about 11 Hz, limited by the BPU).
# Unused outputs are off: point cloud, original images, JPEG web view.
#
#   [STEREO_FPS=15] [VIDEO_FPS=15] ros2 launch ./stereo_fast.launch.py [video:=True]
import os

from ament_index_python import get_package_share_directory
from ament_index_python.packages import get_package_prefix
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import ComposableNodeContainer, LoadComposableNodes
from launch_ros.descriptions import ComposableNode

MODEL = "/opt/tros/humble/share/hobot_stereonet/config/DStereoV2.4_int16.bin"
CONTAINER = "stereonet_components_container"


def generate_launch_description():
    os.environ.setdefault("ROS_LOG_DIR", os.path.expanduser("~/stereo_test/roslog"))
    cam_cfg = os.path.join(get_package_prefix("mipi_cam"), "lib/mipi_cam/config/")
    # Real numbers, not LaunchConfiguration strings: the components ignore a parameter of the wrong type
    fps = float(os.environ.get("STEREO_FPS", "15"))
    vfps = int(os.environ.get("VIDEO_FPS", "30"))
    vw, vh = (int(x) for x in os.environ.get("VIDEO_SIZE", "640x360").split("x"))
    intra = [{"use_intra_process_comms": True}]

    mipi_cam = ComposableNode(
        package="mipi_cam", plugin="mipi_cam::MipiCamNode", name="mipi_cam_component",
        parameters=[{
            "config_path": cam_cfg,
            "camera_calibration_file_path": cam_cfg + "calib_params.yaml",
            "out_format": "nv12",
            "image_width": 1920,            # keep 1920x1080: the depth calibration was made with this
            "image_height": 1080,
            "framerate": fps,
            "io_method": "ros",
            "video_device": "default",
            "device_mode": "dual",
            "gdc_bin_file": "",
            "dual_combine": 1,
            "lpwm_enable": False,
            "channel": 2,
            "channel2": 0,
            "frame_ts_type": "realtime",    # wall-clock stamps, so message age can be measured
            "rotation": 0.0,
            "gdc_enable": True,
            "frame_id": "default_cam",
            # small second stream from the hardware scaler, only for the video (cheap to encode)
            "sub_stream_enable": True,
            "sub_image_width": vw,
            "sub_image_height": vh,
        }],
        extra_arguments=intra)

    codec = ComposableNode(
        package="hobot_codec", plugin="HobotCodecNode", name="video_h264_encoder",
        parameters=[{
            "channel": 1,
            "in_mode": "ros",
            "in_format": "nv12",
            "out_mode": "ros",
            "out_format": "h264",
            "sub_topic": "/sub_image_left_raw",
            "pub_topic": "/image_h264",
            "input_framerate": max(int(fps), vfps),
            "output_framerate": vfps,       # encode only this many (keeps CPU free for StereoNet)
        }],
        extra_arguments=intra)

    stereonet = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(os.path.join(
            get_package_share_directory("hobot_stereonet"), "launch/stereonet_model_component.launch.py")),
        launch_arguments={
            "log_level": "warn",
            "target_container_name": CONTAINER,
            "stereonet_model_file_path": MODEL,
            "publish_pcd_enabled": "False",
            "publish_origin_enable": "False",
            "publish_visual_enabled": os.environ.get("STEREO_VISUAL", "True"),   # colour depth view
            "use_local_image_flag": "False",
        }.items())

    return LaunchDescription([
        DeclareLaunchArgument("video", default_value="True", description="H.264 video for Mission Planner"),
        IncludeLaunchDescription(PythonLaunchDescriptionSource(os.path.join(
            get_package_share_directory("hobot_shm"), "launch/hobot_shm.launch.py"))),
        ComposableNodeContainer(
            name=CONTAINER, namespace="", package="rclcpp_components", executable="component_container",
            output="screen", arguments=["--ros-args", "--log-level", "warn"]),
        stereonet,
        LoadComposableNodes(target_container=CONTAINER, composable_node_descriptions=[mipi_cam]),
        LoadComposableNodes(target_container=CONTAINER, composable_node_descriptions=[codec],
                            condition=IfCondition(LaunchConfiguration("video"))),
    ])
