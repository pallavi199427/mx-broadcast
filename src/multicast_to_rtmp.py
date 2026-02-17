#!/usr/bin/env python3
"""
MX Uplink Service - Profile-Based File Control
Monitors active_profile.json for streaming configuration
"""
import json
import sys
import subprocess
import re
import select
import signal
import time
import os
from pathlib import Path
from datetime import datetime

# Regex for libx264/standard stats
STATS_REGEX = re.compile(
    r"frame=\s*(?P<frame>\d+).*?"
    r"fps=\s*(?P<fps>[\d\.]+).*?"
    r"bitrate=\s*(?P<bitrate>[\d\.]+)kbits/s.*?"
    r"speed=\s*(?P<speed>[\d\.]+)x"
)

def log(msg, log_handle=None):
    ts = datetime.now().isoformat(timespec="seconds")
    line = f"[{ts}] {msg}"
    print(line)
    if log_handle:
        log_handle.write(line + "\n")
        log_handle.flush()

def write_status(status_file, data):
    """Writes status atomically to local directory"""
    try:
        path = Path(status_file).resolve()
        temp = path.with_suffix(".tmp")
        payload = {
            "timestamp": datetime.now().isoformat() + "Z",
            "service": "mx-uplink",
            "type": "uplink",
            **data
        }
        with open(temp, "w") as f:
            json.dump(payload, f)
        os.replace(temp, path)
    except Exception:
        pass

# Global reference so SIGTERM handler can kill the child FFmpeg
_current_proc = None

def _sigterm_handler(signum, frame):
    """Kill the child FFmpeg on SIGTERM so it doesn't orphan."""
    if _current_proc is not None:
        try:
            _current_proc.terminate()
        except Exception:
            pass
    sys.exit(0)

signal.signal(signal.SIGTERM, _sigterm_handler)

LOG_MAX_BYTES = 10 * 1024 * 1024  # 10 MB

def maybe_rotate_log(log_path):
    """Rotate log file if it exceeds LOG_MAX_BYTES."""
    try:
        if log_path.stat().st_size > LOG_MAX_BYTES:
            os.replace(log_path, log_path.with_suffix(".log.1"))
    except FileNotFoundError:
        pass

def main():
    if len(sys.argv) != 2:
        print("Usage: multicast_to_rtmp.py <base_dir>")
        print("  Example: multicast_to_rtmp.py /opt/mx")
        sys.exit(1)

    base_dir = Path(sys.argv[1])
    active_profile_path = base_dir / "config" / "active_profile.json"
    plumbing_path = base_dir / "config" / "plumbing.json"
    log_dir = base_dir / "logs"
    status_dir = base_dir / "status"
    
    # Create directories
    log_dir.mkdir(parents=True, exist_ok=True)
    status_dir.mkdir(parents=True, exist_ok=True)
    
    log_path = log_dir / "uplink_service.log"
    status_file = status_dir / "uplink_ch1_status.json"
    
    # Load plumbing config (static)
    with open(plumbing_path) as f:
        plumbing = json.load(f)
    
    multicast_ip = plumbing["multicast_ip"]
    multicast_port = plumbing["multicast_port"]
    vaapi_device = plumbing.get("vaapi_device", "/dev/dri/renderD128")
    
    with open(log_path, "a") as log_file:
        log("=== MX Uplink Service Started (Profile-Based Control) ===", log_file)
        log(f"Monitoring: {active_profile_path}", log_file)
        
        while True:
            # === WAITING STATE: Wait for active profile ===
            while not active_profile_path.exists():
                write_status(status_file, {
                    "state": "idle",
                    "message": "Waiting for active profile"
                })
                log("No active profile - waiting...", log_file)
                time.sleep(2)
            
            # === STREAMING STATE: Active profile exists ===
            try:
                # Load active profile
                with open(active_profile_path) as f:
                    profile = json.load(f)
                
                log(f"Active profile detected: {profile['name']}", log_file)
                
                # Extract streaming parameters from profile
                rtmp_url = profile["endpoint"]["rtmp_url"]
                bitrate = profile["quality"]["video_bitrate"]
                audio_bitrate = profile["quality"]["audio_bitrate"]
                preset = profile["quality"]["encoder_preset"]

                # Resolution from profile (optional)
                res = profile.get("resolution", {})
                width = res.get("width")
                height = res.get("height")

                # Keyframe interval: 2 seconds worth of frames (YouTube requires <= 4s)
                fps = profile.get("fps", 25)
                gop_size = str(fps * 2)

                input_url = (
                    f"udp://{multicast_ip}:{multicast_port}?"
                    "fifo_size=5000000&overrun_nonfatal=1&buffer_size=10000000"
                )

                # Build FFmpeg command (software libx264)
                # Note: VAAPI transcode pipeline doesn't work reliably on this hardware
                cmd = [
                    "/home/seithigal-youtube/bin/ffmpeg", "-hide_banner", "-nostdin", "-y", "-stats",
                    "-f", "mpegts", "-i", input_url,
                ]

                # Add scale filter if resolution is specified (software scaling)
                if width and height:
                    cmd += ["-vf", f"scale={width}:{height}"]

                cmd += [
                    "-c:v", "libx264", "-preset", preset,
                    "-b:v", bitrate, "-maxrate", bitrate, "-bufsize", "4M",
                    "-g", gop_size, "-keyint_min", gop_size,
                    "-c:a", "aac", "-b:a", audio_bitrate, "-ar", "48000",
                    "-f", "flv", rtmp_url
                ]
                
                log(f"Starting stream to: {profile['endpoint']['name']}", log_file)
                log(f"Command: {' '.join(cmd)}", log_file)
                
                # Start FFmpeg
                # stdout must be DEVNULL - leaving it as PIPE with no reader
                # causes the 64KB pipe buffer to fill and deadlock FFmpeg.
                # stderr is non-blocking via select so profile removal is
                # detected promptly even when FFmpeg produces no output.
                maybe_rotate_log(log_path)
                global _current_proc
                process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    text=True,
                    bufsize=1
                )
                _current_proc = process

                # Record start time
                start_time = time.time()

                write_status(status_file, {
                    "state": "streaming",
                    "profile_id": profile["profile_id"],
                    "profile_name": profile["name"],
                    "endpoint": profile["endpoint"]["name"],
                    "bitrate": bitrate,
                    "pid": process.pid,
                    "start_time": start_time
                })
                
                # Monitor FFmpeg process
                # Use select() with a 1s timeout so the profile-removal check
                # runs promptly even when FFmpeg produces no stderr output.
                # (A blocking readline() would stall here indefinitely.)
                last_stats = {}
                while process.poll() is None:
                    # Check if profile was deactivated
                    if not active_profile_path.exists():
                        log("Active profile removed - stopping stream", log_file)
                        process.terminate()
                        try:
                            process.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            process.kill()
                        break

                    # Non-blocking read of FFmpeg stats (1s timeout)
                    try:
                        ready, _, _ = select.select([process.stderr], [], [], 1.0)
                        if ready:
                            line = process.stderr.readline()
                            if line:
                                match = STATS_REGEX.search(line)
                                if match:
                                    last_stats = {
                                        "frame": int(match.group("frame")),
                                        "fps": float(match.group("fps")),
                                        "bitrate_kbps": float(match.group("bitrate")),
                                        "speed": float(match.group("speed"))
                                    }
                                    write_status(status_file, {
                                        "state": "streaming",
                                        "profile_id": profile["profile_id"],
                                        "profile_name": profile["name"],
                                        "pid": process.pid,
                                        "start_time": start_time,
                                        **last_stats
                                    })
                    except Exception:
                        pass
                
                # Process exited
                _current_proc = None
                returncode = process.returncode
                if returncode == 0:
                    log("Stream stopped normally", log_file)
                else:
                    log(f"FFmpeg exited with code {returncode}", log_file)
                    
                    # If profile still exists, this was a crash - restart
                    if active_profile_path.exists():
                        log("Profile still active - restarting in 5 seconds", log_file)
                        time.sleep(5)
                        continue
                
                write_status(status_file, {
                    "state": "stopped",
                    "message": "Stream ended"
                })
                
            except Exception as e:
                log(f"Error: {e}", log_file)
                write_status(status_file, {
                    "state": "error",
                    "message": str(e)
                })
                time.sleep(5)

if __name__ == "__main__":
    main()
