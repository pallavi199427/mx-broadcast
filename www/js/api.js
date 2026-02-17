const CONFIG_API_BASE = `http://${window.location.hostname}:5001`;
const MONITOR_API_BASE = `http://${window.location.hostname}:8080`;

const API = {
    // Configuration
    async getConfig() {
        const res = await fetch(`${CONFIG_API_BASE}/api/config`);
        if (!res.ok) throw new Error(`Config API error: ${res.status}`);
        return await res.json();
    },

    async updateConfig(partialConfig) {
        const res = await fetch('/api/config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(partialConfig)
        });
        return await res.json();
    },

    // Uplink Control
    async startUplink(params) {
        // params: { destination_id, preset }
        const res = await fetch(`${CONFIG_API_BASE}/api/uplink/start`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(params)
        });
        return await res.json();
    },

    async stopUplink() {
        const res = await fetch(`${CONFIG_API_BASE}/api/uplink/stop`, {
            method: 'POST'
        });
        return await res.json();
    },

    async getUplinkStatus() {
        const res = await fetch(`${CONFIG_API_BASE}/api/uplink/status`);
        return await res.json();
    },

    // Status
    async getHealth() {
        // Using the static JSON file for efficiency, or API endpoint
        const res = await fetch('/status/pipeline_health.json');
        return await res.json();
    },

    // Add Destination
    async addDestination(destination) {
        const res = await fetch(`${CONFIG_API_BASE}/api/destination/add`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(destination)
        });
        return await res.json();
    },

    // Update Destination
    async updateDestination(destId, destination) {
        const res = await fetch(`${CONFIG_API_BASE}/api/destination/update/${destId}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(destination)
        });
        return await res.json();
    },

    // Delete Destination
    async deleteDestination(destId) {
        const res = await fetch(`${CONFIG_API_BASE}/api/destination/delete/${destId}`, {
            method: 'DELETE'
        });
        return await res.json();
    },

    // --- PROFILE-BASED API (NEW) ---

    // Get all profiles with active status
    async getProfiles() {
        const res = await fetch(`${MONITOR_API_BASE}/api/profiles`);
        if (!res.ok) throw new Error('Failed to load profiles');
        return await res.json();
    },

    // Start stream with a specific profile
    async startStream(profileId) {
        const res = await fetch(`${MONITOR_API_BASE}/api/stream/start`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ profile_id: profileId })
        });
        if (!res.ok) throw new Error('Failed to start stream');
        return await res.json();
    },

    // Stop active stream
    async stopStream() {
        const res = await fetch(`${MONITOR_API_BASE}/api/stream/stop`, {
            method: 'POST'
        });
        if (!res.ok) throw new Error('Failed to stop stream');
        return await res.json();
    },

    // Get current stream status
    async getStreamStatus() {
        const res = await fetch(`${MONITOR_API_BASE}/api/stream/status`);
        if (!res.ok) return null;
        return await res.json();
    }
};
