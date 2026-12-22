# iw reads Wi-Fi signal strength from the kernel. It is fetched on the building computer for the
# target processor, so one computer can build for every Raspberry Pi without emulation.
FROM --platform=$BUILDPLATFORM python:3.12-alpine AS iw
ARG TARGETARCH
RUN case $TARGETARCH in amd64) A=x86_64 ;; arm64) A=aarch64 ;; arm) A=armv7 ;; *) exit 1 ;; esac \
 && mkdir -p /r/etc/apk/keys /out/usr/sbin /out/usr/lib \
 && cp /usr/share/apk/keys/$A/* /r/etc/apk/keys/ && cp /etc/apk/repositories /r/etc/apk/ \
 && apk --arch $A --root /r --initdb --no-cache --no-scripts add iw \
 && cp "$(find /r -name iw -type f | head -1)" /out/usr/sbin/ && cp -a /r/usr/lib/libnl* /out/usr/lib/

FROM python:3.12-alpine
COPY --from=iw /out/ /

WORKDIR /app
COPY app/ /app/
ENV PYTHONUNBUFFERED=1 DATA_DIR=/data PORT=9877
EXPOSE 9877

LABEL version="1.7.1"
LABEL permissions='{\
  "ExposedPorts": {"9877/tcp": {}},\
  "HostConfig": {\
    "NetworkMode": "host",\
    "Binds": ["/usr/blueos/extensions/rf-link-profile:/data"]\
  }\
}'
LABEL authors='[{"name": "Chan-Myae", "email": "166059443+yaungwarwar@users.noreply.github.com"}]'
LABEL company='{"about": "Drone school project", "name": "Chan-Myae", "email": "166059443+yaungwarwar@users.noreply.github.com"}'
LABEL readme="https://raw.githubusercontent.com/yaungwarwar/droneschool/22nd_Chan-Myae/workshop/22nd/Chan-Myae/rf-link-profile-v1/rf-link-profile/README.md"
LABEL links='{"website": "https://github.com/yaungwarwar/droneschool/tree/22nd_Chan-Myae/workshop/22nd/Chan-Myae/rf-link-profile-v1/rf-link-profile"}'
LABEL requirements="core >= 1.1"
LABEL type="tool"
LABEL tags='["communication", "telemetry", "wifi"]'

CMD ["python3", "/app/server.py"]
