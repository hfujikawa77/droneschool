#!/bin/bash
# Video to Mission Planner while the depth camera runs (copied to the RDK as ~/stereo_test/video.sh)
#   ./video.sh start           left camera -> Mission Planner (UDP 5600), 640x360 ~60 fps, hardware H.264
#   ./video.sh start depth     coloured depth view (~10 fps; restarts the camera with the depth view on)
#   ./video.sh stop
# Mission Planner PC address: set MP_DEST, default 192.168.1.173:5600
cd "$(dirname "$0")"
DEST=${MP_DEST:-192.168.1.173:5600}
VIEW=${2:-camera}
camera_running() { pgrep -f "rclcpp_components/component_container|lib/mipi_cam" >/dev/null; }
case "$1" in
  start)
    if systemctl --user is-active --quiet rdk-video.service; then
      echo "The Control Center Video Stream is running; it uses the camera directly. Stop it first."; exit 1
    fi
    pkill -u "$USER" -f "^python3 -u stereo_video.py" 2>/dev/null
    source /opt/tros/humble/setup.bash
    export ROS_LOG_DIR=$HOME/stereo_test/roslog
    if [ "$VIEW" = depth ] && camera_running && ! grep -q "publish_visual_enabled.*1" launch.log 2>/dev/null; then
      echo "Restarting the camera with the depth view on..."; ./stereo.sh stop >/dev/null
    fi
    if ! camera_running; then
      echo "Starting the camera (about 35 s)..."; ./stereo.sh start $([ "$VIEW" = depth ] && echo depth); sleep 35
    fi
    setsid nohup python3 -u stereo_video.py --view "$VIEW" --dest "$DEST" > video_run.log 2>&1 < /dev/null &
    echo "video ($VIEW) -> $DEST  (log: ~/stereo_test/video_run.log, fps every 5 s)" ;;
  stop)
    pkill -u "$USER" -f "^python3 -u stereo_video.py" && echo "video stopped" || echo "video was not running" ;;
  *) echo "usage: ./video.sh start [camera|depth] | stop"; exit 1 ;;
esac
