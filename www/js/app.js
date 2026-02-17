// Global State
const STATE = {
    config: null,
    status: null,
    selectedDestId: null,
    selectedQuality: null,
    selectedRes: null,
    isStreaming: false,
    profiles: [],
    selectedProfileId: null,
    streamStatus: null,
    useProfileMode: false, // Toggle between old and new API
    uptimeInterval: null, // Timer interval for uptime display
    currentStartTime: null // Track current start_time to avoid restarting timer
};

// --- INIT ---
async function init() {
    await loadConfig();
    await loadProfiles(); // Load profile cards
    startPolling();
    initVideoPreview();
    setupAudioContext();
}

// --- CONFIG LOADING ---
async function loadConfig() {
    try {
        const cfg = await API.getConfig();
        STATE.config = cfg;
        renderSetup(cfg);
    } catch (e) {
        console.error("Config Load Error:", e);
        logEvent("Error loading config");
    }
}

// --- PROFILE LOADING ---
let profilesLoadedOnce = false;
async function loadProfiles() {
    try {
        const profiles = await API.getProfiles();
        STATE.profiles = profiles;
        renderProfileCards(profiles);
        if (!profilesLoadedOnce) {
            logEvent(`Loaded ${profiles.length} stream profiles`);
            profilesLoadedOnce = true;
        }
    } catch (e) {
        console.error("Profile Load Error:", e);
        if (!profilesLoadedOnce) {
            logEvent("Error loading profiles - using legacy mode");
        }
    }
}

function renderProfileCards(profiles) {
    const container = document.getElementById('profile-cards-container');
    if (!container) return; // If element doesn't exist, skip

    container.innerHTML = '';

    if (!profiles || profiles.length === 0) {
        container.innerHTML = '<div style="color:#888; padding:1rem;">No profiles available</div>';
        return;
    }

    profiles.forEach(profile => {
        const card = document.createElement('div');
        card.className = `profile-card ${profile.active ? 'active' : ''}`;
        card.onclick = () => selectProfile(profile.id);

        // Parse profile details
        const isActive = profile.active;
        const streamingBanner = isActive
            ? '<div class="profile-streaming-banner">STREAMING NOW</div>'
            : '';

        card.innerHTML = `
            ${streamingBanner}
            <div class="profile-card-header">
                <div class="profile-name">${profile.name || profile.id}</div>
                <div style="display:flex; gap:0.5rem; align-items:center;">
                    <button class="dest-action-btn edit-btn" onclick="event.stopPropagation(); editProfile('${profile.id}')" title="Edit Profile">✏️</button>
                </div>
            </div>
            <div class="profile-card-body">
                <div class="profile-detail">
                    <span class="profile-label">Platform:</span>
                    <span class="profile-value">${profile.endpoint?.platform || 'Unknown'}</span>
                </div>
                <div class="profile-detail">
                    <span class="profile-label">Quality:</span>
                    <span class="profile-value">${profile.quality?.video_bitrate || 'N/A'}</span>
                </div>
                <div class="profile-detail">
                    <span class="profile-label">Resolution:</span>
                    <span class="profile-value">${profile.resolution?.width || ''}x${profile.resolution?.height || ''}</span>
                </div>
                <div class="profile-detail">
                    <span class="profile-label">Playback:</span>
                    <span class="profile-value" style="font-size:0.8rem;">${profile.endpoint?.playback_url ? '✓ Configured' : '⚠ Not set'}</span>
                </div>
            </div>
        `;

        container.appendChild(card);
    });
}

function selectProfile(profileId) {
    STATE.selectedProfileId = profileId;
    STATE.useProfileMode = true;

    // Deselect legacy destination
    STATE.selectedDestId = null;
    document.querySelectorAll('.dest-card').forEach(card => {
        card.classList.remove('selected');
    });

    // Update visual selection for profiles
    document.querySelectorAll('.profile-card').forEach(card => {
        card.classList.remove('selected');
    });

    event.target.closest('.profile-card').classList.add('selected');

    logEvent(`Selected profile: ${profileId}`);
}

function renderSetup(cfg) {
    // 1. Resolutions
    const resContainer = document.getElementById('group-resolution');
    resContainer.innerHTML = '';
    const resolutions = cfg.broadcast?.resolutions || { "FHD": "1920x1080" }; // Default fallbacks

    // Config model might separate available lists from 'broadcast.resolution' current selection
    // For now assuming hardcoded lists in config, or we default them here.
    const resKeys = Object.keys(resolutions);

    resKeys.forEach(res => {
        const el = document.createElement('div');
        el.className = `pill ${res === STATE.selectedRes ? 'selected' : ''}`;
        el.innerText = res;
        el.onclick = () => selectResolution(res);
        resContainer.appendChild(el);
    });
    // Default selection if null
    if (!STATE.selectedRes && resKeys.length > 0) selectResolution("FHD");

    // 2. Qualities
    const qualContainer = document.getElementById('group-quality');
    qualContainer.innerHTML = '';
    const presets = cfg.presets || {};
    Object.keys(presets).forEach(key => {
        const p = presets[key];
        const el = document.createElement('div');
        el.className = `pill ${key === STATE.selectedQuality ? 'selected' : ''}`;
        // Display format: "High 6M"
        const bitrateSimple = (parseInt(p.bitrate) / 1000) + 'M';
        el.innerText = `${key.charAt(0).toUpperCase() + key.slice(1)} ${bitrateSimple}`;
        el.onclick = () => selectQuality(key);
        qualContainer.appendChild(el);
    });
    if (!STATE.selectedQuality && Object.keys(presets).includes("medium")) selectQuality("medium");

    // 3. Destinations
    const destContainer = document.getElementById('dest-list');
    destContainer.innerHTML = '';
    const destinations = cfg.broadcast?.destinations || [];

    destinations.forEach(dest => {
        if (!dest.enabled) return;
        const el = document.createElement('div');
        el.className = `dest-card ${dest.id === STATE.selectedDestId ? 'selected' : ''}`;
        el.innerHTML = `
            <div class="dest-info" onclick="selectDestination('${dest.id}')">
                <div class="radio-circle"></div> 
                <div class="dest-text">
                    <span style="display:block; font-weight:bold">${dest.type === 'youtube' ? 'YouTube' : dest.type === 'twitch' ? 'Twitch' : dest.type === 'facebook' ? 'Facebook' : 'Custom'}</span>
                    <span style="font-size:0.8rem; color:#888;">${dest.name}</span>
                </div>
            </div>
            <div class="dest-actions">
                <button class="dest-action-btn edit-btn" onclick="event.stopPropagation(); editDestination('${dest.id}')" title="Edit">✏️</button>
                <button class="dest-action-btn delete-btn" onclick="event.stopPropagation(); deleteDestination('${dest.id}', '${dest.name}')" title="Delete">🗑️</button>
            </div>
        `;
        destContainer.appendChild(el);
    });
    // Default first
    if (!STATE.selectedDestId && destinations.length > 0) selectDestination(destinations[0].id);
}

// --- SELECTION HANDLERS ---
function selectResolution(res) {
    STATE.selectedRes = res;
    // Visually update
    document.querySelectorAll('#group-resolution .pill').forEach(el => {
        el.classList.toggle('selected', el.innerText === res);
    });
}

function selectQuality(key) {
    STATE.selectedQuality = key;
    // Refresh render to update classes nicely, or manual toggle
    loadConfig(); // Re-render to be safe
}

function selectDestination(id) {
    STATE.selectedDestId = id;
    STATE.useProfileMode = false;

    // Deselect any profile
    STATE.selectedProfileId = null;
    document.querySelectorAll('.profile-card').forEach(card => {
        card.classList.remove('selected');
    });

    loadConfig(); // Re-render

    // Update Published Video Header and Playback
    const dest = STATE.config.broadcast.destinations.find(d => d.id === id);
    if (dest) {
        document.getElementById('pub-dest-name').innerText = `PUBLISHED - ${dest.type === 'youtube' ? 'YouTube' : 'Destination'}`;

        // Load playback URL if available
        updatePlaybackIframe(dest.playback_url);
    }
}

function updatePlaybackIframe(playbackUrl) {
    const iframe = document.getElementById('playback-iframe');
    const placeholder = document.getElementById('pub-placeholder');

    if (playbackUrl && playbackUrl.trim()) {
        // Convert YouTube URL to embed format
        let embedUrl = playbackUrl;

        // Handle different YouTube URL formats
        // Use youtube-nocookie.com to avoid cross-site cookie rejections on HTTP origins
        if (playbackUrl.includes('youtube.com/watch?v=')) {
            const videoId = playbackUrl.split('v=')[1]?.split('&')[0];
            embedUrl = `https://www.youtube-nocookie.com/embed/${videoId}?autoplay=1&mute=1`;
        } else if (playbackUrl.includes('youtu.be/')) {
            const videoId = playbackUrl.split('youtu.be/')[1]?.split('?')[0];
            embedUrl = `https://www.youtube-nocookie.com/embed/${videoId}?autoplay=1&mute=1`;
        } else if (playbackUrl.includes('youtube.com/live/')) {
            const videoId = playbackUrl.split('/live/')[1]?.split('?')[0];
            embedUrl = `https://www.youtube-nocookie.com/embed/${videoId}?autoplay=1&mute=1`;
        }

        // Only update src if it changed — prevents constant reload from 1s polling loop
        if (iframe.src !== embedUrl) {
            iframe.src = embedUrl;
        }
        iframe.style.display = 'block';
        placeholder.style.display = 'none';
    } else {
        // No playback URL, show placeholder
        iframe.style.display = 'none';
        iframe.src = '';
        placeholder.style.display = 'flex';
    }
}


// --- ACTIONS ---
const btn = document.getElementById('main-btn');
btn.onclick = toggleBroadcast;

async function toggleBroadcast() {
    if (STATE.isStreaming) {
        if (confirm("Stop Broadcast?")) {
            logEvent("Stopping broadcast...");

            // Use profile API (always prefer profile mode if profiles exist)
            if (STATE.useProfileMode || (STATE.profiles && STATE.profiles.length > 0)) {
                await API.stopStream();
            } else {
                await API.stopUplink();
            }
            // Status poll will update UI
        }
    } else {
        // Use profile mode if profiles are available, or if a profile was selected
        const useProfile = STATE.useProfileMode || STATE.selectedProfileId || (STATE.profiles && STATE.profiles.length > 0);
        if (useProfile) {
            // Profile-based streaming
            if (!STATE.selectedProfileId) {
                // Auto-select first profile if available
                if (STATE.profiles && STATE.profiles.length > 0) {
                    STATE.selectedProfileId = STATE.profiles[0].profile_id || STATE.profiles[0].id;
                } else {
                    return alert("Select a profile");
                }
            }

            logEvent(`Starting broadcast with profile: ${STATE.selectedProfileId}...`);
            btn.disabled = true;
            btn.innerText = "STARTING...";

            try {
                await API.startStream(STATE.selectedProfileId);
                logEvent("Profile-based stream started");
            } catch (e) {
                logEvent("Start failed: " + e.message);
                btn.disabled = false;
                btn.innerText = "GO LIVE";
            }
        } else {
            // Legacy mode
            if (!STATE.selectedDestId) return alert("Select a destination");

            logEvent(`Starting broadcast to ${STATE.selectedDestId}...`);
            btn.disabled = true;
            btn.innerText = "STARTING...";

            try {
                await API.startUplink({
                    destination_id: STATE.selectedDestId,
                    preset: STATE.selectedQuality,
                    resolution: STATE.selectedRes // if supported by backend
                });
            } catch (e) {
                logEvent("Start failed: " + e.message);
                btn.disabled = false;
                btn.innerText = "GO LIVE";
            }
        }
    }
}

// --- POLLING & STATUS ---
function startPolling() {
    setInterval(async () => {
        try {
            const health = await API.getHealth();
            updateUI(health);
        } catch (e) {
            console.warn("Poll error", e);
        }
    }, 1000);

    // Poll uplink status to update button
    setInterval(async () => {
        try {
            const uplinkStatus = await API.getUplinkStatus();
            updateUplinkButton(uplinkStatus);
        } catch (e) {
            console.warn("Uplink status poll error", e);
        }
    }, 2000);

    // Poll stream status (profile-based) - 1s for responsive uplink stats
    setInterval(async () => {
        try {
            const streamStatus = await API.getStreamStatus();
            if (streamStatus) {
                updateStreamStatus(streamStatus);
            }
        } catch (e) {
            // Profile API might not be available yet
            console.debug("Stream status poll error", e);
        }
    }, 1000);

    // Retry config load every 5s in case the initial load failed (transient error)
    setInterval(async () => {
        if (!STATE.config) {
            await loadConfig();
        }
    }, 5000);

    // Clock
    setInterval(() => {
        const now = new Date();
        document.getElementById('clock').innerText = "⚙️ " + now.toLocaleTimeString();
    }, 1000);
}

function updateUplinkButton(uplinkStatus) {
    // DISABLED: Legacy uplink status check is deprecated
    // Profile-based streaming uses updateStreamStatus() instead
    // The legacy API returns false positives (service is "active" but just waiting for profile)

    // Do nothing - let updateStreamStatus() handle all UI updates
    return;
}

function updateStreamStatus(streamStatus) {
    // Update based on profile-based stream status
    // This takes priority over legacy uplink status
    STATE.streamStatus = streamStatus;

    const btn = document.getElementById('main-btn');
    const statusText = document.getElementById('status-text');
    const statusPanel = document.getElementById('status-panel');
    const dotUplink = document.getElementById('dot-uplink');

    if (streamStatus.active && streamStatus.profile_id) {
        // Profile is active — check if FFmpeg is actually streaming
        STATE.isStreaming = true;
        STATE.useProfileMode = true;
        if (streamStatus.ffmpeg_running === false) {
            statusText.innerText = `STARTING... (${streamStatus.profile_id})`;
        } else {
            statusText.innerText = `BROADCAST: LIVE (${streamStatus.profile_id})`;
        }
        statusPanel.classList.add('live');
        btn.innerText = "STOP ⏹";
        btn.className = "action-btn stop";
        btn.disabled = false;
        dotUplink.classList.add('active');

        // Start uptime timer if we have start_time (only restart if start_time changed)
        if (streamStatus.start_time) {
            if (STATE.currentStartTime !== streamStatus.start_time) {
                STATE.currentStartTime = streamStatus.start_time;
                startUptimeTimer(streamStatus.start_time);
            }
        } else {
            // No start_time means FFmpeg not running yet
            if (STATE.currentStartTime) {
                STATE.currentStartTime = null;
                stopUptimeTimer();
            }
        }

        // Load playback from active profile
        if (streamStatus.playback_url) {
            updatePlaybackIframe(streamStatus.playback_url);
            document.getElementById('pub-dest-name').innerText = 'PUBLISHED - YouTube';
        }

        // Update uplink stats from live data
        if (streamStatus.stats) {
            updateUplinkStats(streamStatus.stats);
        }

        // Update active profile card
        if (STATE.profiles) {
            loadProfiles(); // Refresh to show active status
        }
    } else {
        // Profile stream is NOT ACTIVE
        STATE.isStreaming = false;
        statusText.innerText = "BROADCAST: STOPPED";
        statusPanel.classList.remove('live');
        btn.innerText = "GO LIVE";
        btn.className = "action-btn go-live";
        btn.disabled = false;
        dotUplink.classList.remove('active');

        // Stop and reset uptime timer
        STATE.currentStartTime = null;
        stopUptimeTimer();

        // Reset uplink stats
        resetUplinkStats();
    }
}

// Start uptime timer display
function startUptimeTimer(startTime) {
    // Clear any existing timer
    stopUptimeTimer();

    // Update immediately
    updateUptimeDisplay(startTime);

    // Update every second
    STATE.uptimeInterval = setInterval(() => {
        updateUptimeDisplay(startTime);
    }, 1000);
}

// Stop uptime timer
function stopUptimeTimer() {
    if (STATE.uptimeInterval) {
        clearInterval(STATE.uptimeInterval);
        STATE.uptimeInterval = null;
    }

    // Reset display
    const durationEl = document.getElementById('broadcast-duration');
    if (durationEl) {
        durationEl.innerText = '⏱ 00:00:00';
    }
}

// Update uptime display
function updateUptimeDisplay(startTime) {
    const now = Date.now() / 1000; // Current time in seconds
    const elapsed = Math.floor(now - startTime); // Elapsed seconds

    const hours = Math.floor(elapsed / 3600);
    const minutes = Math.floor((elapsed % 3600) / 60);
    const seconds = elapsed % 60;

    const timeString = `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;

    const durationEl = document.getElementById('broadcast-duration');
    if (durationEl) {
        durationEl.innerText = `⏱ ${timeString}`;
    }
}


// Smoothing state for uplink stats (EMA)
let smoothedSpeed = 0;
let smoothedBitrate = 0;
const SMOOTHING_FACTOR = 0.3;

// Update uplink stats from live stream data
function updateUplinkStats(stats) {
    const rawSpeed = stats.speed || 0;
    const rawBitrate = stats.bitrate || 0;

    if (rawSpeed > 0) {
        smoothedSpeed = smoothedSpeed === 0
            ? rawSpeed
            : smoothedSpeed * (1 - SMOOTHING_FACTOR) + rawSpeed * SMOOTHING_FACTOR;
    } else {
        smoothedSpeed = 0;
    }

    if (rawBitrate > 0) {
        smoothedBitrate = smoothedBitrate === 0
            ? rawBitrate
            : smoothedBitrate * (1 - SMOOTHING_FACTOR) + rawBitrate * SMOOTHING_FACTOR;
    } else {
        smoothedBitrate = 0;
    }

    document.getElementById('stat-speed').innerText = smoothedSpeed.toFixed(2) + 'x';
    document.getElementById('stat-bitrate').innerText = Math.round(smoothedBitrate) + 'k';
    document.getElementById('stat-drops').innerText = stats.drops || 0;
}

// Reset uplink stats when not streaming
function resetUplinkStats() {
    smoothedSpeed = 0;
    smoothedBitrate = 0;
    document.getElementById('stat-speed').innerText = '0.00x';
    document.getElementById('stat-bitrate').innerText = '0k';
    document.getElementById('stat-drops').innerText = '0';
}

function updateUI(health) {
    const uplink = health.services?.uplink || {};
    const sys = health.system || {};
    const integrity = health.integrity || {};

    // Button state is now handled by updateUplinkButton() - don't update here to avoid conflicts

    // 2. Metrics
    document.getElementById('val-cpu').innerText = Math.round(sys.cpu_load || 0) + '%';
    document.getElementById('val-mem').innerText = Math.round(sys.mem_percent || 0) + '%';
    const temp = sys.cpu_temp;
    document.getElementById('val-temp').innerText = temp != null ? Math.round(temp) + '°' : '--°';

    // Uplink stats handled exclusively by updateStreamStatus() → updateUplinkStats()

    // 4. Integrity
    const intBadge = document.getElementById('integrity-badge');
    if (integrity.services_ok) {
        intBadge.innerText = "SYSTEM INTEGRITY: PASS ✓";
        intBadge.style.color = "var(--accent-green)";
    } else {
        intBadge.innerText = "SYSTEM INTEGRITY: WARNING ⚠";
        intBadge.style.color = "orange";
    }
}

// --- UTILS ---
function formatBytes(bytes, decimals = 1) {
    if (!+bytes) return '0 B';
    const k = 1024;
    const dm = decimals < 0 ? 0 : decimals;
    const sizes = ['B', 'KB', 'MB', 'GB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return `${parseFloat((bytes / Math.pow(k, i)).toFixed(dm))}${sizes[i]}`;
}

function logEvent(msg) {
    const log = document.getElementById('event-log');
    const line = document.createElement('div');
    line.className = 'log-entry';
    line.innerHTML = `<span class="log-time">${new Date().toLocaleTimeString('en-US', { hour12: false })}</span> ${msg}`;
    log.prepend(line);

    // Keep only last 50 entries to prevent div from growing
    while (log.children.length > 50) {
        log.removeChild(log.lastChild);
    }
}

// --- VIDEO & AUDIO (WebRTC Implementation) ---
const WHEP_URL = `http://${window.location.hostname}:8889/stream/whep`;
const HEALTH_URL = `http://${window.location.hostname}:8080/api/health`;
let peerConnection = null;
let retryCount = 0;
let frozenCheckInterval = null;
let retryPending = false; // guard against stacked retries

function cleanupConnection() {
    if (frozenCheckInterval) {
        clearTimeout(frozenCheckInterval);  // works for both setTimeout and setInterval handles
        clearInterval(frozenCheckInterval);
        frozenCheckInterval = null;
    }
    if (peerConnection) {
        peerConnection.ontrack = null;
        peerConnection.onconnectionstatechange = null;
        peerConnection.oniceconnectionstatechange = null;
        peerConnection.onicegatheringstatechange = null;
        peerConnection.close();
        peerConnection = null;
    }
}

function scheduleReconnect(delay) {
    if (retryPending) return;
    retryPending = true;
    // Apply exponential backoff: after several consecutive failures, slow down
    const backoffDelay = retryCount < 3 ? delay
        : Math.min(delay * Math.pow(2, retryCount - 2), 30000);
    setTimeout(() => {
        retryPending = false;
        startWebRTC();
    }, backoffDelay);
}

async function getIngestState() {
    try {
        const res = await fetch(HEALTH_URL, { signal: AbortSignal.timeout(3000) });
        if (!res.ok) return null;
        const data = await res.json();
        return data?.services?.ingest?.state || null;
    } catch (e) {
        return null;
    }
}

function initVideoPreview() {
    // Start WebRTC connection for input video
    startWebRTC();
}

async function startWebRTC() {
    const video = document.getElementById('video-input');
    const overlay = document.getElementById('overlay-input');

    if (!video) return;

    // Check ingest state before attempting WebRTC.
    // If no SDI signal is present there is no point hammering the WHEP
    // endpoint — back off to a slow poll and wait for the signal.
    const ingestState = await getIngestState();
    if (ingestState === 'waiting_for_signal') {
        overlay.innerText = "Waiting for SDI Signal...";
        overlay.style.background = "rgba(255, 165, 0, 0.2)";
        scheduleReconnect(10000); // slow-poll: check again in 10s
        return;
    }

    cleanupConnection();

    retryCount++;
    overlay.innerText = `Connecting... (Attempt ${retryCount})`;

    try {
        peerConnection = new RTCPeerConnection({
            iceServers: [{ urls: 'stun:stun.l.google.com:19302' }]
        });

        let trackSetupDone = false;
        peerConnection.ontrack = (event) => {
            // ontrack fires for both video and audio transceivers.
            // Only set srcObject once to avoid resetting playback.
            if (!trackSetupDone) {
                trackSetupDone = true;
                video.srcObject = event.streams[0];
                video.play().catch(e => console.warn("Autoplay blocked:", e));
                overlay.innerText = "LIVE - Low Latency Feed";
                overlay.style.background = "rgba(0, 255, 0, 0.2)";
                overlay.style.borderColor = "var(--accent-green)";
                retryCount = 0;
            }

            // Only set up track monitoring on the video track
            if (event.track.kind === 'video') {
                // Read resolution when video dimensions become available
                const updateResolution = () => {
                    if (video.videoWidth > 0) {
                        overlay.innerText = `${video.videoWidth}x${video.videoHeight} • LIVE • Low Latency`;
                        return true;
                    }
                    return false;
                };
                // Try immediately, fall back to resize event, fall back to polling
                if (!updateResolution()) {
                    video.addEventListener('resize', updateResolution, { once: true });
                    setTimeout(() => updateResolution(), 2000);
                }

                event.track.onended = async () => {
                    logEvent("Video track ended");
                    const ingestState = await getIngestState();
                    if (ingestState === 'waiting_for_signal') {
                        logEvent("No signal - waiting for SDI");
                        overlay.innerText = "Waiting for SDI Signal...";
                        overlay.style.background = "rgba(255, 165, 0, 0.2)";
                        scheduleReconnect(10000);
                    } else {
                        logEvent("Track ended - reconnecting");
                        overlay.innerText = "Track Ended - Reconnecting...";
                        overlay.style.background = "rgba(255, 0, 0, 0.2)";
                        scheduleReconnect(5000);
                    }
                };

                // Frozen video detection via frame count polling.
                // Start after a 15s warmup to let the stream stabilise before
                // judging it frozen. Only trigger if we have actually received
                // frames before (framesReceived > 0) — avoids false positives
                // during initial buffering or when the source is a black frame.
                if (frozenCheckInterval) clearInterval(frozenCheckInterval);
                let lastFrameCount = 0;
                let frozenTicks = 0; // require 2 consecutive frozen polls before reconnecting
                frozenCheckInterval = setTimeout(() => {
                    frozenCheckInterval = setInterval(async () => {
                        if (!peerConnection) return;
                        try {
                            const stats = await peerConnection.getStats();
                            stats.forEach(report => {
                                if (report.type === 'inbound-rtp' && report.kind === 'video') {
                                    if (lastFrameCount > 0 && report.framesReceived <= lastFrameCount) {
                                        frozenTicks++;
                                        if (frozenTicks >= 2) {
                                            logEvent("Frozen video detected - reconnecting");
                                            overlay.innerText = "Video Frozen - Reconnecting...";
                                            overlay.style.background = "rgba(255, 0, 0, 0.2)";
                                            clearInterval(frozenCheckInterval);
                                            scheduleReconnect(2000);
                                        }
                                    } else {
                                        frozenTicks = 0;
                                    }
                                    lastFrameCount = report.framesReceived;
                                }
                            });
                        } catch (e) { /* connection closed mid-check */ }
                    }, 5000);
                }, 15000); // 15s warmup before first frozen check
            }
        };

        peerConnection.onconnectionstatechange = () => {
            if (peerConnection.connectionState === 'failed' || peerConnection.connectionState === 'disconnected') {
                logEvent("Connection " + peerConnection.connectionState + " - reconnecting");
                overlay.innerText = "Signal Lost - Reconnecting...";
                overlay.style.background = "rgba(255, 0, 0, 0.2)";
                scheduleReconnect(2000);
            }
        };

        peerConnection.oniceconnectionstatechange = () => {
            const state = peerConnection.iceConnectionState;
            if (state === 'failed') {
                logEvent("ICE failed - reconnecting");
                overlay.innerText = "ICE Failed - Reconnecting...";
                overlay.style.background = "rgba(255, 0, 0, 0.2)";
                scheduleReconnect(2000);
            } else if (state === 'disconnected') {
                logEvent("ICE disconnected - waiting before reconnect");
                setTimeout(() => {
                    if (peerConnection && peerConnection.iceConnectionState === 'disconnected') {
                        logEvent("ICE still disconnected - reconnecting");
                        scheduleReconnect(0);
                    }
                }, 5000);
            }
        };

        peerConnection.addTransceiver('video', { direction: 'recvonly' });
        peerConnection.addTransceiver('audio', { direction: 'recvonly' });

        const offer = await peerConnection.createOffer();
        await peerConnection.setLocalDescription(offer);

        // Wait for ICE candidates to be gathered (WHEP needs complete SDP)
        await new Promise((resolve) => {
            if (peerConnection.iceGatheringState === 'complete') {
                resolve();
                return;
            }
            const timeout = setTimeout(() => resolve(), 5000);
            peerConnection.onicegatheringstatechange = () => {
                if (peerConnection.iceGatheringState === 'complete') {
                    clearTimeout(timeout);
                    resolve();
                }
            };
        });

        const controller = new AbortController();
        const fetchTimeout = setTimeout(() => controller.abort(), 10000);

        const res = await fetch(WHEP_URL, {
            method: 'POST',
            headers: { 'Content-Type': 'application/sdp' },
            body: peerConnection.localDescription.sdp,
            signal: controller.signal
        });
        clearTimeout(fetchTimeout);

        if (res.status !== 201) {
            throw new Error("Stream Not Ready (Code " + res.status + ")");
        }

        const answer = await res.text();
        // Strip loopback candidates from the SDP — mediamtx includes 127.0.0.1
        // candidates which cause ICE to fail when the browser is on a remote machine.
        const filteredAnswer = answer
            .split('\n')
            .filter(line => !(line.startsWith('a=candidate:') && line.includes('127.')))
            .join('\n');
        await peerConnection.setRemoteDescription({ type: 'answer', sdp: filteredAnswer });

    } catch (e) {
        console.warn("WebRTC connection failed:", e.message);
        overlay.innerText = "Waiting for Signal...";
        overlay.style.background = "rgba(255, 165, 0, 0.2)";
        scheduleReconnect(5000); // signal present but stream not ready yet - retry in 5s
    }
}

function toggleMute() {
    const video = document.getElementById('video-input');
    const btn = document.getElementById('mute-btn');
    if (!video) return;
    video.muted = !video.muted;
    btn.textContent = video.muted ? '🔇' : '🔊';
    btn.classList.toggle('unmuted', !video.muted);
    btn.title = video.muted ? 'Unmute' : 'Mute';
}

function setupAudioContext() {
    // This function will connect to the video elements and drive the VU meters
    // Since we don't have real streams in this mockup phase, we can animate random noise 
    // to demonstrate the meters working if requested.
    setInterval(updateFakeMeters, 250);
}

function updateFakeMeters() {
    // Simulating audio levels for UI test
    const meters = ['meter-in-l', 'meter-in-r', 'meter-out-l', 'meter-out-r'];
    meters.forEach(id => {
        const el = document.getElementById(id);
        if (!el) return;
        const width = Math.random() * 80 + 10; // 10% to 90%
        el.style.width = width + '%';

        // Db Value
        const dbId = id.replace('meter', 'val');
        const dbEl = document.getElementById(dbId);
        // Map 0-100 to -60 to 0dB
        const db = Math.floor((width - 100) / 2); // rough map
        if (dbEl) dbEl.innerText = db + 'dB';
    });
}

// --- DESTINATION MODAL MANAGEMENT ---
let selectedPlatformType = 'youtube';

function openDestinationModal() {
    const modal = document.getElementById('destination-modal');
    modal.classList.add('active');
    // Reset form
    document.getElementById('dest-name').value = '';
    document.getElementById('dest-rtmp-url').value = '';
    document.getElementById('dest-playback-url').value = '';
    document.getElementById('dest-bitrate').value = '6000k';
    document.getElementById('dest-audio-bitrate').value = '128k';
    document.getElementById('dest-preset').value = 'veryfast';
    selectedPlatformType = 'youtube';
    updatePlatformSelection();
}

function closeDestinationModal() {
    const modal = document.getElementById('destination-modal');
    modal.classList.remove('active');
}

function selectPlatform(platform) {
    selectedPlatformType = platform;
    updatePlatformSelection();

    // Auto-fill RTMP URL placeholder based on platform
    const rtmpInput = document.getElementById('dest-rtmp-url');
    const nameInput = document.getElementById('dest-name');

    switch (platform) {
        case 'youtube':
            rtmpInput.placeholder = 'rtmp://a.rtmp.youtube.com/live2/xxxx-xxxx-xxxx-xxxx';
            nameInput.placeholder = 'e.g., My YouTube Channel';
            break;
        case 'twitch':
            rtmpInput.placeholder = 'rtmp://live.twitch.tv/app/live_xxxxx_xxxxxxxxxx';
            nameInput.placeholder = 'e.g., My Twitch Stream';
            break;
        case 'facebook':
            rtmpInput.placeholder = 'rtmps://live-api-s.facebook.com:443/rtmp/xxxxx';
            nameInput.placeholder = 'e.g., My Facebook Live';
            break;
        case 'custom':
            rtmpInput.placeholder = 'rtmp://your-server.com/live/stream-key';
            nameInput.placeholder = 'e.g., Custom RTMP Server';
            break;
    }
}

function updatePlatformSelection() {
    document.querySelectorAll('.preset-card').forEach(card => {
        card.classList.remove('selected');
    });
    document.querySelectorAll('.preset-card').forEach(card => {
        const platformName = card.querySelector('.preset-name').textContent.toLowerCase();
        if (platformName === selectedPlatformType ||
            (selectedPlatformType === 'custom' && platformName === 'custom')) {
            card.classList.add('selected');
        }
    });
}

async function saveDestination() {
    const name = document.getElementById('dest-name').value.trim();
    const rtmpUrl = document.getElementById('dest-rtmp-url').value.trim();
    const playbackUrl = document.getElementById('dest-playback-url').value.trim();
    const bitrate = document.getElementById('dest-bitrate').value.trim();
    const audioBitrate = document.getElementById('dest-audio-bitrate').value.trim();
    const preset = document.getElementById('dest-preset').value;

    // Validation
    if (!name) {
        alert('Please enter a destination name');
        return;
    }
    if (!rtmpUrl || !rtmpUrl.startsWith('rtmp')) {
        alert('Please enter a valid RTMP URL');
        return;
    }

    // Create new destination object
    const newDestination = {
        type: selectedPlatformType,
        name: name,
        rtmp_url: rtmpUrl,
        playback_url: playbackUrl || '',
        bitrate: bitrate,
        audio_bitrate: audioBitrate,
        preset: preset
    };

    logEvent(`Saving new destination: ${name}...`);

    try {
        // Call API to save configuration
        const result = await API.addDestination(newDestination);

        if (result.success) {
            logEvent(`✓ Destination "${name}" added successfully`);
            closeDestinationModal();
            // Reload config to show new destination
            await loadConfig();
        } else {
            alert('Failed to save destination: ' + (result.error || 'Unknown error'));
            logEvent(`✗ Failed to save destination: ${result.error}`);
        }
    } catch (e) {
        console.error('Save error:', e);
        alert('Error saving destination: ' + e.message);
        logEvent(`✗ Error: ${e.message}`);
    }
}

// Close modal when clicking outside
document.addEventListener('click', (e) => {
    const modal = document.getElementById('destination-modal');
    if (e.target === modal) {
        closeDestinationModal();
    }
});

// --- EDIT DESTINATION ---
function editDestination(destId) {
    // Find the destination
    const dest = STATE.config.broadcast.destinations.find(d => d.id === destId);
    if (!dest) {
        alert('Destination not found');
        return;
    }

    // Open modal and populate with existing values
    openDestinationModal();
    document.getElementById('dest-name').value = dest.name;
    document.getElementById('dest-rtmp-url').value = dest.rtmp_url;
    document.getElementById('dest-playback-url').value = dest.playback_url || '';
    document.getElementById('dest-bitrate').value = dest.bitrate;
    document.getElementById('dest-audio-bitrate').value = dest.audio_bitrate;
    document.getElementById('dest-preset').value = dest.preset;
    selectedPlatformType = dest.type;
    updatePlatformSelection();

    // Change button text and function
    const saveBtn = document.querySelector('.modal-footer .btn-primary');
    saveBtn.textContent = 'UPDATE DESTINATION';
    saveBtn.onclick = () => updateDestination(destId);
}

async function updateDestination(destId) {
    const name = document.getElementById('dest-name').value.trim();
    const rtmpUrl = document.getElementById('dest-rtmp-url').value.trim();
    const playbackUrl = document.getElementById('dest-playback-url').value.trim();
    const bitrate = document.getElementById('dest-bitrate').value.trim();
    const audioBitrate = document.getElementById('dest-audio-bitrate').value.trim();
    const preset = document.getElementById('dest-preset').value;

    // Validation
    if (!name) {
        alert('Please enter a destination name');
        return;
    }
    if (!rtmpUrl || !rtmpUrl.startsWith('rtmp')) {
        alert('Please enter a valid RTMP URL');
        return;
    }

    logEvent(`Updating destination: ${name}...`);

    try {
        const result = await API.updateDestination(destId, {
            type: selectedPlatformType,
            name: name,
            rtmp_url: rtmpUrl,
            playback_url: playbackUrl || '',
            bitrate: bitrate,
            audio_bitrate: audioBitrate,
            preset: preset
        });

        if (result.success) {
            logEvent(`✓ Destination "${name}" updated successfully`);
            closeDestinationModal();
            await loadConfig();

            // Reset button
            const saveBtn = document.querySelector('.modal-footer .btn-primary');
            saveBtn.textContent = 'ADD DESTINATION';
            saveBtn.onclick = saveDestination;
        } else {
            alert('Failed to update destination: ' + (result.error || 'Unknown error'));
            logEvent(`✗ Failed to update destination: ${result.error}`);
        }
    } catch (e) {
        console.error('Update error:', e);
        alert('Error updating destination: ' + e.message);
        logEvent(`✗ Error: ${e.message}`);
    }
}

// --- DELETE DESTINATION ---
async function deleteDestination(destId, destName) {
    if (!confirm(`Delete destination "${destName}"?\n\nThis action cannot be undone.`)) {
        return;
    }

    logEvent(`Deleting destination: ${destName}...`);

    try {
        const result = await API.deleteDestination(destId);

        if (result.success) {
            logEvent(`✓ Destination "${destName}" deleted successfully`);
            await loadConfig();

            // If deleted destination was selected, clear selection
            if (STATE.selectedDestId === destId) {
                STATE.selectedDestId = null;
            }
        } else {
            alert('Failed to delete destination: ' + (result.error || 'Unknown error'));
            logEvent(`✗ Failed to delete destination: ${result.error}`);
        }
    } catch (e) {
        console.error('Delete error:', e);
        alert('Error deleting destination: ' + e.message);
        logEvent(`✗ Error: ${e.message}`);
    }
}

// --- PROFILE EDIT FUNCTIONALITY ---
function editProfile(profileId) {
    // Find the profile
    const profile = STATE.profiles.find(p => p.id === profileId);
    if (!profile) {
        alert('Profile not found');
        return;
    }

    // Show edit options
    const choice = confirm(
        `Edit Profile: ${profile.name}\n\n` +
        `Click OK to edit STREAM KEY (rtmp_url)\n` +
        `Click Cancel to edit PLAYBACK URL`
    );

    if (choice) {
        // Edit stream key
        editStreamKey(profileId, profile);
    } else {
        // Edit playback URL
        editPlaybackUrl(profileId, profile);
    }
}

function editStreamKey(profileId, profile) {
    const currentKey = profile.endpoint?.rtmp_url || '';
    const message = `Edit Stream Key for: ${profile.name}\n\n` +
                   `Current: ${currentKey}\n\n` +
                   `Enter new RTMP URL with stream key:\n` +
                   `(e.g., rtmp://a.rtmp.youtube.com/live2/YOUR-KEY)`;

    const newKey = prompt(message, currentKey);

    if (newKey === null) return; // Cancelled
    if (!newKey.startsWith('rtmp')) {
        alert('Stream key must start with rtmp:// or rtmps://');
        return;
    }

    // Save the profile
    saveProfileUpdate(profileId, { rtmp_url: newKey });
}

function editPlaybackUrl(profileId, profile) {
    const currentUrl = profile.endpoint?.playback_url || '';
    const message = `Edit Playback URL for: ${profile.name}\n\n` +
                   `Current: ${currentUrl || 'Not set'}\n\n` +
                   `Enter YouTube Live URL:\n` +
                   `(e.g., https://youtube.com/live/VIDEO_ID or https://youtube.com/watch?v=VIDEO_ID)`;

    const newUrl = prompt(message, currentUrl);

    if (newUrl === null) return; // Cancelled

    // Save the profile
    saveProfileUpdate(profileId, { playback_url: newUrl });
}

async function saveProfileUpdate(profileId, updates) {
    const updateType = updates.rtmp_url ? 'stream key' : 'playback URL';
    logEvent(`Updating ${updateType} for ${profileId}...`);

    const response = await fetch(`${MONITOR_API_BASE}/api/profiles/${profileId}/update`, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify(updates)
    });

    if (!response.ok) {
        const text = await response.text();
        throw new Error(`HTTP ${response.status}: ${text}`);
    }

    const result = await response.json();

    if (!result.success) {
        throw new Error(result.error || 'Unknown error');
    }

    logEvent(`✓ Profile updated successfully`);
    await loadProfiles();
}

// Start
init();
// --- ENHANCED PROFILE EDIT WITH MODAL ---

let currentEditingProfile = null;
let currentEditingField = null;

function editProfile(profileId) {
    // Find the profile
    const profile = STATE.profiles.find(p => p.id === profileId);
    if (!profile) {
        alert('Profile not found');
        return;
    }

    currentEditingProfile = profile;

    // Populate modal
    document.getElementById('edit-profile-name').textContent = profile.name || profile.id;
    document.getElementById('edit-profile-platform').textContent = profile.endpoint?.platform || 'Unknown Platform';

    // Show modal
    document.getElementById('profile-edit-modal').classList.add('active');

    // Hide edit form, show options
    document.getElementById('edit-form-container').style.display = 'none';
    document.querySelector('.edit-option-cards').style.display = 'flex';

    logEvent(`Editing profile: ${profile.name || profile.id}`);
}

function closeProfileEditModal() {
    document.getElementById('profile-edit-modal').classList.remove('active');
    currentEditingProfile = null;
    currentEditingField = null;
}

function showEditField(fieldType) {
    if (!currentEditingProfile) return;

    currentEditingField = fieldType;
    const input = document.getElementById('edit-field-input');
    const label = document.getElementById('edit-field-label');
    const hint = document.getElementById('edit-field-hint');

    // Hide option cards
    document.querySelector('.edit-option-cards').style.display = 'none';

    // Show form
    document.getElementById('edit-form-container').style.display = 'block';

    if (fieldType === 'stream-key') {
        label.textContent = '🔑 Stream Key (RTMP URL)';
        input.value = currentEditingProfile.endpoint?.rtmp_url || '';
        input.placeholder = 'rtmp://a.rtmp.youtube.com/live2/YOUR-STREAM-KEY';
        hint.textContent = 'Complete RTMP URL including your unique stream key';
    } else if (fieldType === 'playback-url') {
        label.textContent = '📺 Playback URL';
        input.value = currentEditingProfile.endpoint?.playback_url || '';
        input.placeholder = 'https://youtube.com/live/YOUR-VIDEO-ID';
        hint.textContent = 'URL where viewers can watch your live stream';
    }

    // Reset save button state
    const saveBtn = document.querySelector('#edit-form-container .btn-primary');
    saveBtn.disabled = false;
    saveBtn.innerHTML = '<span style="margin-right:0.5rem;">✓</span> Save Changes';

    // Focus input
    setTimeout(() => input.focus(), 100);
}

function hideEditField() {
    // Show option cards
    document.querySelector('.edit-option-cards').style.display = 'flex';

    // Hide form
    document.getElementById('edit-form-container').style.display = 'none';

    currentEditingField = null;
}

async function saveProfileField() {
    if (!currentEditingProfile || !currentEditingField) return;

    const input = document.getElementById('edit-field-input');
    const newValue = input.value.trim();

    // Prepare update data
    const updates = {};
    if (currentEditingField === 'stream-key') {
        updates.rtmp_url = newValue;
    } else if (currentEditingField === 'playback-url') {
        updates.playback_url = newValue;
    }

    // Disable button during save
    const saveBtn = document.querySelector('#edit-form-container .btn-primary');
    saveBtn.disabled = true;
    saveBtn.innerHTML = '<span style="margin-right:0.5rem;">⏳</span> Saving...';

    try {
        await saveProfileUpdate(currentEditingProfile.profile_id || currentEditingProfile.id, updates);

        // Show success in the button
        saveBtn.disabled = false;
        saveBtn.innerHTML = '<span style="margin-right:0.5rem;">✓</span> Saved!';

        // Success animation
        const formContainer = document.getElementById('edit-form-container');
        formContainer.classList.add('profile-edit-success');
        setTimeout(() => formContainer.classList.remove('profile-edit-success'), 600);

        // Close modal after success
        setTimeout(() => {
            closeProfileEditModal();
        }, 800);

    } catch (e) {
        console.error('Save error:', e);
        logEvent(`✗ Error: ${e.message}`);
        // Re-enable button on error and show error state
        saveBtn.disabled = false;
        saveBtn.innerHTML = '<span style="margin-right:0.5rem;">✗</span> Failed - Retry';
    }
}

// Close modal when clicking outside
document.addEventListener('click', (e) => {
    const modal = document.getElementById('profile-edit-modal');
    if (e.target === modal) {
        closeProfileEditModal();
    }
});

// ESC key to close
document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
        const modal = document.getElementById('profile-edit-modal');
        if (modal && modal.classList.contains('active')) {
            closeProfileEditModal();
        }
    }
});
