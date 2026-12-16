#!/bin/bash
# Stereo camera + depth pipeline on the RDK (copied as ~/stereo_test/stereo.sh)
#   ./stereo.sh start          camera + StereoNet depth + hardware H.264 video (stereo_fast.launch.py)
#   ./stereo.sh start depth    same, plus the coloured depth view (for ./video.sh start depth; costs ~4% CPU)
#   ./stereo.sh start old      the original D-Robotics launch (slow: ~3-6 fps, kept for comparison)
#   ./stereo.sh stop
cd ~/stereo_test
source /opt/tros/humble/setup.bash
export ROS_LOG_DIR=$HOME/stereo_test/roslog
case "$1" in
  start)
    if pgrep -f "rclcpp_components/component_container|lib/mipi_cam|ros2 launch ./stereo_" >/dev/null; then
      echo "The camera is already running (only one program can open it). To restart: ./stereo.sh stop && ./stereo.sh start"; exit 1
    fi
    if [ "$2" = old ]; then
      setsid nohup ros2 launch ./stereo_web_visual.launch.py stereonet_model_file_path:=/opt/tros/humble/share/hobot_stereonet/config/DStereoV2.4_int16.bin > launch.log 2>&1 < /dev/null &
    else
      [ "$2" = depth ] && export STEREO_VISUAL=True || export STEREO_VISUAL=False
      setsid nohup ros2 launch ./stereo_fast.launch.py > launch.log 2>&1 < /dev/null &
    fi
    echo $! > launch.pid ;;
  stop)
    [ -f launch.pid ] && kill -INT -- -$(cat launch.pid) 2>/dev/null; sleep 3
    # also any launch started another way (e.g. twice): stop them all
    pkill -INT -u $USER -f "ros2 launch ./stereo_" 2>/dev/null; sleep 3
    pkill -u $USER -f "rclcpp_components/component_container" 2>/dev/null; sleep 2
    pkill -KILL -u $USER -f "ros2 launch ./stereo_|rclcpp_components/component_container" 2>/dev/null   # stuck ones
    pkill -u $USER -f "^nginx: master process ./sbin/nginx" 2>/dev/null
    pgrep -f "lib/(mipi_cam|hobot_stereonet|hobot_codec|websocket)|rclcpp_components/component_container" >/dev/null && echo "still running" || echo stopped ;;
  *) echo "usage: ./stereo.sh start [depth|old] | stop"; exit 1 ;;
esac
