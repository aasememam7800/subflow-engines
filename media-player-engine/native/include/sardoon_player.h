/* Media Player Engine — C ABI for the Sardoon host. — سراج
 *
 * The host (Python/Qt) talks only to this ABI. The implementation
 * wraps libmpv loaded dynamically at runtime: a missing libmpv is a
 * named refusal (SP_ERR_BACKEND_MISSING), never a crash and never a
 * silent fallback to another player. No network, no download: media
 * is local files only unless the host explicitly opens a stream URL
 * it obtained with the user's consent (the engine never fetches
 * anything on its own).
 */
#ifndef SARDOON_PLAYER_H
#define SARDOON_PLAYER_H

#ifdef __cplusplus
extern "C" {
#endif

typedef struct sp_player sp_player;

typedef enum sp_error {
    SP_OK = 0,
    SP_ERR_BACKEND_MISSING = 1,   /* libmpv not found / not loadable */
    SP_ERR_BACKEND_SYMBOL = 2,    /* libmpv missing a required symbol */
    SP_ERR_INVALID_ARGUMENT = 3,  /* value outside the announced range */
    SP_ERR_INVALID_STATE = 4,     /* command not valid in this state */
    SP_ERR_FILE_NOT_FOUND = 5,
    SP_ERR_UNSUPPORTED = 6,       /* container/codec/DRM the backend refuses */
    SP_ERR_BACKEND = 7            /* classified backend failure, see message */
} sp_error;

typedef enum sp_state {
    SP_STATE_IDLE = 0,
    SP_STATE_LOADING = 1,
    SP_STATE_PLAYING = 2,
    SP_STATE_PAUSED = 3,
    SP_STATE_BUFFERING = 4,
    SP_STATE_ENDED = 5,
    SP_STATE_ERROR = 6
} sp_state;

typedef enum sp_event_kind {
    SP_EVENT_STATE = 0,
    SP_EVENT_POSITION = 1,   /* value = seconds */
    SP_EVENT_DURATION = 2,   /* value = seconds, -1 = unknown/live */
    SP_EVENT_BUFFERING = 3,  /* value = percent 0..100 */
    SP_EVENT_TRACKS = 4,     /* track list changed; re-read tracks */
    SP_EVENT_ERROR = 5,      /* error + message */
    SP_EVENT_ENDED = 6
} sp_event_kind;

typedef struct sp_event {
    sp_event_kind kind;
    sp_state state;
    double value;
    sp_error error;
    char message[256];
} sp_event;

typedef struct sp_track {
    long long id;
    int kind;              /* 0 video, 1 audio, 2 subtitle */
    char codec[64];
    char language[16];     /* may be empty when untagged */
    char title[128];
    int selected;
    int width, height;     /* video only, else 0 */
    int channels;          /* audio only, else 0 */
    int sample_rate;       /* audio only, else 0 */
} sp_track;

/* Create. wid != 0 embeds video into the host window (Qt winId);
 * wid == 0 is audio-only/headless. hwdec: 0 off, 1 auto-safe
 * (announced to the user; never silently forced). */
sp_error sp_create(long long wid, int hwdec, sp_player **out,
                   char *errbuf, int errbuf_size);
void sp_destroy(sp_player *p);

sp_error sp_open(sp_player *p, const char *path_utf8);
sp_error sp_play(sp_player *p);
sp_error sp_pause(sp_player *p);
sp_error sp_stop(sp_player *p);
sp_error sp_seek(sp_player *p, double seconds, int relative);
sp_error sp_set_rate(sp_player *p, double rate);        /* 0.25..4.0 */
sp_error sp_set_volume(sp_player *p, double percent);   /* 0..130 */
sp_error sp_set_mute(sp_player *p, int mute);
sp_error sp_select_track(sp_player *p, int kind, long long track_id); /* id -1 = off (audio/subtitle) */
sp_error sp_set_audio_delay(sp_player *p, double seconds);    /* -10..10 */
sp_error sp_set_subtitle_delay(sp_player *p, double seconds); /* -10..10 */
sp_error sp_set_hwdec(sp_player *p, int hwdec);

/* Non-blocking: returns 1 when an event was written, 0 when empty. */
int sp_poll_event(sp_player *p, sp_event *out);
sp_state sp_get_state(sp_player *p);
double sp_get_position(sp_player *p);  /* seconds, -1 unknown */
double sp_get_duration(sp_player *p);  /* seconds, -1 unknown/live */
/* Fills up to capacity tracks, returns total track count. */
int sp_get_tracks(sp_player *p, sp_track *out, int capacity);

const char *sp_error_name(sp_error e);
const char *sp_version(void);

#ifdef __cplusplus
}
#endif
#endif
