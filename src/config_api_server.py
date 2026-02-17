#!/usr/bin/env python3
"""
MX Configuration API Server
Handles saving streaming destinations to /opt/mx/config/user_config.json
"""

from flask import Flask, request, jsonify
from flask_cors import CORS
import json
import os
from pathlib import Path
import time

app = Flask(__name__)
CORS(app)  # Enable CORS for all routes

CONFIG_PATH = Path('/opt/mx/config/user_config.json')

def write_config(config):
    """Write config atomically — crash mid-write leaves old file intact."""
    tmp = CONFIG_PATH.with_suffix('.tmp')
    with open(tmp, 'w') as f:
        json.dump(config, f, indent=4)
    os.replace(tmp, CONFIG_PATH)

@app.route('/api/destination/add', methods=['POST', 'OPTIONS'])
def add_destination():
    """Add a new streaming destination to the configuration"""
    
    # Handle CORS preflight
    if request.method == 'OPTIONS':
        return '', 200
    
    # Get JSON data
    try:
        destination = request.get_json()
    except Exception as e:
        return jsonify({'success': False, 'error': f'Invalid JSON: {str(e)}'}), 400
    
    # Validate required fields
    required = ['type', 'name', 'rtmp_url', 'bitrate', 'audio_bitrate', 'preset']
    for field in required:
        if field not in destination or not destination[field]:
            return jsonify({'success': False, 'error': f'Missing required field: {field}'}), 400
    
    # Read existing config
    if not CONFIG_PATH.exists():
        return jsonify({'success': False, 'error': 'Config file not found'}), 500
    
    try:
        with open(CONFIG_PATH, 'r') as f:
            config = json.load(f)
    except json.JSONDecodeError:
        return jsonify({'success': False, 'error': 'Failed to parse config file'}), 500
    except Exception as e:
        return jsonify({'success': False, 'error': f'Error reading config: {str(e)}'}), 500
    
    # Ensure broadcast.destinations array exists
    if 'broadcast' not in config:
        config['broadcast'] = {}
    if 'destinations' not in config['broadcast']:
        config['broadcast']['destinations'] = []
    
    # Generate unique ID for destination
    dest_id = f"{destination['type'].lower()}_{int(time.time())}"
    
    # Create destination entry
    new_dest = {
        'id': dest_id,
        'type': destination['type'],
        'name': destination['name'],
        'enabled': True,
        'rtmp_url': destination['rtmp_url'],
        'playback_url': destination.get('playback_url', ''),
        'bitrate': destination['bitrate'],
        'audio_bitrate': destination['audio_bitrate'],
        'preset': destination['preset']
    }
    
    # Add to destinations array
    config['broadcast']['destinations'].append(new_dest)
    
    # Also update channel_1 uplink with this destination (for backward compatibility)
    if 'channel_1' not in config:
        config['channel_1'] = {}
    if 'uplink' not in config['channel_1']:
        config['channel_1']['uplink'] = {}
    
    # Update channel_1 uplink settings
    config['channel_1']['uplink'] = {
        'rtmp_url': destination['rtmp_url'],
        'bitrate': destination['bitrate'],
        'audio_bitrate': destination['audio_bitrate'],
        'preset': destination['preset']
    }
    
    # Write back to file atomically
    try:
        write_config(config)
    except Exception as e:
        return jsonify({'success': False, 'error': f'Failed to write config file: {str(e)}'}), 500
    
    # Success
    return jsonify({
        'success': True,
        'destination_id': dest_id,
        'message': 'Destination added successfully'
    })

@app.route('/api/config', methods=['GET'])
def get_config():
    """Get the current configuration"""
    try:
        with open(CONFIG_PATH, 'r') as f:
            config = json.load(f)
        
        # Ensure broadcast section exists with defaults
        if 'broadcast' not in config:
            config['broadcast'] = {}
        
        # Add default resolutions if not present
        if 'resolutions' not in config['broadcast']:
            config['broadcast']['resolutions'] = {
                "HD": "1280x720",
                "FHD": "1920x1080"
            }
        
        # Add default presets if not present
        if 'presets' not in config:
            config['presets'] = {
                "low": {"bitrate": "2500k", "preset": "veryfast"},
                "medium": {"bitrate": "4500k", "preset": "veryfast"},
                "high": {"bitrate": "6000k", "preset": "veryfast"},
                "ultra": {"bitrate": "8000k", "preset": "fast"}
            }
        
        # Ensure destinations array exists
        if 'destinations' not in config['broadcast']:
            config['broadcast']['destinations'] = []
        
        return jsonify(config)
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/destination/update/<dest_id>', methods=['PUT', 'OPTIONS'])
def update_destination(dest_id):
    """Update an existing streaming destination"""
    
    # Handle CORS preflight
    if request.method == 'OPTIONS':
        return '', 200
    
    # Get JSON data
    try:
        destination = request.get_json()
    except Exception as e:
        return jsonify({'success': False, 'error': f'Invalid JSON: {str(e)}'}), 400
    
    # Read existing config
    if not CONFIG_PATH.exists():
        return jsonify({'success': False, 'error': 'Config file not found'}), 500
    
    try:
        with open(CONFIG_PATH, 'r') as f:
            config = json.load(f)
    except Exception as e:
        return jsonify({'success': False, 'error': f'Error reading config: {str(e)}'}), 500
    
    # Find and update the destination
    if 'broadcast' not in config or 'destinations' not in config['broadcast']:
        return jsonify({'success': False, 'error': 'No destinations found'}), 404
    
    dest_found = False
    old_rtmp_url = None
    
    for i, dest in enumerate(config['broadcast']['destinations']):
        if dest['id'] == dest_id:
            # Store old RTMP URL to check if this was the active destination
            old_rtmp_url = dest.get('rtmp_url')
            
            # Update the destination
            config['broadcast']['destinations'][i].update({
                'type': destination.get('type', dest['type']),
                'name': destination.get('name', dest['name']),
                'rtmp_url': destination.get('rtmp_url', dest['rtmp_url']),
                'playback_url': destination.get('playback_url', dest.get('playback_url', '')),
                'bitrate': destination.get('bitrate', dest['bitrate']),
                'audio_bitrate': destination.get('audio_bitrate', dest['audio_bitrate']),
                'preset': destination.get('preset', dest['preset'])
            })
            dest_found = True
            
            # Also update channel_1 uplink if this was the active destination
            if 'channel_1' in config and 'uplink' in config['channel_1']:
                # Check if the OLD rtmp_url matches the current uplink (this destination was active)
                if config['channel_1']['uplink'].get('rtmp_url') == old_rtmp_url:
                    config['channel_1']['uplink'] = {
                        'rtmp_url': destination.get('rtmp_url'),
                        'bitrate': destination.get('bitrate'),
                        'audio_bitrate': destination.get('audio_bitrate'),
                        'preset': destination.get('preset')
                    }
            break
    
    if not dest_found:
        return jsonify({'success': False, 'error': 'Destination not found'}), 404
    
    # Write back to file atomically
    try:
        write_config(config)
    except Exception as e:
        return jsonify({'success': False, 'error': f'Failed to write config file: {str(e)}'}), 500
    
    return jsonify({
        'success': True,
        'message': 'Destination updated successfully'
    })

@app.route('/api/destination/delete/<dest_id>', methods=['DELETE', 'OPTIONS'])
def delete_destination(dest_id):
    """Delete a streaming destination"""
    
    # Handle CORS preflight
    if request.method == 'OPTIONS':
        return '', 200
    
    # Read existing config
    if not CONFIG_PATH.exists():
        return jsonify({'success': False, 'error': 'Config file not found'}), 500
    
    try:
        with open(CONFIG_PATH, 'r') as f:
            config = json.load(f)
    except Exception as e:
        return jsonify({'success': False, 'error': f'Error reading config: {str(e)}'}), 500
    
    # Find and delete the destination
    if 'broadcast' not in config or 'destinations' not in config['broadcast']:
        return jsonify({'success': False, 'error': 'No destinations found'}), 404
    
    original_count = len(config['broadcast']['destinations'])
    config['broadcast']['destinations'] = [d for d in config['broadcast']['destinations'] if d['id'] != dest_id]
    
    if len(config['broadcast']['destinations']) == original_count:
        return jsonify({'success': False, 'error': 'Destination not found'}), 404
    
    # Write back to file atomically
    try:
        write_config(config)
    except Exception as e:
        return jsonify({'success': False, 'error': f'Failed to write config file: {str(e)}'}), 500
    
    return jsonify({
        'success': True,
        'message': 'Destination deleted successfully'
    })

@app.route('/api/uplink/start', methods=['POST', 'OPTIONS'])
def start_uplink():
    """Start the mx-uplink service to begin streaming"""
    import subprocess
    
    # Handle CORS preflight
    if request.method == 'OPTIONS':
        return '', 200
    
    try:
        # Get parameters (destination_id, preset, resolution)
        params = request.get_json() or {}
        destination_id = params.get('destination_id')
        
        # Start the mx-uplink service
        result = subprocess.run(
            ['sudo', 'systemctl', 'start', 'mx-uplink.service'],
            capture_output=True,
            text=True,
            timeout=10
        )
        
        if result.returncode == 0:
            return jsonify({
                'success': True,
                'message': 'Uplink service started successfully',
                'destination_id': destination_id
            })
        else:
            return jsonify({
                'success': False,
                'error': f'Failed to start service: {result.stderr}'
            }), 500
            
    except subprocess.TimeoutExpired:
        return jsonify({'success': False, 'error': 'Service start timeout'}), 500
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/api/uplink/stop', methods=['POST', 'OPTIONS'])
def stop_uplink():
    """Stop the mx-uplink service to end streaming"""
    import subprocess
    
    # Handle CORS preflight
    if request.method == 'OPTIONS':
        return '', 200
    
    try:
        # Stop the mx-uplink service
        result = subprocess.run(
            ['sudo', 'systemctl', 'stop', 'mx-uplink.service'],
            capture_output=True,
            text=True,
            timeout=10
        )
        
        if result.returncode == 0:
            return jsonify({
                'success': True,
                'message': 'Uplink service stopped successfully'
            })
        else:
            return jsonify({
                'success': False,
                'error': f'Failed to stop service: {result.stderr}'
            }), 500
            
    except subprocess.TimeoutExpired:
        return jsonify({'success': False, 'error': 'Service stop timeout'}), 500
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/api/uplink/status', methods=['GET'])
def uplink_status():
    """Get the current status of the mx-uplink service"""
    import subprocess
    
    try:
        # Check if service is active
        result = subprocess.run(
            ['systemctl', 'is-active', 'mx-uplink.service'],
            capture_output=True,
            text=True,
            timeout=5
        )
        
        is_active = result.stdout.strip() == 'active'
        
        # Get detailed status
        status_result = subprocess.run(
            ['systemctl', 'status', 'mx-uplink.service', '--no-pager'],
            capture_output=True,
            text=True,
            timeout=5
        )
        
        return jsonify({
            'active': is_active,
            'state': result.stdout.strip(),
            'status': 'streaming' if is_active else 'stopped'
        })
        
    except Exception as e:
        return jsonify({
            'active': False,
            'state': 'unknown',
            'status': 'stopped',
            'error': str(e)
        })

@app.route('/health', methods=['GET'])
def health():
    """Health check endpoint"""
    return jsonify({'status': 'ok', 'service': 'mx-config-api'})

if __name__ == '__main__':
    print("🚀 MX Configuration API Server")
    print(f"📁 Config file: {CONFIG_PATH}")
    print("🌐 Starting server on http://0.0.0.0:5001")
    app.run(host='0.0.0.0', port=5001, debug=False)
