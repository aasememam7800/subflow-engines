/* Native tests against the fake backend: validation and the state
 * machine above the backend. Build with -DSP_TEST_FAKE. — سراج */
#include "sardoon_player.h"

#include <cmath>
#include <cstdio>
#include <limits>

static int failures = 0;
#define CHECK(cond)                                                     \
    do {                                                                \
        if (!(cond)) {                                                  \
            std::printf("FAIL %s:%d %s\n", __FILE__, __LINE__, #cond);  \
            ++failures;                                                 \
        }                                                               \
    } while (0)

int main() {
    sp_player *p = nullptr;
    char err[256] = {0};
    CHECK(sp_create(0, 0, &p, err, sizeof(err)) == SP_OK);
    CHECK(p != nullptr);
    CHECK(sp_get_state(p) == SP_STATE_IDLE);

    /* Invalid state / argument refusals are named, not crashes. */
    CHECK(sp_play(p) == SP_ERR_INVALID_STATE);
    CHECK(sp_pause(p) == SP_ERR_INVALID_STATE);
    CHECK(sp_open(p, "") == SP_ERR_INVALID_ARGUMENT);
    CHECK(sp_open(p, nullptr) == SP_ERR_INVALID_ARGUMENT);
    CHECK(sp_set_rate(p, 0.1) == SP_ERR_INVALID_ARGUMENT);
    CHECK(sp_set_rate(p, 4.1) == SP_ERR_INVALID_ARGUMENT);
    CHECK(sp_set_rate(p, std::numeric_limits<double>::quiet_NaN()) ==
          SP_ERR_INVALID_ARGUMENT);
    CHECK(sp_set_volume(p, -1) == SP_ERR_INVALID_ARGUMENT);
    CHECK(sp_set_volume(p, 131) == SP_ERR_INVALID_ARGUMENT);
    CHECK(sp_set_audio_delay(p, 11) == SP_ERR_INVALID_ARGUMENT);
    CHECK(sp_set_subtitle_delay(p, -11) == SP_ERR_INVALID_ARGUMENT);
    CHECK(sp_select_track(p, 0, -1) == SP_ERR_INVALID_ARGUMENT);
    CHECK(sp_select_track(p, 3, 1) == SP_ERR_INVALID_ARGUMENT);
    CHECK(sp_select_track(p, 1, -2) == SP_ERR_INVALID_ARGUMENT);

    /* Happy path through the state machine. */
    CHECK(sp_open(p, "movie.mkv") == SP_OK);
    CHECK(sp_get_state(p) == SP_STATE_LOADING);
    sp_event e{};
    CHECK(sp_poll_event(p, &e) == 1);
    CHECK(e.kind == SP_EVENT_STATE && e.state == SP_STATE_LOADING);
    CHECK(sp_seek(p, -5, 0) == SP_ERR_INVALID_ARGUMENT);
    CHECK(sp_seek(p, 30, 0) == SP_OK);
    CHECK(sp_seek(p, -5, 1) == SP_OK);
    CHECK(sp_set_rate(p, 1.5) == SP_OK);
    CHECK(sp_set_volume(p, 80) == SP_OK);
    CHECK(sp_set_mute(p, 1) == SP_OK);
    CHECK(sp_select_track(p, 1, 2) == SP_OK);
    CHECK(sp_select_track(p, 2, -1) == SP_OK);
    CHECK(sp_set_audio_delay(p, 0.25) == SP_OK);
    CHECK(sp_set_subtitle_delay(p, -0.5) == SP_OK);
    CHECK(sp_set_hwdec(p, 1) == SP_OK);

    sp_track tracks[4];
    CHECK(sp_get_tracks(p, tracks, 4) == 2);
    CHECK(tracks[0].kind == 0 && tracks[0].width == 640);
    CHECK(tracks[1].kind == 1 && tracks[1].channels == 2);

    CHECK(sp_stop(p) == SP_OK);
    CHECK(sp_get_state(p) == SP_STATE_IDLE);
    CHECK(sp_get_position(p) == -1);

    /* Null player never crashes. */
    CHECK(sp_play(nullptr) == SP_ERR_INVALID_ARGUMENT);
    CHECK(sp_poll_event(nullptr, &e) == 0);
    sp_destroy(nullptr);
    sp_destroy(p);

    if (failures == 0) std::printf("native tests: all passed\n");
    return failures ? 1 : 0;
}
