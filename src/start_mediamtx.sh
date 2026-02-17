#!/bin/bash
# MX MediaMTX Startup Wrapper
# ----------------------------
# Detects the default network interface IP and injects it into
# the mediamtx config as webrtcAdditionalHosts, so that loopback
# (127.0.0.1) is never offered as a WebRTC ICE candidate.

CONFIG="/opt/mx/config/mediamtx.yml"
RUNTIME_CONFIG="/opt/mx/config/mediamtx_runtime.yml"

# Get the IP of the default route interface
DEFAULT_IP=$(ip -4 route get 1.1.1.1 2>/dev/null | grep -oP 'src \K\S+')

if [ -z "$DEFAULT_IP" ]; then
    echo "WARNING: Could not detect default interface IP, falling back to original config"
    exec /opt/mx/bin/mediamtx "$CONFIG"
fi

echo "Detected default IP: $DEFAULT_IP"

# Generate runtime config with the real IP injected
sed "s/^webrtcAdditionalHosts: \[\]/webrtcAdditionalHosts:\n  - $DEFAULT_IP/" "$CONFIG" > "$RUNTIME_CONFIG"

exec /opt/mx/bin/mediamtx "$RUNTIME_CONFIG"
