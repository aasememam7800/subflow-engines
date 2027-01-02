"""Qt binding layer for the Media Player Engine. — سراج

Qt-independent panel model + binding spec, ready to wire into the
Sardoon shell at Aasem's order: the video surface embeds by native
window id (``wid``), controls are Arabic RTL on the dark theme,
automation objectNames are unique and separate from styling names,
and the current subtitle cue follows playback position so the
editor highlights the line being heard. No Qt import here: the
shell owns widgets, this layer owns state and labels.
"""
from __future__ import annotations

from .player import PlayerController, PlayerError

BINDING_SPEC = {
    "signals": [
        "positionChanged(float)", "durationChanged(float)",
        "stateChanged(str)", "bufferingChanged(float)",
        "tracksChanged()", "errorOccurred(str, str)",
        "currentCueChanged(int)",
    ],
    "slots": [
        "openPath(str)", "play()", "pause()", "togglePlay()",
        "stop()", "seekSeconds(float)", "seekRelative(float)",
        "setRate(float)", "setVolume(float)", "setMute(bool)",
        "selectAudioTrack(int)", "selectSubtitleTrack(int)",
        "setAudioDelay(float)", "setSubtitleDelay(float)",
        "setHwdec(bool)",
    ],
    "object_names": {
        "panel": "mediaPlayerPanel",
        "video_surface": "mediaPlayerVideoSurface",
        "play_button": "mediaPlayerPlayButton",
        "stop_button": "mediaPlayerStopButton",
        "seek_slider": "mediaPlayerSeekSlider",
        "position_label": "mediaPlayerPositionLabel",
        "duration_label": "mediaPlayerDurationLabel",
        "volume_slider": "mediaPlayerVolumeSlider",
        "mute_button": "mediaPlayerMuteButton",
        "rate_combo": "mediaPlayerRateCombo",
        "audio_track_combo": "mediaPlayerAudioTrackCombo",
        "subtitle_track_combo": "mediaPlayerSubtitleTrackCombo",
        "hwdec_check": "mediaPlayerHwdecCheck",
        "state_label": "mediaPlayerStateLabel",
    },
    "embed": "pass int(widget.winId()) as wid at backend creation; "
             "recreate the backend when the surface is reparented",
    "polling": "QTimer 100 ms -> controller.pump(); events drive "
               "the signals above, widgets never poll the backend",
}

LABELS_AR = {
    "play": "تشغيل", "pause": "إيقاف مؤقت", "stop": "إيقاف",
    "mute": "كتم", "unmute": "إلغاء الكتم", "rate": "السرعة",
    "volume": "الصوت", "audio_track": "مسار الصوت",
    "subtitle_track": "مسار الترجمة", "off": "بدون",
    "hwdec": "تسريع بالهاردوير",
    "states": {"idle": "جاهز", "loading": "بيحمّل",
               "playing": "بيشتغل", "paused": "واقف مؤقتًا",
               "buffering": "بيخزّن مؤقتًا", "ended": "خلص",
               "error": "فيه خطأ"},
}

# Dark-theme semantic tokens; the shell maps them to its palette.
THEME_TOKENS = {"surface": "surface", "text": "text",
                "muted": "muted", "accent": "accent",
                "error": "error", "border": "border"}


def format_time(seconds) -> str:
    if seconds is None or seconds < 0:
        return "--:--"
    total = int(seconds)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


class CueSync:
    """Maps playback position to the editor's current cue index."""

    def __init__(self, cues):
        # cues: iterable of (start, end) seconds, editor order.
        self._cues = [(float(s), float(e)) for s, e in cues]
        for start, end in self._cues:
            if end < start:
                raise PlayerError("invalid_argument",
                                  "cue end before its start")
        self.current = -1

    def update(self, position):
        """Return (index, changed). -1 = between cues / before first."""
        index = -1
        for i, (start, end) in enumerate(self._cues):
            if start <= position < end:
                index = i
                break
            if start > position:
                break
        changed = index != self.current
        self.current = index
        return index, changed


class PlayerPanelModel:
    """State the Qt panel renders; every action goes to the controller."""

    direction = "rtl"

    def __init__(self, controller: PlayerController, cues=()):
        self.controller = controller
        self.cue_sync = CueSync(cues)
        self.error_code = ""
        self.error_message = ""
        controller.on_event(self._on_event)

    def _on_event(self, event):
        if event.kind == "error":
            self.error_code = event.error or "backend_error"
            self.error_message = event.message

    @property
    def state(self):
        return self.controller.state

    @property
    def state_label_ar(self):
        return LABELS_AR["states"].get(self.state, self.state)

    @property
    def play_label_ar(self):
        return LABELS_AR["pause"] if self.state == "playing" \
            else LABELS_AR["play"]

    @property
    def position_label(self):
        return format_time(self.controller.position)

    @property
    def duration_label(self):
        return format_time(self.controller.duration)

    @property
    def seek_fraction(self):
        duration = self.controller.duration
        if duration is None or duration <= 0 \
                or self.controller.position < 0:
            return 0.0
        return max(0.0, min(1.0, self.controller.position / duration))

    def toggle_play(self):
        if self.state == "playing":
            return self.controller.pause()
        return self.controller.play()

    def track_rows(self, kind):
        rows = [{"id": -1, "label": LABELS_AR["off"],
                 "selected": not any(
                     t.selected
                     for t in self.controller.tracks(kind))}] \
            if kind in ("audio", "subtitle") else []
        for track in self.controller.tracks(kind):
            label = track.language or track.codec or str(track.id)
            if track.title:
                label = f"{label} — {track.title}"
            rows.append({"id": track.id, "label": label,
                         "selected": track.selected})
        return rows

    def snapshot(self):
        index, _ = self.cue_sync.update(
            max(0.0, self.controller.position))
        return {
            "direction": self.direction,
            "state": self.state,
            "state_label_ar": self.state_label_ar,
            "play_label_ar": self.play_label_ar,
            "position_label": self.position_label,
            "duration_label": self.duration_label,
            "seek_fraction": self.seek_fraction,
            "current_cue": index,
            "audio_tracks": self.track_rows("audio"),
            "subtitle_tracks": self.track_rows("subtitle"),
            "error_code": self.error_code,
            "object_names": dict(BINDING_SPEC["object_names"]),
            "theme_tokens": dict(THEME_TOKENS),
        }
