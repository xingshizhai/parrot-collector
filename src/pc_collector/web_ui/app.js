/* === Parrot Collector Dashboard — vanilla JS === */
(function () {
    "use strict";

    // ── DOM references ──────────────────────────────────────────────────
    var statusDot    = document.getElementById("status-dot");
    var statusText   = document.getElementById("status-text");
    var sessionId    = document.getElementById("session-id");
    var clientAddr   = document.getElementById("client-addr");
    var uptimeEl     = document.getElementById("uptime");
    var btnStart     = document.getElementById("btn-start");
    var btnStop      = document.getElementById("btn-stop");
    var deviceCapturing = document.getElementById("device-capturing");
    var statVideo    = document.getElementById("stat-video");
    var statAudio    = document.getElementById("stat-audio");
    var statLevel    = document.getElementById("stat-level");
    var levelDbfs    = document.getElementById("level-dbfs");
    var previewImg   = document.getElementById("preview-img");
    var previewPh    = document.getElementById("preview-placeholder");
    var sessionsBody = document.getElementById("sessions-body");
    var canvas       = document.getElementById("waveform-canvas");
    var ctx          = canvas.getContext("2d");

    // ── State ───────────────────────────────────────────────────────────
    var audioHistory = [];    // rolling 30s of {time, level}
    var MAX_HISTORY  = 60;    // 60 samples at 500ms = 30s
    var isConnected  = false;

    // ── SSE connection ──────────────────────────────────────────────────
    function connectSSE() {
        var evtSource = new EventSource("/events");

        evtSource.addEventListener("state", function (e) {
            var data = JSON.parse(e.data);
            onStateUpdate(data);
        });

        evtSource.onerror = function () {
            isConnected = false;
            updateStatusUI(false);
        };

        evtSource.onopen = function () {
            isConnected = true;
            updateStatusUI(true);
        };
    }

    function onStateUpdate(data) {
        isConnected = data.connected;
        updateStatusUI(data.connected);

        if (data.session_id) {
            sessionId.textContent = data.session_id;
        }

        var level = data.audio_level;
        if (typeof level === "number") {
            statLevel.textContent = level.toFixed(1) + " dBFS";
            levelDbfs.textContent = level.toFixed(1) + " dBFS";
            audioHistory.push({ time: Date.now(), level: level });
            if (audioHistory.length > MAX_HISTORY) {
                audioHistory.shift();
            }
            drawWaveform();
        }

        if (typeof data.frame_count_video === "number") {
            statVideo.textContent = data.frame_count_video.toLocaleString();
        }
        if (typeof data.frame_count_audio === "number") {
            statAudio.textContent = data.frame_count_audio.toLocaleString();
        }

        // Device capture status
        if (data.capturing !== undefined) {
            deviceCapturing.textContent = data.capturing ? "Capturing" : "Idle";
            deviceCapturing.style.color = data.capturing ? "var(--accent-green)" : "var(--text-secondary)";
        }

        // Enable control buttons when connected
        if (data.connected) {
            btnStart.disabled = false;
            btnStop.disabled = false;
            if (data.capturing) {
                btnStart.disabled = true;
                btnStop.disabled = false;
            } else {
                btnStart.disabled = false;
                btnStop.disabled = true;
            }
        } else {
            btnStart.disabled = true;
            btnStop.disabled = true;
            deviceCapturing.textContent = "--";
        }
    }

    function updateStatusUI(connected) {
        if (connected) {
            statusDot.classList.add("connected");
            statusText.textContent = "Connected";
            statusText.style.color = "var(--accent-green)";
        } else {
            statusDot.classList.remove("connected");
            statusText.textContent = "Disconnected";
            statusText.style.color = "var(--text-secondary)";
        }
    }

    // ── Device control ──────────────────────────────────────────────────
    function sendControl(cmd) {
        fetch("/api/control", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(cmd),
        })
        .then(function (resp) { return resp.json(); })
        .then(function (data) {
            if (data.error) {
                alert("Error: " + data.error);
            }
        })
        .catch(function (err) {
            alert("Failed to send command: " + err.message);
        });
    }

    function sendConfig(config) {
        fetch("/api/config", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(config),
        })
        .then(function (resp) { return resp.json(); })
        .then(function (data) {
            if (data.error) {
                alert("Error: " + data.error);
            } else {
                alert("Configuration applied successfully");
                closeConfig();
            }
        })
        .catch(function (err) {
            alert("Failed to apply config: " + err.message);
        });
    }

    btnStart.addEventListener("click", function () {
        sendControl({ cmd: "start_capture" });
    });

    btnStop.addEventListener("click", function () {
        sendControl({ cmd: "stop_capture" });
    });

    // ── Config modal ────────────────────────────────────────────────────
    document.getElementById("btn-config").addEventListener("click", function () {
        document.getElementById("config-modal").style.display = "flex";
    });

    window.closeConfig = function () {
        document.getElementById("config-modal").style.display = "none";
    };

    document.getElementById("config-form").addEventListener("submit", function (e) {
        e.preventDefault();
        var config = {
            width:   parseInt(document.getElementById("cfg-width").value),
            height:  parseInt(document.getElementById("cfg-height").value),
            fps:     parseInt(document.getElementById("cfg-fps").value),
            bitrate: parseInt(document.getElementById("cfg-bitrate").value),
            codec:   document.getElementById("cfg-codec").value,
            fmt:     document.getElementById("cfg-fmt").value,
        };
        sendConfig(config);
    });

    // ── Waveform drawing ────────────────────────────────────────────────
    function drawWaveform() {
        var w = canvas.width;
        var h = canvas.height;
        var dpr = window.devicePixelRatio || 1;

        var rect = canvas.getBoundingClientRect();
        canvas.width  = rect.width * dpr;
        canvas.height = rect.height * dpr;
        ctx.scale(dpr, dpr);
        w = rect.width;
        h = rect.height;

        ctx.fillStyle = "#0d1117";
        ctx.fillRect(0, 0, w, h);

        ctx.strokeStyle = "#21262d";
        ctx.lineWidth = 1;
        for (var y = 0; y < 5; y++) {
            var gy = (h / 4) * y;
            ctx.beginPath();
            ctx.moveTo(0, gy);
            ctx.lineTo(w, gy);
            ctx.stroke();
        }

        ctx.fillStyle = "#484f58";
        ctx.font = "10px monospace";
        ctx.fillText("0 dB", 4, 12);
        ctx.fillText("-60 dB", 4, h - 4);

        if (audioHistory.length < 2) return;

        var barW = Math.max(2, (w / MAX_HISTORY) - 1);
        var dBRange = 60;

        for (var i = 0; i < audioHistory.length; i++) {
            var sample = audioHistory[i];
            var norm = Math.max(0, (sample.level + 60) / 60);
            var barH = norm * (h - 20);
            var x = (w / MAX_HISTORY) * i;

            var r, g;
            if (norm > 0.6) {
                r = Math.floor(63 + (255 - 63) * (1 - norm) / 0.4);
                g = 185;
            } else if (norm > 0.3) {
                r = 210;
                g = Math.floor(153 * norm / 0.3);
            } else {
                r = 248;
                g = Math.floor(81 * norm / 0.3);
            }

            ctx.fillStyle = "rgb(" + r + "," + g + ",73)";
            ctx.fillRect(x, h - barH - 16, barW, barH);
        }
    }

    // ── Video preview polling ───────────────────────────────────────────
    var previewErrorCount = 0;

    function fetchPreview() {
        fetch("/api/preview.jpg")
            .then(function (resp) {
                if (!resp.ok) throw new Error("No preview");
                return resp.blob();
            })
            .then(function (blob) {
                previewErrorCount = 0;
                previewImg.src = URL.createObjectURL(blob);
                previewImg.classList.add("visible");
                previewPh.style.display = "none";
            })
            .catch(function () {
                previewErrorCount++;
                if (previewErrorCount > 3) {
                    previewImg.classList.remove("visible");
                    previewPh.style.display = "";
                }
            });
    }

    // ── Sessions table ──────────────────────────────────────────────────
    function fetchSessions() {
        fetch("/api/sessions")
            .then(function (resp) { return resp.json(); })
            .then(function (data) {
                if (!data.sessions || data.sessions.length === 0) {
                    sessionsBody.innerHTML =
                        '<tr><td colspan="6" class="empty">No sessions recorded</td></tr>';
                    return;
                }
                var html = "";
                data.sessions.forEach(function (s) {
                    var dur = s.duration_ms
                        ? (s.duration_ms / 1000).toFixed(0) + "s"
                        : "ongoing";
                    html += "<tr>" +
                        "<td>" + s.session_id + "</td>" +
                        "<td>" + formatTime(s.start_time) + "</td>" +
                        "<td>" + dur + "</td>" +
                        "<td>" + s.video_frames + "</td>" +
                        "<td>" + s.audio_frames + "</td>" +
                        "<td>" + s.resolution + "</td>" +
                        "</tr>";
                });
                sessionsBody.innerHTML = html;
            });
    }

    function formatTime(iso) {
        if (!iso) return "--";
        var d = new Date(iso);
        return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    }

    // ── Initial data load ───────────────────────────────────────────────
    function fetchInitialStatus() {
        fetch("/api/status")
            .then(function (resp) { return resp.json(); })
            .then(function (data) {
                updateStatusUI(data.connected);
                if (data.session_id) sessionId.textContent = data.session_id;
                if (data.client_address) clientAddr.textContent = data.client_address;
                if (typeof data.uptime_s === "number") {
                    uptimeEl.textContent = data.uptime_s.toFixed(0) + "s";
                }
                if (typeof data.audio_level_dbfs === "number") {
                    statLevel.textContent = data.audio_level_dbfs.toFixed(1) + " dBFS";
                }
                if (data.capturing !== undefined) {
                    deviceCapturing.textContent = data.capturing ? "Capturing" : "Idle";
                    deviceCapturing.style.color = data.capturing ? "var(--accent-green)" : "var(--text-secondary)";
                }
            });
    }

    // ── Uptime ticker ───────────────────────────────────────────────────
    var uptimeCounter = 0;
    setInterval(function () {
        uptimeCounter++;
        uptimeEl.textContent = uptimeCounter + "s";
    }, 1000);

    // ── Boot ────────────────────────────────────────────────────────────
    fetchInitialStatus();
    fetchSessions();
    connectSSE();
    setInterval(fetchPreview, 2000);
    setInterval(fetchSessions, 30000);
    drawWaveform();
    window.addEventListener("resize", drawWaveform);
})();
