#!/usr/bin/env python3
"""
MX Monitor: Telemetry Aggregator with Built-in HTTP Server
-----------------------------------------------------------
- Aggregates status from all pipeline services
- Persists metrics to SQLite database
- Serves dashboard and API on configurable port
"""

import json
import time
import os
import threading
import sqlite3
from pathlib import Path
from datetime import datetime, UTC
from http.server import HTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse

try:
    import psutil
except ImportError:
    print("ERROR: psutil not installed. Run: pip3 install psutil")
    exit(1)

# === CONFIGURATION ===
# These are set by reading plumbing.json at startup
BASE_DIR = Path("/opt/mx")
HTTP_PORT = 8080

def load_config():
    global BASE_DIR, HTTP_PORT
    config_path = Path(__file__).parent.parent / "config" / "plumbing.json"
    if config_path.exists():
        with open(config_path) as f:
            cfg = json.load(f)
            BASE_DIR = Path(cfg.get("status_base_dir", "/opt/mx/status")).parent
            HTTP_PORT = cfg.get("http_port", 8080)

def load_json(path):
    try:
        if os.path.exists(path):
            with open(path) as f:
                return json.load(f)
    except:
        pass
    return None

def init_db(db_path):
    conn = sqlite3.connect(db_path, check_same_thread=False)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS metrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            cpu_load REAL, mem_percent REAL, net_tx REAL,
            ingest_state TEXT, uplink_state TEXT
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            service TEXT, level TEXT, message TEXT, details TEXT
        )
    ''')
    conn.commit()
    return conn

def log_to_db(conn, service, level, message, details=""):
    try:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO logs (service, level, message, details) VALUES (?, ?, ?, ?)",
            (service, level, message, details)
        )
        conn.commit()
    except Exception as e:
        print(f"DB Log Error: {e}")

# === HTTP SERVER ===
class MXHandler(SimpleHTTPRequestHandler):
    """Custom handler to serve www/ files and status/ JSON"""
    
    def __init__(self, *args, www_dir=None, status_dir=None, **kwargs):
        self.www_dir = www_dir
        self.status_dir = status_dir
        super().__init__(*args, directory=str(www_dir), **kwargs)

    def send_error(self, code, message=None, explain=None):
        """Override to include CORS headers on error responses"""
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        body = json.dumps({"error": message or "Unknown error"})
        self.wfile.write(body.encode())

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        # API endpoint for health data
        if path == '/api/health' or path == '/status/pipeline_health.json':
            self.serve_json(self.status_dir / "pipeline_health.json")
        # Profile API endpoints
        elif path == '/api/profiles':
            self.handle_get_profiles()
        elif path == '/api/stream/status':
            self.handle_stream_status()
        # Serve status files
        elif path.startswith('/status/'):
            # Sanitize: reject any path traversal attempts
            filename = Path(path[8:]).name  # .name strips all directory components
            file_path = self.status_dir / filename
            self.serve_json(file_path)
        # Default: serve from www/
        else:
            super().do_GET()
    
    def serve_json(self, file_path):
        try:
            with open(file_path) as f:
                data = f.read()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(data.encode())
        except FileNotFoundError:
            self.send_error(404, "File not found")
        except Exception as e:
            self.send_error(500, str(e))
    
    def do_OPTIONS(self):
        """Handle CORS preflight requests"""
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, PUT, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type, Authorization')
        self.send_header('Access-Control-Max-Age', '86400')  # Cache preflight for 24 hours
        self.end_headers()

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == '/api/config':
            self.handle_config_update()
        elif path == '/api/uplink/start':
            self.handle_uplink_start()
        elif path == '/api/uplink/stop':
            self.handle_uplink_stop()
        # Profile API endpoints
        elif path == '/api/stream/start':
            self.handle_stream_start()
        elif path == '/api/stream/stop':
            self.handle_stream_stop()
        elif path.startswith('/api/profiles/') and path.endswith('/update'):
            self.handle_profile_update()
        else:
            self.send_error(404, "Endpoint not found")

    def handle_config_update(self):
        try:
            length = int(self.headers['Content-Length'])
            data = json.loads(self.rfile.read(length))
            
            # Simple config merge - in prod should separate read/write configs
            # For now, we just acknowledge receipt or basic merge if needed
            # Accessing user_config directly
            cfg_path = BASE_DIR / "config" / "user_config.json"
            
            # Only supporting partial updates if implemented fully
            # Here we just re-save what we have + patches
            curr = load_json(cfg_path) or {}
            # Deep merge logic or simple overwrite for broadcast section?
            # Assuming payload contains "broadcast" key
            if "broadcast" in data:
                curr["broadcast"] = data["broadcast"]
            
            tmp = cfg_path.with_suffix('.tmp')
            with open(tmp, 'w') as f:
                json.dump(curr, f, indent=2)
            os.replace(tmp, cfg_path)

            self.response_json({"status": "updated"})
        except Exception as e:
            self.send_error(500, str(e))

    def handle_uplink_start(self):
        try:
            length = int(self.headers['Content-Length'])
            payload = json.loads(self.rfile.read(length))
            
            # 1. Update Config based on payload
            dest_id = payload.get("destination_id")
            preset_key = payload.get("preset")
            
            cfg_path = BASE_DIR / "config" / "user_config.json"
            cfg = load_json(cfg_path)
            
            if not cfg:
                raise Exception("Config not found")

            # Lookup Destination
            dests = cfg.get("broadcast", {}).get("destinations", [])
            target = next((d for d in dests if d["id"] == dest_id), None)
            
            if not target:
                raise Exception(f"Destination {dest_id} not found")

            # Lookup Preset
            presets = cfg.get("presets", {})
            quality = presets.get(preset_key)
            if not quality:
                # Fallback or error?
                quality = presets.get("medium") # fallback

            # UPDATE ACTUAL CHANNEL CONFIG used by multicast_to_rtmp
            cfg["channel_1"]["uplink"]["rtmp_url"] = target["url"]
            cfg["channel_1"]["uplink"]["bitrate"] = quality["bitrate"]
            cfg["channel_1"]["uplink"]["audio_bitrate"] = quality["audio"]
            cfg["channel_1"]["uplink"]["preset"] = quality["preset"]
            
            # Save Config atomically
            tmp = cfg_path.with_suffix('.tmp')
            with open(tmp, 'w') as f:
                json.dump(cfg, f, indent=2)
            os.replace(tmp, cfg_path)

            # 2. Restart Service
            import subprocess
            subprocess.run(["sudo", "systemctl", "restart", "mx-uplink"], check=False)
            
            self.response_json({"status": "starting", "message": f"Streaming to {target['name']}"})
        except Exception as e:
            print(f"Start Error: {e}")
            self.send_error(500, str(e))

    def handle_uplink_stop(self):
        import subprocess
        subprocess.run(["sudo", "systemctl", "stop", "mx-uplink"], check=False)
        self.response_json({"status": "stopped"})

    # === PROFILE-BASED API HANDLERS ===

    def handle_get_profiles(self):
        """GET /api/profiles - List all available profiles with active status"""
        try:
            import shutil
            profiles_dir = BASE_DIR / "config" / "profiles"
            active_profile_path = BASE_DIR / "config" / "active_profile.json"

            if not profiles_dir.exists():
                self.response_json([])
                return

            active_profile_id = None
            if active_profile_path.exists():
                try:
                    with open(active_profile_path) as f:
                        active_data = json.load(f)
                        active_profile_id = active_data.get('profile_id') or active_data.get('id')
                except:
                    pass

            profiles = []
            for profile_file in profiles_dir.glob("*.json"):
                try:
                    with open(profile_file) as f:
                        profile = json.load(f)
                        profile_id = profile_file.stem
                        profile['id'] = profile_id
                        profile['active'] = (profile_id == active_profile_id)
                        profiles.append(profile)
                except Exception as e:
                    print(f"Error loading profile {profile_file}: {e}")

            self.response_json(profiles)
        except Exception as e:
            print(f"Error in handle_get_profiles: {e}")
            self.send_error(500, str(e))

    def handle_stream_start(self):
        """POST /api/stream/start - Activate a profile"""
        try:
            import shutil
            length = int(self.headers.get('Content-Length', 0))
            if length == 0:
                self.send_error(400, "Missing request body")
                return

            data = json.loads(self.rfile.read(length))
            profile_id = data.get('profile_id')

            if not profile_id:
                self.send_error(400, "Missing profile_id")
                return

            # Sanitize profile_id to prevent path traversal
            profile_id = Path(profile_id).name
            profile_path = BASE_DIR / "config" / "profiles" / f"{profile_id}.json"
            active_profile_path = BASE_DIR / "config" / "active_profile.json"

            if not profile_path.exists():
                self.send_error(404, f"Profile {profile_id} not found")
                return

            # Copy profile to active_profile.json
            shutil.copy(profile_path, active_profile_path)

            self.response_json({
                "success": True,
                "message": f"Stream started with profile: {profile_id}",
                "profile_id": profile_id
            })
        except Exception as e:
            print(f"Error in handle_stream_start: {e}")
            self.send_error(500, str(e))

    def handle_stream_stop(self):
        """POST /api/stream/stop - Deactivate current profile"""
        try:
            active_profile_path = BASE_DIR / "config" / "active_profile.json"

            if active_profile_path.exists():
                active_profile_path.unlink()

            self.response_json({
                "success": True,
                "message": "Stream stopped"
            })
        except Exception as e:
            print(f"Error in handle_stream_stop: {e}")
            self.send_error(500, str(e))

    def handle_stream_status(self):
        """GET /api/stream/status - Get current stream status"""
        try:
            active_profile_path = BASE_DIR / "config" / "active_profile.json"

            if not active_profile_path.exists():
                self.response_json({
                    "active": False,
                    "profile_id": None
                })
                return

            try:
                with open(active_profile_path) as f:
                    profile = json.load(f)
                    # Profile files use 'profile_id', not 'id'
                    profile_id = profile.get('profile_id', profile.get('id', 'unknown'))
                    profile_name = profile.get('name', profile_id)
                    playback_url = profile.get('endpoint', {}).get('playback_url', '')
            except:
                profile_id = "unknown"
                profile_name = "unknown"
                playback_url = ""

            # Find the actual running FFmpeg RTMP process and get its real start time
            import subprocess, os
            start_time = None
            ffmpeg_running = False
            try:
                # Find FFmpeg process streaming to RTMP
                result = subprocess.run(
                    ['pgrep', '-f', 'ffmpeg.*rtmp'],
                    capture_output=True, text=True, timeout=3
                )
                if result.returncode == 0 and result.stdout.strip():
                    pid = result.stdout.strip().split('\n')[0]
                    ffmpeg_running = True
                    # Get actual process start time from /proc/PID/stat
                    with open(f'/proc/{pid}/stat') as f:
                        stat_fields = f.read().split(')')[-1].split()
                        starttime_ticks = int(stat_fields[19])
                    clock_ticks = os.sysconf('SC_CLK_TCK')
                    with open('/proc/uptime') as uf:
                        uptime_secs = float(uf.read().split()[0])
                    boot_time = time.time() - uptime_secs
                    start_time = boot_time + (starttime_ticks / clock_ticks)
            except:
                pass

            response = {
                "active": True,
                "profile_id": profile_id,
                "profile_name": profile_name,
                "playback_url": playback_url,
                "ffmpeg_running": ffmpeg_running
            }

            # Add start_time only if FFmpeg is actually running
            if start_time is not None and ffmpeg_running:
                response["start_time"] = start_time

            # Add live uplink stats from status file
            uplink_status_path = self.status_dir / "uplink_ch1_status.json"
            try:
                if uplink_status_path.exists():
                    with open(uplink_status_path, 'r') as f:
                        uplink_data = json.load(f)
                        if uplink_data.get('state') == 'streaming':
                            response["stats"] = {
                                "speed": uplink_data.get('speed', 0),
                                "bitrate": uplink_data.get('bitrate_kbps', 0),
                                "fps": uplink_data.get('fps', 0),
                                "frame": uplink_data.get('frame', 0)
                            }
            except:
                pass

            self.response_json(response)
        except Exception as e:
            print(f"Error in handle_stream_status: {e}")
            self.send_error(500, str(e))

    def handle_profile_update(self):
        """POST /api/profiles/{profile_id}/update - Update profile settings"""
        try:
            # Extract profile_id from path: /api/profiles/youtube_high_fhd/update
            path_parts = self.path.split('/')
            raw_profile_id = path_parts[3] if len(path_parts) > 3 else None

            if not raw_profile_id:
                self.send_error(400, "Profile ID required")
                return

            # Sanitize profile_id to prevent path traversal
            profile_id = Path(raw_profile_id).name

            # Read request body
            length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(length).decode('utf-8')
            updates = json.loads(body)

            profile_path = BASE_DIR / "config" / "profiles" / f"{profile_id}.json"

            if not profile_path.exists():
                self.send_error(404, f"Profile {profile_id} not found")
                return

            # Load existing profile
            with open(profile_path) as f:
                profile = json.load(f)

            # Ensure endpoint exists
            if 'endpoint' not in profile:
                profile['endpoint'] = {}

            # Update playback_url if provided
            if 'playback_url' in updates:
                profile['endpoint']['playback_url'] = updates['playback_url']

            # Update rtmp_url (stream key) if provided
            if 'rtmp_url' in updates:
                profile['endpoint']['rtmp_url'] = updates['rtmp_url']

            # Save updated profile atomically
            tmp = profile_path.with_suffix('.tmp')
            with open(tmp, 'w') as f:
                json.dump(profile, f, indent=2)
            os.replace(tmp, profile_path)

            # Sync to active_profile.json if this profile is currently active
            active_profile_path = BASE_DIR / "config" / "active_profile.json"
            if active_profile_path.exists():
                try:
                    with open(active_profile_path) as f:
                        active_data = json.load(f)
                    active_id = active_data.get('profile_id') or active_data.get('id')
                    if active_id == profile_id:
                        import shutil
                        shutil.copy(profile_path, active_profile_path)
                except:
                    pass

            self.response_json({
                "success": True,
                "message": f"Profile {profile_id} updated",
                "profile_id": profile_id
            })

        except Exception as e:
            print(f"Error in handle_profile_update: {e}")
            self.send_error(500, str(e))

    def response_json(self, data):
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

def run_http_server(port, www_dir, status_dir):
    def handler(*args, **kwargs):
        return MXHandler(*args, www_dir=www_dir, status_dir=status_dir, **kwargs)
    
    # Try primary port first
    for attempt_port in [port, port + 1, port + 2]:
        try:
            server = HTTPServer(('0.0.0.0', attempt_port), handler)
            if attempt_port != port:
                print(f"WARNING: Port {port} in use, using alternate port {attempt_port}")
            print(f"HTTP Server running on http://0.0.0.0:{attempt_port}")
            print(f"Dashboard: http://0.0.0.0:{attempt_port}/monitor.html")
            server.serve_forever()
            return
        except OSError as e:
            if attempt_port == port + 2:
                print(f"FATAL: Cannot bind HTTP server - ports {port}-{port+2} all in use")
                print(f"Error: {e}")
                return
            continue

# === MAIN AGGREGATOR LOOP ===
def main():
    load_config()
    
    status_dir = BASE_DIR / "status"
    db_dir = BASE_DIR / "db"
    www_dir = BASE_DIR / "www"
    
    status_dir.mkdir(parents=True, exist_ok=True)
    db_dir.mkdir(parents=True, exist_ok=True)
    
    db_path = db_dir / "mx.db"
    output_file = status_dir / "pipeline_health.json"
    
    services = {
        "ingest": status_dir / "ingest_ch1_status.json",
        "bridge": status_dir / "bridge_ch1_status.json",
        "uplink": status_dir / "uplink_ch1_status.json"
    }

    conn = init_db(str(db_path))
    log_to_db(conn, "monitor", "INFO", "Telemetry Aggregator Started", f"HTTP Port: {HTTP_PORT}")

    # Start HTTP server in background thread
    http_thread = threading.Thread(
        target=run_http_server,
        args=(HTTP_PORT, www_dir, status_dir),
        daemon=True
    )
    http_thread.start()

    history = []
    MAX_HISTORY = 60
    last_db_save = 0
    known_errors = {}

    print(f"=== MX Monitor: Aggregator + HTTP Server ===")
    print(f"Dashboard: http://localhost:{HTTP_PORT}/monitor.html")
    print(f"API: http://localhost:{HTTP_PORT}/api/health")

    while True:
        try:
            cpu_usage = psutil.cpu_percent(interval=None)
            mem = psutil.virtual_memory()
            net = psutil.net_io_counters()

            # CPU temperature
            cpu_temp = None
            try:
                temps = psutil.sensors_temperatures()
                for t in temps.get("coretemp", []):
                    if t.label == "Package id 0":
                        cpu_temp = t.current
                        break
            except Exception:
                pass

            service_data = {}
            for name, path in services.items():
                data = load_json(path)
                if data:
                    try:
                        ts_str = data["timestamp"].replace("Z", "+00:00")
                        ts = datetime.fromisoformat(ts_str)
                        if (datetime.now(UTC) - ts).total_seconds() > 5:
                            data["state"] = "stale"
                    except: pass

                    state = data.get("state", "offline")
                    if state == "error" or "error" in str(data.get("message", "")).lower():
                        err_msg = data.get("message", "Unknown Error")
                        if known_errors.get(name) != err_msg:
                            log_to_db(conn, name, "CRITICAL", err_msg, json.dumps(data))
                            known_errors[name] = err_msg
                    elif state in ["running", "streaming"]:
                        known_errors[name] = None

                    service_data[name] = data
                else:
                    service_data[name] = {"state": "offline"}

            # uplink idle/stopped is normal when not broadcasting — only
            # ingest and bridge must be healthy for the pipeline to be ok
            pipeline_states = {k: v for k, v in service_data.items() if k in ("ingest", "bridge")}
            integrity = {
                "kernel_rmem": True,
                "services_ok": all(s.get("state") in ["running", "streaming"] for s in pipeline_states.values())
            }

            payload = {
                "timestamp": datetime.now(UTC).isoformat() + "Z",
                "system": {
                    "cpu_load": cpu_usage,
                    "mem_percent": mem.percent,
                    "net_sent": net.bytes_sent,
                    "net_recv": net.bytes_recv,
                    "cpu_temp": cpu_temp
                },
                "services": service_data,
                "integrity": integrity
            }

            now = time.time()
            history.append({"ts": payload["timestamp"], "cpu": cpu_usage, "mem": mem.percent})
            if len(history) > MAX_HISTORY: history.pop(0)
            payload["history"] = history

            if now - last_db_save > 5:
                cursor = conn.cursor()
                cursor.execute(
                    "INSERT INTO metrics (cpu_load, mem_percent, net_tx, ingest_state, uplink_state) VALUES (?, ?, ?, ?, ?)",
                    (cpu_usage, mem.percent, net.bytes_sent, service_data["ingest"].get("state"), service_data["uplink"].get("state"))
                )
                conn.commit()
                last_db_save = now

            temp_file = output_file.with_suffix(".tmp")
            with open(temp_file, "w") as f:
                json.dump(payload, f, indent=2)
            os.replace(temp_file, output_file)

        except Exception as e:
            print(f"Monitor Error: {e}")
            try: log_to_db(conn, "monitor", "ERROR", str(e))
            except: pass

        time.sleep(1)

if __name__ == "__main__":
    main()
