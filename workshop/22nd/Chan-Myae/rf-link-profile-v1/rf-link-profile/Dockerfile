FROM python:3.12-alpine

# iw reads Wi-Fi signal strength from the kernel
RUN apk add --no-cache iw

WORKDIR /app
COPY app/ /app/
ENV PYTHONUNBUFFERED=1 DATA_DIR=/data PORT=9877
EXPOSE 9877

LABEL version="1.7.0"
LABEL permissions='{\
  "ExposedPorts": {"9877/tcp": {}},\
  "HostConfig": {\
    "NetworkMode": "host",\
    "Binds": ["/usr/blueos/extensions/rf-link-profile:/data"]\
  }\
}'
LABEL authors='[{"name": "Your name", "email": "you@example.com"}]'
LABEL company='{"about": "School project", "name": "Your school", "email": "you@example.com"}'
LABEL type="tool"
LABEL tags='["communication", "telemetry", "wifi"]'

CMD ["python3", "/app/server.py"]
