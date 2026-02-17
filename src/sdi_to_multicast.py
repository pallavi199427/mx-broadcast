#!/usr/bin/env python3
import json
import sys
import subprocess
import time
import os
import signal
from pathlib import Path
from datetime import datetime, timezone

# --- FORMAT MAPPING ---
FORMAT_MAP = {
    "625i50 PAL":     {"code": "pal",  "fps": 50},
    "720p50":         {"code": "Hp50", "fps": 50},
    "1080i50":        {"code": "Hi50", "fps": 50},
    "1080p25":        {"code": "Hp25", "fps": 25},
    "1080p50":        {"code": "Hp50", "fps": 50},
    "525i59.94 NTSC": {"code": "ntsc", "fps": 60},
    "720p59.94":      {"code": "Hp60", "fps": 60},
    "1080i59.94":     {"code": "Hi59", "fps": 60},
    "1080p29.97":     {"code": "Hp29", "fps": 30},
    "1080p59.94":     {"code": "Hp60", "fps": 60},
}

def log(msg, log_handle):
    ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
    line = f"[{ts}Z] {msg}"
    print(line)
    if log_handle:
        log_handle.write(line + "\n")
        log_handle.flush()

def write_status(cfg, data):
    """Writes status atomically to local directory"""
    try:
        path = Path(cfg["status_file"]).resolve()
        temp = path.with_suffix(".tmp")
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat() + "Z",
            "service": "mx-ingest",
            "type": "ingest",
            **data
        }
        with open(temp, "w") as f:
            json.dump(payload, f)
        os.replace(temp, path)
    except Exception:
        pass 

def load_configs(plumbing_path, user_config_path):
    with open(plumbing_path) as f:
        plumbing = json.load(f)
    with open(user_config_path) as f:
        user_config = json.load(f)
    return plumbing, user_config

# Global reference so SIGTERM handler can kill the child FFmpeg
_current_proc = None

def _sigterm_handler(signum, frame):
    """Kill the child FFmpeg on SIGTERM so it doesn't orphan and hold the DeckLink device."""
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
            rotated = log_path.with_suffix(".log.1")
            os.replace(log_path, rotated)
    except FileNotFoundError:
        pass

def main():
    if len(sys.argv) != 3:
        print("Usage: sdi_to_multicast.py <plumbing.json> <user_config.json>")
        sys.exit(1)

    plumbing_path = Path(sys.argv[1])
    user_config_path = Path(sys.argv[2])
    
    # Initial load
    try:
        plumbing, user_cfg = load_configs(plumbing_path, user_config_path)
    except Exception as e:
        print(f"FAILED TO LOAD CONFIG: {e}")
        sys.exit(1)

    log_dir = Path(plumbing["log_base_dir"])
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "ingest_ch1.log"
    
    status_dir = Path(plumbing["status_base_dir"])
    status_dir.mkdir(parents=True, exist_ok=True)
    status_file = status_dir / "ingest_ch1_status.json"

    # Internal reference for status writing
    internal_cfg = {"status_file": str(status_file)}

    with open(log_path, "a") as log_file:
        log("=== Ingest Service Starting (Watchdog Mode) ===", log_file)
        
        last_config_mtime = os.path.getmtime(user_config_path)
        
        while True:
            # 1. Wait for Signal
            probe_bin = Path(plumbing["sentinel_probe_path"]).resolve()
            input_device = None
            fmt_info = None
            raw_fmt = None

            log("Waiting for signal...", log_file)
            while True:
                # Check for config changes while waiting
                try:
                    current_mtime = os.path.getmtime(user_config_path)
                    if current_mtime > last_config_mtime:
                        log("Config change detected while waiting. Reloading...", log_file)
                        plumbing, user_cfg = load_configs(plumbing_path, user_config_path)
                        last_config_mtime = current_mtime
                except Exception:
                    pass

                try:
                    res = subprocess.run([str(probe_bin), "--json"], capture_output=True, text=True, timeout=5)
                    if res.returncode == 0:
                        data = json.loads(res.stdout)
                        if data and data[0]["inputs"][0]["signal_detected"]:
                            input_device = data[0]
                            raw_fmt = input_device["inputs"][0]["format"]
                            if raw_fmt in FORMAT_MAP:
                                fmt_info = FORMAT_MAP[raw_fmt]
                                log(f"Signal Locked: {raw_fmt}", log_file)
                                break
                            else:
                                log(f"Unsupported format detected: {raw_fmt}", log_file)
                except Exception as e:
                    log(f"Probe Error: {e}", log_file)
                
                write_status(internal_cfg, {"state": "waiting_for_signal"})
                time.sleep(2)

            # 2. Launch FFmpeg
            try:
                ch_cfg = user_cfg["channel_1"]["ingest"]
                w, h = ch_cfg["target_width"], ch_cfg["target_height"]
                qp = ch_cfg["quality_qp"]
                vaapi_dev = plumbing["vaapi_device"]
                m_ip = plumbing["multicast_ip"]
                m_port = plumbing["multicast_port"]

                filter_chain = f"format=nv12,bwdif=mode=1,scale={w}:{h},setsar=1,format=nv12,hwupload"
                
                cmd = [
                    "/home/seithigal-youtube/bin/ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", "warning",
                    "-init_hw_device", f"vaapi=va:{vaapi_dev}", "-filter_hw_device", "va",
                    "-f", "decklink", "-video_input", "sdi", "-audio_input", "embedded",
                    "-format_code", fmt_info["code"], "-i", input_device["name"],
                    "-filter_complex", filter_chain,
                    "-c:v", "h264_vaapi", "-profile:v", "high", "-level", "4.1",
                    "-qp", str(qp), "-g", str(fmt_info["fps"]), "-bf", "0", "-idr_interval", "1",
                    "-bsf:v", "dump_extra=freq=keyframe",
                    "-c:a", "aac", "-ar", "48000", "-b:a", "192k",
                    "-mpegts_flags", "pat_pmt_at_frames",
                    "-f", "mpegts", "-muxrate", "14M",
                    f"udp://{m_ip}:{m_port}?pkt_size=1316&ttl=1"
                ]

                log(f"Starting Stream: {w}x{h} @ QP{qp}", log_file)
                maybe_rotate_log(log_path)
                global _current_proc
                proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=log_file)
                _current_proc = proc
                
                write_status(internal_cfg, {
                    "state": "running",
                    "pid": proc.pid,
                    "input": raw_fmt,
                    "output": f"{w}x{h}p",
                    "start_time": datetime.now(timezone.utc).isoformat()
                })

                # 3. Monitor Process / Config Changes
                while proc.poll() is None:
                    # Check for hot-reload
                    try:
                        current_mtime = os.path.getmtime(user_config_path)
                        if current_mtime > last_config_mtime:
                            log("Hot-Reload Triggered!", log_file)
                            proc.terminate()
                            try:
                                proc.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                proc.kill()
                            plumbing, user_cfg = load_configs(plumbing_path, user_config_path)
                            last_config_mtime = current_mtime
                            break # Restart outer loop
                    except Exception:
                        pass
                    
                    time.sleep(1)

                if proc.poll() is not None:
                    _current_proc = None
                    log(f"Stream Process Exited with {proc.returncode}. Restarting watchdog...", log_file)
                    write_status(internal_cfg, {"state": "restarting", "exit_code": proc.returncode})
                    time.sleep(2)
            except Exception as e:
                log(f"Execution Error: {e}", log_file)
                write_status(internal_cfg, {"state": "error", "message": str(e)})
                time.sleep(5)

if __name__ == "__main__":
    main()
