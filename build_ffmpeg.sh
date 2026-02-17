#!/bin/bash
#
# MX Broadcast - FFmpeg Build Script
# ===================================
# Compiles FFmpeg from source with DeckLink + VAAPI support.
#
# Usage:
#   sudo bash build_ffmpeg.sh
#   sudo bash build_ffmpeg.sh --sdk-path /path/to/sdk/Linux/include
#   sudo bash build_ffmpeg.sh --prefix /custom/install/path
#
# Options:
#   --sdk-path   Path to folder containing DeckLinkAPI.h (auto-detected if not given)
#   --prefix     Install location (default: ~/ffmpeg_build)
#   --version    FFmpeg version to download (default: 7.1)
#
# Prerequisites:
#   - Internet connection (downloads FFmpeg source + apt dependencies)
#   - Blackmagic DeckLink SDK (if not found, script will guide you step-by-step)
#   - Blackmagic Desktop Video driver (installed separately from blackmagicdesign.com)
#   - Ubuntu/Debian based system
#
# Build time: ~15-45 minutes depending on CPU
#

set -e

# --- Colors ---
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

log()  { echo -e "${GREEN}[FFMPEG BUILD]${NC} $1"; }
warn() { echo -e "${YELLOW}[FFMPEG WARN]${NC} $1"; }
err()  { echo -e "${RED}[FFMPEG ERROR]${NC} $1"; }

# --- Detect user ---
if [ "$EUID" -ne 0 ]; then
    err "This script must be run with sudo."
    echo "Usage: sudo bash build_ffmpeg.sh"
    exit 1
fi

BUILD_USER="${SUDO_USER:-$USER}"
if [ "$BUILD_USER" = "root" ]; then
    err "Cannot determine non-root user. Run with: sudo bash build_ffmpeg.sh"
    exit 1
fi
BUILD_HOME=$(eval echo "~$BUILD_USER")

# --- Parse arguments ---
PREFIX="$BUILD_HOME/ffmpeg_build"
FFMPEG_VERSION="7.1"
SOURCES_DIR="$BUILD_HOME/ffmpeg_sources"
SDK_PATH_OVERRIDE=""

while [[ $# -gt 0 ]]; do
    case $1 in
        --prefix)
            PREFIX="$2"
            shift 2
            ;;
        --version)
            FFMPEG_VERSION="$2"
            shift 2
            ;;
        --sdk-path)
            SDK_PATH_OVERRIDE="$2"
            shift 2
            ;;
        *)
            err "Unknown option: $1"
            echo "Usage: sudo bash build_ffmpeg.sh [--prefix /path] [--version 7.1] [--sdk-path /path/to/include]"
            exit 1
            ;;
    esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

log "Build user:     $BUILD_USER"
log "Install prefix: $PREFIX"
log "FFmpeg version: $FFMPEG_VERSION"
log "Sources dir:    $SOURCES_DIR"

# ============================================================
# 1. Find DeckLink SDK
# ============================================================
# Check if user passed --sdk-path
if [ -n "$SDK_PATH_OVERRIDE" ]; then
    if [ -f "$SDK_PATH_OVERRIDE/DeckLinkAPI.h" ]; then
        log "Using SDK path from --sdk-path: $SDK_PATH_OVERRIDE"
        SDK_PATH="$SDK_PATH_OVERRIDE"
    else
        err "--sdk-path was given but DeckLinkAPI.h not found in: $SDK_PATH_OVERRIDE"
        echo ""
        echo "  Make sure the path points to the folder CONTAINING DeckLinkAPI.h"
        echo "  Example: --sdk-path ~/sdk/Blackmagic DeckLink SDK 15.3/Linux/include"
        echo ""
        exit 1
    fi
fi

# Auto-detect if not specified via --sdk-path
if [ -z "$SDK_PATH" ]; then
    log "Auto-detecting DeckLink SDK headers..."
    for candidate in \
        "$SCRIPT_DIR/sdk/decklink-include" \
        /usr/include \
        /usr/local/include \
        "$BUILD_HOME"/sdk/*/Linux/include \
        "$BUILD_HOME"/SDK/*/Linux/include \
        "$BUILD_HOME"/decklink-sdk/*/Linux/include \
        "$BUILD_HOME"/DeckLink_SDK/*/Linux/include; do
        if [ -f "$candidate/DeckLinkAPI.h" ]; then
            SDK_PATH="$candidate"
            break
        fi
    done
fi

if [ -z "$SDK_PATH" ]; then
    echo ""
    echo -e "${RED}============================================================${NC}"
    echo -e "${RED}  DeckLink SDK Not Found${NC}"
    echo -e "${RED}============================================================${NC}"
    echo ""
    echo -e "  FFmpeg needs the Blackmagic DeckLink SDK headers to compile"
    echo -e "  with SDI card support (--enable-decklink)."
    echo ""
    echo -e "  ${YELLOW}NOTE: You also need the Desktop Video driver installed separately.${NC}"
    echo -e "  ${YELLOW}The driver makes the DeckLink card work. The SDK gives FFmpeg the headers.${NC}"
    echo -e "  ${YELLOW}Download both from: blackmagicdesign.com/support${NC}"
    echo ""
    echo -e "${CYAN}  STEP 1: Download the SDK${NC}"
    echo -e "  ─────────────────────────"
    echo -e "  Go to: ${GREEN}https://www.blackmagicdesign.com/developer/product/capture-and-playback${NC}"
    echo -e "  Look for: ${YELLOW}Desktop Video SDK${NC} (NOT Desktop Video - the SDK!)"
    echo -e "  Download the Linux version (it's a .tar.gz file, ~30MB)"
    echo ""
    echo -e "${CYAN}  STEP 2: Extract the SDK${NC}"
    echo -e "  ─────────────────────────"
    echo -e "  Once downloaded, extract it to your home folder:"
    echo ""
    echo -e "    ${GREEN}mkdir -p $BUILD_HOME/sdk${NC}"
    echo -e "    ${GREEN}tar xzf Blackmagic_DeckLink_SDK_*.tar.gz -C $BUILD_HOME/sdk/${NC}"
    echo ""
    echo -e "  After extracting, you should have a folder structure like:"
    echo -e "    $BUILD_HOME/sdk/Blackmagic DeckLink SDK 15.3/"
    echo -e "        └── Linux/"
    echo -e "            └── include/"
    echo -e "                ├── ${YELLOW}DeckLinkAPI.h${NC}        <-- this is the key file"
    echo -e "                ├── DeckLinkAPIDispatch.cpp"
    echo -e "                ├── DeckLinkAPITypes.h"
    echo -e "                └── ... (other headers)"
    echo ""
    echo -e "${CYAN}  STEP 3: (Alternative) Copy headers system-wide${NC}"
    echo -e "  ──────────────────────────────────────────────────"
    echo -e "  Instead of step 2, you can copy the headers to /usr/include:"
    echo ""
    echo -e "    ${GREEN}sudo cp sdk/Blackmagic\\ DeckLink\\ SDK\\ */Linux/include/* /usr/include/${NC}"
    echo ""
    echo -e "${CYAN}  STEP 4: Run this script again${NC}"
    echo -e "  ──────────────────────────────"
    echo -e "  After placing the SDK, just run:"
    echo ""
    echo -e "    ${GREEN}sudo bash $0${NC}"
    echo ""
    echo -e "  The script will auto-detect the SDK and continue the build."
    echo ""
    echo -e "  ${YELLOW}Already downloaded the SDK somewhere else?${NC}"
    echo -e "  You can pass the path directly:"
    echo ""
    echo -e "    ${GREEN}sudo bash $0 --sdk-path /path/to/Linux/include${NC}"
    echo ""
    echo -e "${RED}============================================================${NC}"
    exit 1
fi
log "DeckLink SDK found: $SDK_PATH"

# ============================================================
# 2. Install build dependencies
# ============================================================
log "Installing build dependencies..."
apt-get update -qq

apt-get install -y -qq \
    build-essential \
    cmake \
    git \
    nasm \
    yasm \
    pkg-config \
    libx264-dev \
    libx265-dev \
    libfdk-aac-dev \
    libopus-dev \
    libvpx-dev \
    libdav1d-dev \
    libass-dev \
    libfreetype-dev \
    libmp3lame-dev \
    libvorbis-dev \
    libgnutls28-dev \
    libaom-dev \
    libva-dev \
    vainfo \
    > /dev/null 2>&1

# Try to install Intel VAAPI driver (may not exist on all systems)
apt-get install -y -qq intel-media-va-driver 2>/dev/null || \
    apt-get install -y -qq intel-media-va-driver-non-free 2>/dev/null || \
    warn "Intel VAAPI driver not installed (may not be needed for your GPU)"

log "Dependencies installed."

# ============================================================
# 3. Download FFmpeg source
# ============================================================
mkdir -p "$SOURCES_DIR"

FFMPEG_TAR="ffmpeg-${FFMPEG_VERSION}.tar.xz"
FFMPEG_URL="https://ffmpeg.org/releases/${FFMPEG_TAR}"
FFMPEG_SRC="$SOURCES_DIR/ffmpeg-${FFMPEG_VERSION}"

if [ -d "$FFMPEG_SRC" ]; then
    log "FFmpeg source already exists at $FFMPEG_SRC"
else
    log "Downloading FFmpeg ${FFMPEG_VERSION}..."
    cd "$SOURCES_DIR"
    if [ ! -f "$FFMPEG_TAR" ]; then
        wget -q --show-progress "$FFMPEG_URL" -O "$FFMPEG_TAR" || {
            err "Failed to download FFmpeg from $FFMPEG_URL"
            echo "  You can manually download and place the tarball at: $SOURCES_DIR/$FFMPEG_TAR"
            exit 1
        }
    fi
    log "Extracting..."
    tar xf "$FFMPEG_TAR"
    log "FFmpeg source ready."
fi

# ============================================================
# 4. Configure FFmpeg
# ============================================================
cd "$FFMPEG_SRC"
mkdir -p "$PREFIX"

log "Configuring FFmpeg..."
log "  This may take a minute..."

PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig:$PKG_CONFIG_PATH" \
./configure \
    --prefix="$PREFIX" \
    --enable-gpl \
    --enable-nonfree \
    --enable-gnutls \
    --enable-vaapi \
    --enable-decklink \
    --enable-libx264 \
    --enable-libx265 \
    --enable-libaom \
    --enable-libfdk-aac \
    --enable-libopus \
    --enable-libvpx \
    --enable-libdav1d \
    --enable-libass \
    --enable-libfreetype \
    --enable-libmp3lame \
    --enable-libvorbis \
    --extra-cflags="-I${SDK_PATH}" \
    --extra-cxxflags="-I${SDK_PATH}" \
    --extra-ldflags="-L${PREFIX}/lib" \
    2>&1 | tail -5

if [ ${PIPESTATUS[0]} -ne 0 ]; then
    err "FFmpeg configure failed! Check the output above."
    exit 1
fi
log "Configure complete."

# ============================================================
# 5. Compile FFmpeg
# ============================================================
NPROC=$(nproc)
log "Compiling FFmpeg with $NPROC threads..."
log "  This will take 15-45 minutes..."

make -j"$NPROC" 2>&1 | tail -3

if [ ${PIPESTATUS[0]} -ne 0 ]; then
    err "FFmpeg compilation failed!"
    exit 1
fi

log "Installing to $PREFIX..."
make install 2>&1 | tail -3

# ============================================================
# 6. Create symlink in user's bin
# ============================================================
USER_BIN="$BUILD_HOME/bin"
mkdir -p "$USER_BIN"

# Symlink ffmpeg and ffprobe
ln -sf "$PREFIX/bin/ffmpeg" "$USER_BIN/ffmpeg"
ln -sf "$PREFIX/bin/ffprobe" "$USER_BIN/ffprobe"
chown -h "$BUILD_USER:$BUILD_USER" "$USER_BIN/ffmpeg" "$USER_BIN/ffprobe"

log "Symlinks created:"
log "  $USER_BIN/ffmpeg -> $PREFIX/bin/ffmpeg"
log "  $USER_BIN/ffprobe -> $PREFIX/bin/ffprobe"

# ============================================================
# 7. Verify build
# ============================================================
FFMPEG_BIN="$PREFIX/bin/ffmpeg"
log "Verifying build..."

BUILDCONF=$("$FFMPEG_BIN" -hide_banner -buildconf 2>/dev/null || true)
MISSING=""
echo "$BUILDCONF" | grep -q "enable-decklink" || MISSING="$MISSING --enable-decklink"
echo "$BUILDCONF" | grep -q "enable-vaapi"    || MISSING="$MISSING --enable-vaapi"
echo "$BUILDCONF" | grep -q "enable-libx264"  || MISSING="$MISSING --enable-libx264"
echo "$BUILDCONF" | grep -q "enable-libopus"  || MISSING="$MISSING --enable-libopus"

if [ -n "$MISSING" ]; then
    warn "Build completed but missing flags:$MISSING"
    warn "Some features may not work. Check configure output for errors."
else
    log "All required capabilities verified!"
fi

# Show version
"$FFMPEG_BIN" -version 2>/dev/null | head -1

# ============================================================
# Summary
# ============================================================
echo ""
echo -e "${CYAN}============================================${NC}"
echo -e "${CYAN}  FFmpeg Build Complete                     ${NC}"
echo -e "${CYAN}============================================${NC}"
echo ""
echo -e "  FFmpeg:    ${GREEN}$FFMPEG_BIN${NC}"
echo -e "  Symlink:   ${GREEN}$USER_BIN/ffmpeg${NC}"
echo -e "  Version:   $FFMPEG_VERSION"
echo -e "  DeckLink:  $SDK_PATH"
echo -e "  VAAPI:     enabled"
echo ""
echo -e "  To use: $USER_BIN/ffmpeg -version"
echo ""
