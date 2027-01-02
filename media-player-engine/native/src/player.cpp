/* Media Player Engine — C++17 core wrapping libmpv. — سراج
 *
 * libmpv is loaded dynamically (LoadLibrary/dlopen) so the engine
 * ships without a hard link dependency: absence is the named refusal
 * backend_missing, a missing symbol is backend_symbol_missing, and
 * neither ever crashes the host nor falls back silently to another
 * player. Validation and the state machine live here, above the
 * backend, so they hold identically for the real backend and the
 * fake backend the native tests drive.
 */
#include "sardoon_player.h"

#include <cmath>
#include <cstring>
#include <deque>
#include <memory>
#include <string>
#include <vector>

#if defined(_WIN32)
#include <windows.h>
#else
#include <dlfcn.h>
#endif

namespace {

struct Backend {
    virtual ~Backend() = default;
    virtual sp_error command(const std::vector<std::string> &args,
                             std::string &err) = 0;
    virtual sp_error set_double(const char *name, double v,
                                std::string &err) = 0;
    virtual sp_error set_string(const char *name, const char *v,
                                std::string &err) = 0;
    /* Drain backend events into the queue; update position/duration. */
    virtual void pump(std::deque<sp_event> &queue, double &position,
                      double &duration, sp_state &state) = 0;
    virtual std::vector<sp_track> tracks() = 0;
};

sp_event make_event(sp_event_kind kind, sp_state state, double value,
                    sp_error error, const std::string &message) {
    sp_event e{};
    e.kind = kind;
    e.state = state;
    e.value = value;
    e.error = error;
    std::strncpy(e.message, message.c_str(), sizeof(e.message) - 1);
    return e;
}

/* ---------------- libmpv backend (dynamic load) ---------------- */

struct MpvSymbols {
    void *lib = nullptr;
    void *(*create)() = nullptr;
    int (*initialize)(void *) = nullptr;
    int (*set_option_string)(void *, const char *, const char *) = nullptr;
    int (*command)(void *, const char **) = nullptr;
    int (*set_property_string)(void *, const char *, const char *) = nullptr;
    int (*set_property)(void *, const char *, int, void *) = nullptr;
    int (*get_property)(void *, const char *, int, void *) = nullptr;
    char *(*get_property_string)(void *, const char *) = nullptr;
    int (*observe_property)(void *, unsigned long long, const char *,
                            int) = nullptr;
    void *(*wait_event)(void *, double) = nullptr;
    void (*terminate_destroy)(void *) = nullptr;
    const char *(*error_string)(int) = nullptr;
    void (*free_fn)(void *) = nullptr;
};

void *load_lib(const char *name) {
#if defined(_WIN32)
    return reinterpret_cast<void *>(LoadLibraryA(name));
#else
    return dlopen(name, RTLD_NOW | RTLD_LOCAL);
#endif
}

void *load_sym(void *lib, const char *name) {
#if defined(_WIN32)
    return reinterpret_cast<void *>(
        GetProcAddress(reinterpret_cast<HMODULE>(lib), name));
#else
    return dlsym(lib, name);
#endif
}

const char *const kLibNames[] = {
#if defined(_WIN32)
    "libmpv-2.dll", "mpv-2.dll", "libmpv.dll",
#elif defined(__APPLE__)
    "libmpv.2.dylib", "libmpv.dylib",
#else
    "libmpv.so.2", "libmpv.so",
#endif
};

struct MpvBackend final : Backend {
    MpvSymbols s;
    void *mpv = nullptr;

    ~MpvBackend() override {
        if (mpv && s.terminate_destroy) s.terminate_destroy(mpv);
    }

    std::string err_text(int rc) {
        if (s.error_string) {
            const char *t = s.error_string(rc);
            if (t) return t;
        }
        return "mpv error " + std::to_string(rc);
    }

    sp_error command(const std::vector<std::string> &args,
                     std::string &err) override {
        std::vector<const char *> argv;
        for (auto &a : args) argv.push_back(a.c_str());
        argv.push_back(nullptr);
        int rc = s.command(mpv, argv.data());
        if (rc < 0) { err = err_text(rc); return SP_ERR_BACKEND; }
        return SP_OK;
    }

    sp_error set_double(const char *name, double v,
                        std::string &err) override {
        int rc = s.set_property(mpv, name, 5 /*MPV_FORMAT_DOUBLE*/, &v);
        if (rc < 0) { err = err_text(rc); return SP_ERR_BACKEND; }
        return SP_OK;
    }

    sp_error set_string(const char *name, const char *v,
                        std::string &err) override {
        int rc = s.set_property_string(mpv, name, v);
        if (rc < 0) { err = err_text(rc); return SP_ERR_BACKEND; }
        return SP_OK;
    }

    void pump(std::deque<sp_event> &queue, double &position,
              double &duration, sp_state &state) override {
        for (;;) {
            void *ev = s.wait_event(mpv, 0.0);
            if (!ev) return;
            /* mpv_event: int event_id; int error; uint64 reply; void *data */
            int event_id = *reinterpret_cast<int *>(ev);
            int error = *(reinterpret_cast<int *>(ev) + 1);
            void *data = *reinterpret_cast<void **>(
                reinterpret_cast<char *>(ev) + 16);
            if (event_id == 0 /*MPV_EVENT_NONE*/) return;
            if (event_id == 6 /*MPV_EVENT_END_FILE*/) {
                int reason = data ? *reinterpret_cast<int *>(data) : 0;
                if (reason == 0 /*EOF*/) {
                    state = SP_STATE_ENDED;
                    queue.push_back(make_event(SP_EVENT_ENDED, state, 0,
                                               SP_OK, ""));
                } else if (reason == 4 /*ERROR*/) {
                    state = SP_STATE_ERROR;
                    queue.push_back(make_event(SP_EVENT_ERROR, state, 0,
                                               SP_ERR_UNSUPPORTED,
                                               err_text(error)));
                }
            } else if (event_id == 22 /*MPV_EVENT_PROPERTY_CHANGE*/ && data) {
                /* mpv_event_property: const char *name; int format; void *data */
                const char *name = *reinterpret_cast<const char **>(data);
                int format = *reinterpret_cast<int *>(
                    reinterpret_cast<char *>(data) + 8);
                void *pdata = *reinterpret_cast<void **>(
                    reinterpret_cast<char *>(data) + 16);
                if (!name || !pdata) continue;
                std::string n = name;
                if (n == "time-pos" && format == 5) {
                    position = *reinterpret_cast<double *>(pdata);
                    queue.push_back(make_event(SP_EVENT_POSITION, state,
                                               position, SP_OK, ""));
                } else if (n == "duration" && format == 5) {
                    duration = *reinterpret_cast<double *>(pdata);
                    queue.push_back(make_event(SP_EVENT_DURATION, state,
                                               duration, SP_OK, ""));
                } else if (n == "pause" && format == 3) {
                    int paused = *reinterpret_cast<int *>(pdata);
                    if (state == SP_STATE_PLAYING ||
                        state == SP_STATE_PAUSED ||
                        state == SP_STATE_BUFFERING) {
                        state = paused ? SP_STATE_PAUSED : SP_STATE_PLAYING;
                        queue.push_back(make_event(SP_EVENT_STATE, state, 0,
                                                   SP_OK, ""));
                    }
                } else if (n == "paused-for-cache" && format == 3) {
                    int buffering = *reinterpret_cast<int *>(pdata);
                    if (buffering && state == SP_STATE_PLAYING) {
                        state = SP_STATE_BUFFERING;
                        queue.push_back(make_event(SP_EVENT_BUFFERING, state,
                                                   -1, SP_OK, ""));
                    } else if (!buffering && state == SP_STATE_BUFFERING) {
                        state = SP_STATE_PLAYING;
                        queue.push_back(make_event(SP_EVENT_STATE, state, 0,
                                                   SP_OK, ""));
                    }
                } else if (n == "track-list") {
                    queue.push_back(make_event(SP_EVENT_TRACKS, state, 0,
                                               SP_OK, ""));
                }
            }
        }
    }

    std::vector<sp_track> tracks() override {
        std::vector<sp_track> out;
        char *json = s.get_property_string(mpv, "track-list");
        if (!json) return out;
        std::string text = json;
        if (s.free_fn) s.free_fn(json);
        /* Minimal field extraction from mpv's JSON track list; a
         * field that does not parse stays empty/zero, never invented. */
        size_t pos = 0;
        auto field_str = [&](const std::string &obj, const char *key) {
            std::string pat = std::string("\"") + key + "\":\"";
            size_t a = obj.find(pat);
            if (a == std::string::npos) return std::string();
            a += pat.size();
            size_t b = obj.find('"', a);
            return b == std::string::npos ? std::string()
                                          : obj.substr(a, b - a);
        };
        auto field_num = [&](const std::string &obj, const char *key,
                             long long dflt) {
            std::string pat = std::string("\"") + key + "\":";
            size_t a = obj.find(pat);
            if (a == std::string::npos) return dflt;
            try { return std::stoll(obj.substr(a + pat.size())); }
            catch (...) { return dflt; }
        };
        while (true) {
            size_t a = text.find('{', pos);
            if (a == std::string::npos) break;
            size_t b = text.find('}', a);
            if (b == std::string::npos) break;
            std::string obj = text.substr(a, b - a + 1);
            pos = b + 1;
            std::string type = field_str(obj, "type");
            if (type.empty()) continue;
            sp_track t{};
            t.id = field_num(obj, "id", -1);
            t.kind = type == "video" ? 0 : type == "audio" ? 1 : 2;
            std::strncpy(t.codec, field_str(obj, "codec").c_str(),
                         sizeof(t.codec) - 1);
            std::strncpy(t.language, field_str(obj, "lang").c_str(),
                         sizeof(t.language) - 1);
            std::strncpy(t.title, field_str(obj, "title").c_str(),
                         sizeof(t.title) - 1);
            t.selected = obj.find("\"selected\":true") != std::string::npos;
            t.width = static_cast<int>(field_num(obj, "demux-w", 0));
            t.height = static_cast<int>(field_num(obj, "demux-h", 0));
            t.channels = static_cast<int>(
                field_num(obj, "demux-channel-count", 0));
            t.sample_rate = static_cast<int>(
                field_num(obj, "demux-samplerate", 0));
            out.push_back(t);
        }
        return out;
    }
};

sp_error make_mpv_backend(long long wid, int hwdec,
                          std::unique_ptr<Backend> &out, std::string &err) {
    auto backend = std::make_unique<MpvBackend>();
    MpvSymbols &s = backend->s;
    for (const char *name : kLibNames) {
        s.lib = load_lib(name);
        if (s.lib) break;
    }
    if (!s.lib) {
        err = "libmpv not found (looked for the platform libmpv names); "
              "install the bundled player runtime, nothing was "
              "downloaded and no other player was substituted";
        return SP_ERR_BACKEND_MISSING;
    }
    struct Sym { const char *name; void **slot; };
    Sym syms[] = {
        {"mpv_create", reinterpret_cast<void **>(&s.create)},
        {"mpv_initialize", reinterpret_cast<void **>(&s.initialize)},
        {"mpv_set_option_string",
         reinterpret_cast<void **>(&s.set_option_string)},
        {"mpv_command", reinterpret_cast<void **>(&s.command)},
        {"mpv_set_property_string",
         reinterpret_cast<void **>(&s.set_property_string)},
        {"mpv_set_property", reinterpret_cast<void **>(&s.set_property)},
        {"mpv_get_property", reinterpret_cast<void **>(&s.get_property)},
        {"mpv_get_property_string",
         reinterpret_cast<void **>(&s.get_property_string)},
        {"mpv_observe_property",
         reinterpret_cast<void **>(&s.observe_property)},
        {"mpv_wait_event", reinterpret_cast<void **>(&s.wait_event)},
        {"mpv_terminate_destroy",
         reinterpret_cast<void **>(&s.terminate_destroy)},
        {"mpv_error_string", reinterpret_cast<void **>(&s.error_string)},
        {"mpv_free", reinterpret_cast<void **>(&s.free_fn)},
    };
    for (auto &sym : syms) {
        *sym.slot = load_sym(s.lib, sym.name);
        if (!*sym.slot) {
            err = std::string("libmpv is missing required symbol ") +
                  sym.name;
            return SP_ERR_BACKEND_SYMBOL;
        }
    }
    backend->mpv = s.create();
    if (!backend->mpv) { err = "mpv_create failed"; return SP_ERR_BACKEND; }
    if (wid != 0)
        s.set_option_string(backend->mpv, "wid",
                            std::to_string(wid).c_str());
    s.set_option_string(backend->mpv, "hwdec", hwdec ? "auto-safe" : "no");
    s.set_option_string(backend->mpv, "keep-open", "yes");
    s.set_option_string(backend->mpv, "osc", "no");
    s.set_option_string(backend->mpv, "input-default-bindings", "no");
    /* Local files by default: the engine never reaches the network
     * on its own; a stream opens only when the host passes its URL. */
    s.set_option_string(backend->mpv, "ytdl", "no");
    int rc = s.initialize(backend->mpv);
    if (rc < 0) { err = backend->err_text(rc); return SP_ERR_BACKEND; }
    s.observe_property(backend->mpv, 1, "time-pos", 5);
    s.observe_property(backend->mpv, 2, "duration", 5);
    s.observe_property(backend->mpv, 3, "pause", 3);
    s.observe_property(backend->mpv, 4, "paused-for-cache", 3);
    s.observe_property(backend->mpv, 5, "track-list", 0);
    out = std::move(backend);
    return SP_OK;
}

#ifdef SP_TEST_FAKE
struct FakeBackend final : Backend {
    std::vector<std::vector<std::string>> commands;
    sp_error command(const std::vector<std::string> &args,
                     std::string &) override {
        commands.push_back(args);
        return SP_OK;
    }
    sp_error set_double(const char *, double, std::string &) override {
        return SP_OK;
    }
    sp_error set_string(const char *, const char *, std::string &) override {
        return SP_OK;
    }
    void pump(std::deque<sp_event> &, double &, double &,
              sp_state &) override {}
    std::vector<sp_track> tracks() override {
        sp_track v{}; v.id = 1; v.kind = 0;
        std::strncpy(v.codec, "h264", sizeof(v.codec) - 1);
        v.selected = 1; v.width = 640; v.height = 360;
        sp_track a{}; a.id = 1; a.kind = 1;
        std::strncpy(a.codec, "aac", sizeof(a.codec) - 1);
        std::strncpy(a.language, "ar", sizeof(a.language) - 1);
        a.selected = 1; a.channels = 2; a.sample_rate = 48000;
        return {v, a};
    }
};
#endif

bool finite_in(double v, double lo, double hi) {
    return std::isfinite(v) && v >= lo && v <= hi;
}

}  // namespace

struct sp_player {
    std::unique_ptr<Backend> backend;
    sp_state state = SP_STATE_IDLE;
    double position = -1;
    double duration = -1;
    std::deque<sp_event> queue;
    void push_state() {
        queue.push_back(make_event(SP_EVENT_STATE, state, 0, SP_OK, ""));
    }
};

extern "C" {

const char *sp_version(void) { return "0.1.0"; }

const char *sp_error_name(sp_error e) {
    switch (e) {
        case SP_OK: return "ok";
        case SP_ERR_BACKEND_MISSING: return "backend_missing";
        case SP_ERR_BACKEND_SYMBOL: return "backend_symbol_missing";
        case SP_ERR_INVALID_ARGUMENT: return "invalid_argument";
        case SP_ERR_INVALID_STATE: return "invalid_state";
        case SP_ERR_FILE_NOT_FOUND: return "file_not_found";
        case SP_ERR_UNSUPPORTED: return "unsupported_media";
        case SP_ERR_BACKEND: return "backend_error";
    }
    return "backend_error";
}

sp_error sp_create(long long wid, int hwdec, sp_player **out,
                   char *errbuf, int errbuf_size) {
    if (!out) return SP_ERR_INVALID_ARGUMENT;
    *out = nullptr;
    auto player = std::make_unique<sp_player>();
    std::string err;
#ifdef SP_TEST_FAKE
    (void)wid; (void)hwdec;
    player->backend = std::make_unique<FakeBackend>();
    sp_error rc = SP_OK;
#else
    sp_error rc = make_mpv_backend(wid, hwdec, player->backend, err);
#endif
    if (rc != SP_OK) {
        if (errbuf && errbuf_size > 0)
            std::strncpy(errbuf, err.c_str(),
                         static_cast<size_t>(errbuf_size) - 1);
        return rc;
    }
    *out = player.release();
    return SP_OK;
}

void sp_destroy(sp_player *p) { delete p; }

sp_error sp_open(sp_player *p, const char *path_utf8) {
    if (!p || !path_utf8 || !*path_utf8) return SP_ERR_INVALID_ARGUMENT;
    std::string err;
    sp_error rc = p->backend->command({"loadfile", path_utf8}, err);
    if (rc != SP_OK) return rc;
    p->state = SP_STATE_LOADING;
    p->position = -1;
    p->duration = -1;
    p->push_state();
    return SP_OK;
}

sp_error sp_play(sp_player *p) {
    if (!p) return SP_ERR_INVALID_ARGUMENT;
    if (p->state == SP_STATE_IDLE || p->state == SP_STATE_ERROR)
        return SP_ERR_INVALID_STATE;
    std::string err;
    sp_error rc = p->backend->set_string("pause", "no", err);
    if (rc != SP_OK) return rc;
    if (p->state == SP_STATE_PAUSED || p->state == SP_STATE_ENDED) {
        p->state = SP_STATE_PLAYING;
        p->push_state();
    }
    return SP_OK;
}

sp_error sp_pause(sp_player *p) {
    if (!p) return SP_ERR_INVALID_ARGUMENT;
    if (p->state != SP_STATE_PLAYING && p->state != SP_STATE_BUFFERING)
        return SP_ERR_INVALID_STATE;
    std::string err;
    sp_error rc = p->backend->set_string("pause", "yes", err);
    if (rc != SP_OK) return rc;
    p->state = SP_STATE_PAUSED;
    p->push_state();
    return SP_OK;
}

sp_error sp_stop(sp_player *p) {
    if (!p) return SP_ERR_INVALID_ARGUMENT;
    std::string err;
    sp_error rc = p->backend->command({"stop"}, err);
    if (rc != SP_OK) return rc;
    p->state = SP_STATE_IDLE;
    p->position = -1;
    p->duration = -1;
    p->push_state();
    return SP_OK;
}

sp_error sp_seek(sp_player *p, double seconds, int relative) {
    if (!p || !std::isfinite(seconds)) return SP_ERR_INVALID_ARGUMENT;
    if (p->state == SP_STATE_IDLE || p->state == SP_STATE_ERROR)
        return SP_ERR_INVALID_STATE;
    if (!relative && seconds < 0) return SP_ERR_INVALID_ARGUMENT;
    std::string err;
    return p->backend->command(
        {"seek", std::to_string(seconds),
         relative ? "relative" : "absolute"}, err);
}

sp_error sp_set_rate(sp_player *p, double rate) {
    if (!p || !finite_in(rate, 0.25, 4.0)) return SP_ERR_INVALID_ARGUMENT;
    std::string err;
    return p->backend->set_double("speed", rate, err);
}

sp_error sp_set_volume(sp_player *p, double percent) {
    if (!p || !finite_in(percent, 0.0, 130.0))
        return SP_ERR_INVALID_ARGUMENT;
    std::string err;
    return p->backend->set_double("volume", percent, err);
}

sp_error sp_set_mute(sp_player *p, int mute) {
    if (!p) return SP_ERR_INVALID_ARGUMENT;
    std::string err;
    return p->backend->set_string("mute", mute ? "yes" : "no", err);
}

sp_error sp_select_track(sp_player *p, int kind, long long track_id) {
    if (!p || kind < 0 || kind > 2 || track_id < -1)
        return SP_ERR_INVALID_ARGUMENT;
    if (kind == 0 && track_id == -1) return SP_ERR_INVALID_ARGUMENT;
    const char *prop = kind == 0 ? "vid" : kind == 1 ? "aid" : "sid";
    std::string err;
    return p->backend->set_string(
        prop, track_id == -1 ? "no" : std::to_string(track_id).c_str(),
        err);
}

sp_error sp_set_audio_delay(sp_player *p, double seconds) {
    if (!p || !finite_in(seconds, -10.0, 10.0))
        return SP_ERR_INVALID_ARGUMENT;
    std::string err;
    return p->backend->set_double("audio-delay", seconds, err);
}

sp_error sp_set_subtitle_delay(sp_player *p, double seconds) {
    if (!p || !finite_in(seconds, -10.0, 10.0))
        return SP_ERR_INVALID_ARGUMENT;
    std::string err;
    return p->backend->set_double("sub-delay", seconds, err);
}

sp_error sp_set_hwdec(sp_player *p, int hwdec) {
    if (!p) return SP_ERR_INVALID_ARGUMENT;
    std::string err;
    return p->backend->set_string("hwdec", hwdec ? "auto-safe" : "no",
                                  err);
}

int sp_poll_event(sp_player *p, sp_event *out) {
    if (!p || !out) return 0;
    p->backend->pump(p->queue, p->position, p->duration, p->state);
    if (p->queue.empty()) return 0;
    *out = p->queue.front();
    p->queue.pop_front();
    return 1;
}

sp_state sp_get_state(sp_player *p) {
    return p ? p->state : SP_STATE_ERROR;
}

double sp_get_position(sp_player *p) { return p ? p->position : -1; }
double sp_get_duration(sp_player *p) { return p ? p->duration : -1; }

int sp_get_tracks(sp_player *p, sp_track *out, int capacity) {
    if (!p) return 0;
    auto tracks = p->backend->tracks();
    if (out && capacity > 0) {
        int n = static_cast<int>(tracks.size());
        if (n > capacity) n = capacity;
        for (int i = 0; i < n; ++i) out[i] = tracks[i];
    }
    return static_cast<int>(tracks.size());
}

}  // extern "C"
