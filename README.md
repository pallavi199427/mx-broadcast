# MX Broadcast System

SDI-to-cloud live broadcast system. Captures SDI video from a Blackmagic DeckLink card, distributes via multicast, and streams to YouTube/Facebook via RTMP.

## Architecture

```
[SDI Card (DeckLink)]
       |
       | h264_vaapi encode, QP=20
       v
[UDP Multicast 239.20.0.10:5000]
       |
       +---> [mx-bridge] ---> [MediaMTX :8554] ---> [WebRTC :8889]  (browser preview)
       |         copy video, Opus audio
       |
       +---> [mx-uplink] ---> [YouTube/Facebook RTMP]
                 libx264 transcode
```

## Quick Start

```bash
# Deploy to a fresh machine (requires sudo)
sudo bash deploy.sh
```

The deploy script handles everything:
- Installs system dependencies (Apache, Python, Flask)
- Copies source, config, frontend, systemd services
- Auto-downloads mediamtx binary (if not bundled)
- Auto-builds sentinel-probe from source (DeckLink SDK headers included)
- Detects FFmpeg (offers to build from source if missing)
- Detects machine IP and updates frontend config
- Enables and starts all services

## Prerequisites

| Dependency | Required | How to get |
|-----------|----------|------------|
| Ubuntu/Debian | Yes | Base OS |
| Blackmagic Desktop Video driver | Yes | [blackmagicdesign.com/support](https://www.blackmagicdesign.com/support) |
| FFmpeg (with DeckLink + VAAPI) | Yes | `sudo bash build_ffmpeg.sh` (included) |
| DeckLink SDK headers | Bundled | Included in `sdk/decklink-include/` |

### Building FFmpeg

FFmpeg must be compiled from source with DeckLink and VAAPI support. Use the included build script:

```bash
sudo bash build_ffmpeg.sh
```

This will:
1. Install all build dependencies via apt
2. Use the bundled DeckLink SDK headers (or auto-detect system-installed ones)
3. Download FFmpeg 7.1 source
4. Configure with: decklink, vaapi, libx264, libx265, libaom, libfdk-aac, libopus, libvpx, libdav1d, libass, libfreetype, libmp3lame, libvorbis, gnutls
5. Compile and install to `~/ffmpeg_build/`
6. Create symlinks at `~/bin/ffmpeg` and `~/bin/ffprobe`

Options:
```bash
sudo bash build_ffmpeg.sh --prefix /custom/path    # Custom install location
sudo bash build_ffmpeg.sh --version 7.1            # FFmpeg version
sudo bash build_ffmpeg.sh --sdk-path /path/to/sdk  # Custom DeckLink SDK path
```

## Repo Structure

```
mx-broadcast/
  deploy.sh                    # Main deployment script
  build_ffmpeg.sh              # FFmpeg build-from-source script
  .gitignore                   # Excludes binaries (mediamtx, sentinel-probe)
  sdk/
    decklink-include/          # Blackmagic DeckLink SDK headers (384KB)
  src/
    sdi_to_multicast.py        # SDI ingest service
    multicast_to_rtmp.py       # RTMP uplink service
    bridge.sh                  # Multicast-to-RTSP bridge
    mx_monitor.py              # Dashboard API & telemetry
    config_api_server.py       # Config API (Flask, port 5001)
    start_mediamtx.sh          # MediaMTX launcher
    sentinel-probe/            # DeckLink SDI signal detector (C++)
      SentinelProbe.cpp        # Source code
      platform.h / platform.cpp # SDK platform helpers
      Makefile                 # Build: make SDK_PATH=/path/to/include
  config/
    plumbing.json              # Multicast IP, ports, paths
    user_config.json           # User preferences
    mediamtx.yml               # MediaMTX config
    profiles/                  # Stream profiles (youtube, facebook)
    quality/                   # Quality presets (high, medium, low)
    resolutions/               # Resolution presets (fhd, hd)
    endpoints/                 # RTMP endpoint definitions
  www/
    index.html                 # Dashboard UI
    js/app.js                  # Application logic
    js/api.js                  # API client
    css/style.css              # Dark theme styles
  systemd/
    mx-ingest.service          # SDI capture service
    mx-bridge.service          # Audio transcode bridge
    mx-mediamtx.service        # WebRTC/RTSP server
    mx-uplink.service          # RTMP streaming service
    mx-monitor.service         # Dashboard API
    mx-config-api.service      # Config API
```

## Deployed Layout

After `deploy.sh` runs, files are installed to:

| Location | Contents |
|----------|----------|
| `/opt/mx/src/` | Backend Python/Shell services |
| `/opt/mx/config/` | Configuration files |
| `/opt/mx/bin/` | Binaries (mediamtx, sentinel-probe) |
| `/opt/mx/status/` | Live status JSON files |
| `/opt/mx/logs/` | Service logs |
| `/opt/mx/db/` | SQLite database |
| `/var/www/html/` | Frontend (served by Apache on port 80) |

## Services

| Service | Port | Purpose |
|---------|------|---------|
| mx-ingest | - | SDI capture -> multicast (h264_vaapi) |
| mx-bridge | - | Multicast -> RTSP (video copy, Opus audio) |
| mx-mediamtx | 8554, 8889 | RTSP + WebRTC server |
| mx-uplink | - | Multicast -> YouTube/Facebook RTMP |
| mx-monitor | 8080 | Dashboard API & telemetry |
| mx-config-api | 5001 | Config management API |
| Apache | 80 | Web dashboard |

## API Endpoints

### mx-monitor (port 8080)

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/health` | System health (CPU, memory, services) |
| GET | `/api/profiles` | List stream profiles |
| GET | `/api/stream/status` | Current stream status |
| POST | `/api/stream/start` | Start streaming `{profile_id}` |
| POST | `/api/stream/stop` | Stop streaming |
| POST | `/api/profiles/{id}/update` | Update profile settings |

### mx-config-api (port 5001)

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/config` | Full config |
| POST | `/api/destination/add` | Add destination |
| PUT | `/api/destination/update/{id}` | Update destination |
| DELETE | `/api/destination/delete/{id}` | Delete destination |

## Service Management

```bash
# Check all services
systemctl status mx-ingest mx-bridge mx-mediamtx mx-uplink mx-monitor mx-config-api

# Restart a service
sudo systemctl restart mx-uplink

# View live logs
journalctl -u mx-uplink -f

# Check status files
cat /opt/mx/status/uplink_ch1_status.json | python3 -m json.tool
```

## How Streaming Works

1. User selects a profile and clicks GO LIVE in the dashboard
2. `mx_monitor.py` writes profile to `/opt/mx/config/active_profile.json`
3. `multicast_to_rtmp.py` detects the file, reads settings, starts FFmpeg
4. FFmpeg reads multicast UDP, encodes with libx264, pushes to RTMP
5. Status written to `/opt/mx/status/uplink_ch1_status.json`
6. Dashboard polls `/api/stream/status` every 2s, shows LIVE + stats
7. On STOP, `active_profile.json` is deleted, FFmpeg process killed
