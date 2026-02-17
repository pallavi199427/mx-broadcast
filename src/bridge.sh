#!/bin/bash
set -uo pipefail

# MX Broadcast Bridge (Audio Transcoder)
# --------------------------------------
# Production-ready bridge script with status reporting.

STATUS_FILE="/opt/mx/status/bridge_ch1_status.json"

FFMPEG_PID=""

cleanup() {
    if [ -n "$FFMPEG_PID" ] && kill -0 "$FFMPEG_PID" 2>/dev/null; then
        kill -TERM "$FFMPEG_PID" 2>/dev/null
        wait "$FFMPEG_PID" 2>/dev/null
    fi
    exit 0
}

trap cleanup SIGTERM SIGINT

log_status() {
    TS=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
    cat <<EOJSON > "$STATUS_FILE.tmp"
{
    "timestamp": "$TS",
    "service": "mx-bridge",
    "type": "bridge",
    "state": "$1",
    "pid": $$
}
EOJSON
    mv "$STATUS_FILE.tmp" "$STATUS_FILE"
}

log_status "starting"
sleep 1

echo "Starting Broadcast Bridge..."

while true; do
    log_status "running"

    /home/seithigal-youtube/bin/ffmpeg -hide_banner -loglevel warning \
      -fflags +discardcorrupt+nobuffer \
      -flags low_delay \
      -err_detect ignore_err \
      -analyzeduration 2000000 -probesize 5000000 \
      -f mpegts \
      -i "udp://239.20.0.10:5000?fifo_size=1000000&overrun_nonfatal=1&buffer_size=2097152&timeout=5000000" \
      -c:v copy \
      -bsf:v dump_extra=freq=keyframe \
      -c:a libopus -ar 48000 -ac 2 -b:a 128k \
      -avoid_negative_ts make_zero \
      -max_interleave_delta 0 \
      -flags +global_header \
      -rtsp_transport tcp \
      -f rtsp rtsp://localhost:8554/stream &

    FFMPEG_PID=$!

    # Heartbeat: keep status file fresh while ffmpeg is running
    while kill -0 $FFMPEG_PID 2>/dev/null; do
        log_status "running"
        sleep 3
    done

    wait $FFMPEG_PID
    RC=$?
    log_status "restarting"
    echo "Bridge exited with $RC, restarting in 2s..."
    sleep 2
done
