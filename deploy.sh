#!/bin/bash
#
# MX Broadcast System - Deployment Script
# Usage: sudo bash deploy.sh
#
# Deploys the entire MX broadcast system from this repo to a fresh machine.
# Handles: dependencies, file copy, IP detection, FFmpeg detection,
#          systemd services, permissions, and startup.
#

set -e

# --- Colors ---
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

log()  { echo -e "${GREEN}[MX]${NC} $1"; }
warn() { echo -e "${YELLOW}[MX WARN]${NC} $1"; }
err()  { echo -e "${RED}[MX ERROR]${NC} $1"; }

# --- Pre-checks ---
if [ "$EUID" -ne 0 ]; then
    err "This script must be run with sudo."
    echo "Usage: sudo bash deploy.sh"
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
log "Source directory: $SCRIPT_DIR"

# --- Detect user ---
DEPLOY_USER="${SUDO_USER:-$USER}"
if [ "$DEPLOY_USER" = "root" ]; then
    err "Cannot determine non-root user. Run with: sudo bash deploy.sh"
    exit 1
fi
DEPLOY_HOME=$(eval echo "~$DEPLOY_USER")
log "Deploy user: $DEPLOY_USER (home: $DEPLOY_HOME)"

# --- Detect machine IP ---
MACHINE_IP=$(hostname -I | awk '{print $1}')
if [ -z "$MACHINE_IP" ]; then
    warn "Could not auto-detect IP. Using 127.0.0.1"
    MACHINE_IP="127.0.0.1"
fi
log "Machine IP: $MACHINE_IP"

# --- Detect FFmpeg ---
FFMPEG_PATH=""
# Check common locations
for candidate in \
    "$DEPLOY_HOME/bin/ffmpeg" \
    "/usr/local/bin/ffmpeg" \
    "/usr/bin/ffmpeg" \
    "/snap/bin/ffmpeg"; do
    if [ -x "$candidate" ]; then
        FFMPEG_PATH="$candidate"
        break
    fi
done
# Fallback: search PATH
if [ -z "$FFMPEG_PATH" ]; then
    FFMPEG_PATH=$(which ffmpeg 2>/dev/null || true)
fi
NEED_FFMPEG_BUILD=false
if [ -z "$FFMPEG_PATH" ]; then
    warn "FFmpeg not found!"
    NEED_FFMPEG_BUILD=true
else
    log "FFmpeg found: $FFMPEG_PATH"
    # Verify required capabilities
    FFMPEG_CAPS=$("$FFMPEG_PATH" -hide_banner -buildconf 2>/dev/null || true)
    MISSING=""
    echo "$FFMPEG_CAPS" | grep -q "enable-decklink" || MISSING="$MISSING --enable-decklink"
    echo "$FFMPEG_CAPS" | grep -q "enable-vaapi"    || MISSING="$MISSING --enable-vaapi"
    if [ -n "$MISSING" ]; then
        warn "FFmpeg is missing required build flags:$MISSING"
        NEED_FFMPEG_BUILD=true
    else
        log "FFmpeg capabilities verified (decklink + vaapi)"
    fi
fi

if [ "$NEED_FFMPEG_BUILD" = true ]; then
    if [ -f "$SCRIPT_DIR/build_ffmpeg.sh" ]; then
        echo ""
        echo -e "  ${YELLOW}FFmpeg needs to be compiled from source with DeckLink + VAAPI support.${NC}"
        echo -e "  ${YELLOW}This will take 15-45 minutes.${NC}"
        echo ""
        read -p "  Build FFmpeg now? [y/N] " -n 1 -r
        echo ""
        if [[ $REPLY =~ ^[Yy]$ ]]; then
            log "Building FFmpeg from source..."
            bash "$SCRIPT_DIR/build_ffmpeg.sh" --prefix "$DEPLOY_HOME/ffmpeg_build"
            FFMPEG_PATH="$DEPLOY_HOME/bin/ffmpeg"
            if [ ! -x "$FFMPEG_PATH" ]; then
                err "FFmpeg build failed! Check output above."
                exit 1
            fi
            log "FFmpeg built successfully: $FFMPEG_PATH"
        else
            err "FFmpeg is required. You can build it later with:"
            echo "  sudo bash $SCRIPT_DIR/build_ffmpeg.sh"
            exit 1
        fi
    else
        err "FFmpeg not available and build_ffmpeg.sh not found!"
        echo ""
        echo "  FFmpeg must be compiled from source with DeckLink + VAAPI support."
        echo "  See build_ffmpeg.sh in the mx-broadcast repo."
        echo ""
        exit 1
    fi
fi

# ============================================================
# 1. Install system dependencies
# ============================================================
log "Installing system dependencies..."
apt-get update -qq
apt-get install -y -qq apache2 python3 python3-pip python3-psutil jq > /dev/null 2>&1

# Install Python packages for config API
pip3 install flask flask-cors --break-system-packages 2>/dev/null || pip3 install flask flask-cors 2>/dev/null || true
log "Dependencies installed."

# ============================================================
# 2. Create /opt/mx directory structure
# ============================================================
log "Creating /opt/mx/ directory structure..."
mkdir -p /opt/mx/{src,config/profiles,config/quality,config/resolutions,config/endpoints,status,logs,db,bin}

# ============================================================
# 3. Copy backend source files
# ============================================================
log "Copying backend source files to /opt/mx/src/..."
cp "$SCRIPT_DIR/src/mx_monitor.py"        /opt/mx/src/
cp "$SCRIPT_DIR/src/multicast_to_rtmp.py"  /opt/mx/src/
cp "$SCRIPT_DIR/src/sdi_to_multicast.py"   /opt/mx/src/
cp "$SCRIPT_DIR/src/bridge.sh"             /opt/mx/src/
cp "$SCRIPT_DIR/src/config_api_server.py"  /opt/mx/src/
cp "$SCRIPT_DIR/src/start_mediamtx.sh"   /opt/mx/src/

chmod +x /opt/mx/src/*.py /opt/mx/src/*.sh

# ============================================================
# 4. Copy configuration files
# ============================================================
log "Copying configuration files to /opt/mx/config/..."
cp "$SCRIPT_DIR/config/plumbing.json"     /opt/mx/config/
cp "$SCRIPT_DIR/config/user_config.json"  /opt/mx/config/
cp "$SCRIPT_DIR/config/mediamtx.yml"      /opt/mx/config/
if [ -f "$SCRIPT_DIR/config/mediamtx_runtime.yml" ]; then
    cp "$SCRIPT_DIR/config/mediamtx_runtime.yml" /opt/mx/config/
fi

cp "$SCRIPT_DIR/config/profiles/"*.json   /opt/mx/config/profiles/
cp "$SCRIPT_DIR/config/quality/"*.json    /opt/mx/config/quality/
cp "$SCRIPT_DIR/config/resolutions/"*.json /opt/mx/config/resolutions/
cp "$SCRIPT_DIR/config/endpoints/"*.json  /opt/mx/config/endpoints/

# Make profiles dir writable (UI edits profiles at runtime)
chmod 777 /opt/mx/config/profiles
chmod 666 /opt/mx/config/profiles/*.json

# ============================================================
# 5. Copy frontend files
# ============================================================
log "Copying frontend files to /var/www/html/..."
mkdir -p /var/www/html/{js,css}
cp "$SCRIPT_DIR/www/index.html"     /var/www/html/
cp "$SCRIPT_DIR/www/js/app.js"      /var/www/html/js/
cp "$SCRIPT_DIR/www/js/api.js"      /var/www/html/js/
cp "$SCRIPT_DIR/www/css/style.css"  /var/www/html/css/

# Create status symlink for Apache to serve status JSON
if [ ! -L "/var/www/html/status" ]; then
    ln -sf /opt/mx/status /var/www/html/status
    log "Created symlink: /var/www/html/status -> /opt/mx/status"
fi

# ============================================================
# 6. Replace hardcoded IP in frontend files
# ============================================================
PLACEHOLDER_IP="115.112.70.85"
if [ "$MACHINE_IP" != "$PLACEHOLDER_IP" ]; then
    log "Replacing IP $PLACEHOLDER_IP -> $MACHINE_IP in frontend files..."
    sed -i "s/$PLACEHOLDER_IP/$MACHINE_IP/g" /var/www/html/js/api.js
    sed -i "s/$PLACEHOLDER_IP/$MACHINE_IP/g" /var/www/html/js/app.js
else
    log "IP matches placeholder, no replacement needed."
fi

# ============================================================
# 7. Fix FFmpeg path in source files
# ============================================================
# The source files may have a hardcoded ffmpeg path - replace with detected one
HARDCODED_FFMPEG="/home/seithigal-youtube/bin/ffmpeg"
if [ "$FFMPEG_PATH" != "$HARDCODED_FFMPEG" ]; then
    log "Replacing FFmpeg path: $HARDCODED_FFMPEG -> $FFMPEG_PATH"
    sed -i "s|$HARDCODED_FFMPEG|$FFMPEG_PATH|g" /opt/mx/src/multicast_to_rtmp.py
    sed -i "s|$HARDCODED_FFMPEG|$FFMPEG_PATH|g" /opt/mx/src/sdi_to_multicast.py
    sed -i "s|$HARDCODED_FFMPEG|$FFMPEG_PATH|g" /opt/mx/src/bridge.sh
else
    log "FFmpeg path matches, no replacement needed."
fi

# ============================================================
# 8. Copy binaries
# ============================================================
MEDIAMTX_VERSION="v1.16.0"
if [ -f "$SCRIPT_DIR/bin/mediamtx" ]; then
    log "Copying mediamtx binary from repo..."
    cp "$SCRIPT_DIR/bin/mediamtx" /opt/mx/bin/
    chmod +x /opt/mx/bin/mediamtx
elif [ -x /opt/mx/bin/mediamtx ]; then
    log "mediamtx already installed at /opt/mx/bin/mediamtx"
else
    log "Downloading mediamtx ${MEDIAMTX_VERSION}..."
    # Detect architecture
    ARCH=$(uname -m)
    case "$ARCH" in
        x86_64)  MTX_ARCH="amd64" ;;
        aarch64) MTX_ARCH="arm64v8" ;;
        armv7l)  MTX_ARCH="armv7" ;;
        *)       MTX_ARCH="amd64" ;;
    esac
    MTX_URL="https://github.com/bluenviron/mediamtx/releases/download/${MEDIAMTX_VERSION}/mediamtx_${MEDIAMTX_VERSION}_linux_${MTX_ARCH}.tar.gz"
    MTX_TMP=$(mktemp -d)
    wget -q --show-progress "$MTX_URL" -O "$MTX_TMP/mediamtx.tar.gz" && \
        tar xzf "$MTX_TMP/mediamtx.tar.gz" -C "$MTX_TMP" && \
        cp "$MTX_TMP/mediamtx" /opt/mx/bin/ && \
        chmod +x /opt/mx/bin/mediamtx && \
        log "mediamtx ${MEDIAMTX_VERSION} downloaded and installed." || \
        err "Failed to download mediamtx. Install manually to /opt/mx/bin/mediamtx"
    rm -rf "$MTX_TMP"
fi

if [ -f "$SCRIPT_DIR/bin/sentinel-probe" ]; then
    log "Copying pre-compiled sentinel-probe..."
    cp "$SCRIPT_DIR/bin/sentinel-probe" /opt/mx/bin/
    chmod +x /opt/mx/bin/sentinel-probe
fi

# Build sentinel-probe from source if binary not available or wrong architecture
if [ ! -x /opt/mx/bin/sentinel-probe ] || ! /opt/mx/bin/sentinel-probe --json >/dev/null 2>&1; then
    log "Building sentinel-probe from source..."
    SDK_FOUND=""
    for sp in "$SCRIPT_DIR/sdk/decklink-include" /usr/include /usr/local/include "$DEPLOY_HOME"/sdk/*/Linux/include; do
        if [ -f "$sp/DeckLinkAPI.h" ]; then
            SDK_FOUND="$sp"
            break
        fi
    done
    if [ -n "$SDK_FOUND" ]; then
        log "DeckLink SDK found: $SDK_FOUND"
        (cd "$SCRIPT_DIR/src/sentinel-probe" && make clean && make SDK_PATH="$SDK_FOUND") && \
            cp "$SCRIPT_DIR/src/sentinel-probe/sentinel-probe" /opt/mx/bin/ && \
            chmod +x /opt/mx/bin/sentinel-probe && \
            log "sentinel-probe built successfully" || \
            warn "sentinel-probe build failed. SDI input won't work."
    else
        warn "DeckLink SDK not found. sentinel-probe not built (SDI input won't work)"
        warn "Install DeckLink SDK and re-run deploy, or build manually:"
        warn "  cd $SCRIPT_DIR/src/sentinel-probe && make SDK_PATH=/path/to/sdk/Linux/include"
    fi
fi

# ============================================================
# 9. Install systemd services
# ============================================================
log "Installing systemd services..."
for svc_file in "$SCRIPT_DIR/systemd/"*.service; do
    svc_name=$(basename "$svc_file")
    # Replace __USER__ placeholder with actual user
    sed "s/__USER__/$DEPLOY_USER/g" "$svc_file" > "/etc/systemd/system/$svc_name"
    log "  Installed: $svc_name"
done

# ============================================================
# 10. Set permissions
# ============================================================
log "Setting file permissions..."
# Backend owned by deploy user
chown -R "$DEPLOY_USER:$DEPLOY_USER" /opt/mx/src
chown -R "$DEPLOY_USER:$DEPLOY_USER" /opt/mx/config
chown -R "$DEPLOY_USER:$DEPLOY_USER" /opt/mx/status
chown -R "$DEPLOY_USER:$DEPLOY_USER" /opt/mx/logs
chown -R "$DEPLOY_USER:$DEPLOY_USER" /opt/mx/db

# Runtime directories writable by deploy user
chmod 777 /opt/mx/status /opt/mx/db /opt/mx/logs
chmod 777 /opt/mx/config

# Frontend owned by www-data
chown -R www-data:www-data /var/www/html/

# Binaries owned by root
chown root:root /opt/mx/bin/*

# ============================================================
# 11. Initialize status files
# ============================================================
log "Initializing status files..."
for status_file in ingest_ch1_status bridge_ch1_status uplink_ch1_status; do
    if [ ! -f "/opt/mx/status/${status_file}.json" ]; then
        echo '{"state":"stopped"}' > "/opt/mx/status/${status_file}.json"
        chown "$DEPLOY_USER:$DEPLOY_USER" "/opt/mx/status/${status_file}.json"
    fi
done

# ============================================================
# 12. Setup sudoers for uplink service control
# ============================================================
log "Setting up sudoers for uplink control..."
echo "$DEPLOY_USER ALL=(ALL) NOPASSWD: /usr/bin/systemctl restart mx-uplink, /usr/bin/systemctl stop mx-uplink" > /etc/sudoers.d/mx-uplink
chmod 440 /etc/sudoers.d/mx-uplink

# ============================================================
# 13. Enable and start services
# ============================================================
log "Reloading systemd and enabling services..."
systemctl daemon-reload

SERVICES="mx-ingest mx-mediamtx mx-bridge mx-uplink mx-monitor mx-config-api"
for svc in $SERVICES; do
    systemctl enable "$svc" 2>/dev/null || true
done

# Enable Apache
systemctl enable apache2 2>/dev/null || true
systemctl restart apache2

# Start services in order
log "Starting services..."
systemctl restart mx-ingest || warn "mx-ingest failed to start (may need DeckLink hardware)"
sleep 1
systemctl restart mx-mediamtx || warn "mx-mediamtx failed to start"
sleep 1
systemctl restart mx-bridge || warn "mx-bridge failed to start"
sleep 1
systemctl restart mx-uplink || warn "mx-uplink failed to start"
sleep 1
systemctl restart mx-monitor || warn "mx-monitor failed to start"
sleep 1
systemctl restart mx-config-api || warn "mx-config-api failed to start"

# ============================================================
# 14. Summary
# ============================================================
echo ""
echo -e "${CYAN}============================================${NC}"
echo -e "${CYAN}  MX Broadcast System - Deployment Complete ${NC}"
echo -e "${CYAN}============================================${NC}"
echo ""
echo -e "  Dashboard:    ${GREEN}http://$MACHINE_IP/${NC}"
echo -e "  Monitor API:  ${GREEN}http://$MACHINE_IP:8080${NC}"
echo -e "  Config API:   ${GREEN}http://$MACHINE_IP:5001${NC}"
echo -e "  WebRTC:       ${GREEN}http://$MACHINE_IP:8889${NC}"
echo -e "  RTSP:         ${GREEN}rtsp://$MACHINE_IP:8554${NC}"
echo ""
echo -e "  Deploy User:  $DEPLOY_USER"
echo -e "  FFmpeg:       $FFMPEG_PATH"
echo -e "  Machine IP:   $MACHINE_IP"
echo ""

# Show service status
echo -e "${CYAN}Service Status:${NC}"
for svc in $SERVICES apache2; do
    status=$(systemctl is-active "$svc" 2>/dev/null || echo "unknown")
    if [ "$status" = "active" ]; then
        echo -e "  ${GREEN}●${NC} $svc: $status"
    else
        echo -e "  ${RED}●${NC} $svc: $status"
    fi
done

echo ""
log "Done! Open http://$MACHINE_IP/ in your browser."
