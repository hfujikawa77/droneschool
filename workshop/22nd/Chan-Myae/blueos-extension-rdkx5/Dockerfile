# RDK X5 status extension for BlueOS. Docker Hub: yaungwarwar/blueos-rdkx5 (linux/arm64), see push.sh; local build on the RDK: install.sh
FROM python:3.11-slim-bookworm
COPY app.py index.html /app/
ENV PORT=9135 PYTHONDONTWRITEBYTECODE=1
EXPOSE 9135
CMD ["python3", "-u", "/app/app.py"]
LABEL version="1.0.2" \
      type="device-integration" \
      readme="" \
      company='{"about":"Rover remote project","name":"rover-remote","email":""}' \
      requirements="core >= 1.1" \
      permissions='{"ExposedPorts":{"9135/tcp":{}},"HostConfig":{"NetworkMode":"host","PidMode":"host","Binds":["/sys:/sys:ro","/sys/firmware/devicetree/base/model:/host/model:ro"],"RestartPolicy":{"Name":"unless-stopped"}}}'
