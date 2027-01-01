"""The shared contract: manifest, capability query, run call, state, routing."""
import json
import os

from tts_engine import contract
from tts_engine.dispatch import dispatch
from tts_engine.state import StateStore

SRT = """1
00:00:00,300 --> 00:00:02,000
hello there

2
00:00:02,300 --> 00:00:04,000
this is the second line
"""


def walk_numbers(node, path="$"):
    """Yield (path, value) for every bare number outside a measurement envelope."""
    if isinstance(node, dict):
        if "value" in node and "basis" in node:
            return
        for key, value in node.items():
            if key == "contract_version":
                continue
            yield from walk_numbers(value, f"{path}.{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from walk_numbers(value, f"{path}[{i}]")
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        yield path, node


def test_manifest_shape_and_numbers():
    manifest = contract.Engine(state_path="/tmp/never-written.json").manifest()
    assert manifest["contract_version"] == "1.5"
    assert manifest["id"] == "tts" and manifest["kind"] == "tts"
    assert [l["tag"] for l in manifest["languages"]] == \
        [t for t, _, _ in contract.DECLARED_LANGUAGES]
    assert [l["tag"] for l in manifest["languages"] if l["proven"]] == \
        [t for t, _ in contract.PROVEN_LANGUAGES]
    assert [l["tag"] for l in manifest["languages"] if not l["proven"]] == \
        [t for t, _, _, _ in contract.DECLARED_UNPROVEN_LANGUAGES]
    for key in ("operations", "accepts", "produces", "voices", "resources", "licence",
                "providers", "limits", "not_applicable", "entry"):
        assert key in manifest, key
    # r34: the manifest publishes the limit the engine enforces, not an empty slot.
    published = manifest["limits"]["max_minutes"]
    assert published["value"] * 60000 == contract.MAX_TRACK_MS
    assert published["unit"] == "minutes" and published["basis"] == "policy"
    assert any(row["field"] == "pages" for row in manifest["scope_excluded"])
    assert list(walk_numbers(manifest)) == []
    assert manifest["scope_excluded"]
    assert all(row.get("field") and row.get("reason") for row in manifest["scope_excluded"])


def test_pt_br_is_in_the_catalogue_aggregate_and_accepted_languages():
    """pt-BR was declared in languages and missing from the same catalogue's
    aggregate and accepted-input list, which carried one grouped pt row.

    The generated manifest must carry pt-BR and pt-PT apart in
    voices.by_language and accepts[].text_languages, each citing the split
    artefact that measured them, with no grouped pt row left. Mutation:
    publish the shipped catalogue counts unsplit and this goes red."""
    manifest = contract.Engine(
        state_path="/tmp/never-written.json").build_manifest()
    by_language = manifest["voices"]["by_language"]
    assert "pt" not in by_language, sorted(by_language)
    for tag in ("pt-BR", "pt-PT"):
        row = by_language[tag]
        assert row["value"] == 2, (tag, row)
        assert row["sample_ref"].endswith(
            "catalogue-edge-pt-split-2026-12-31"), (tag, row)
        assert row["measured_at"] == "2026-12-31", (tag, row)
    accepted = manifest["accepts"][0]["text_languages"]
    assert "pt-BR" in accepted and "pt-PT" in accepted, accepted
    assert "pt" not in accepted, accepted
    declared = [row["tag"] for row in manifest["languages"]]
    assert "pt-BR" in declared, declared


def test_every_measurement_names_its_basis_and_date():
    manifest = contract.Engine(state_path="/tmp/never-written.json").manifest()
    ram = manifest["resources"]["ram_mb"]
    assert ram["basis"] == "measured" and ram["measured_at"] and ram["sample"]
    cores = manifest["resources"]["cpu_cores"]
    assert cores["basis"] in ("derived", "policy") and cores["derived_from"]
    voices = manifest["languages"][0]["voices"]
    assert voices["basis"] == "measured" and voices["measured_at"]


def test_capabilities_offline_reads_the_stored_catalogue(tmp_path):
    state_path = str(tmp_path / "state.json")
    store = StateStore(state_path, "tts")
    store.update({"catalog": [
        {"id": "v1", "locale": "ar-EG", "gender": "Female", "provider": "edge"},
        {"id": "v2", "locale": "en-US", "gender": "Male", "provider": "edge"},
        {"id": "v3", "locale": "zh-CN", "gender": "Female", "provider": "edge"},
        {"id": "v4", "locale": "zh-TW", "gender": "Female", "provider": "edge"},
    ], "costs": [{"operation": "dub", "unit": "audio_second", "format": "mp3",
                  "cost": contract.measured(100.0, "ms per audio second", "seed"),
                  "secondary_costs": [contract.measured(20.0, "KB per audio second",
                                                       "seed")]}]})
    caps = contract.Engine(state_path=state_path).capabilities(live=False)
    # `languages` is the proven set and does not change with the catalogue; the
    # catalogue is its own field, which is what keeps the live and offline answers
    # the same shape and the same meaning.
    assert [row["tag"] for row in caps["languages"]] == \
        [tag for tag, _, _ in contract.DECLARED_LANGUAGES]
    assert caps["operations"][0]["languages"] == \
        [tag for tag, _ in contract.PROVEN_LANGUAGES]
    assert [row["tag"] for row in caps["voice_catalogue"]] == \
        ["ar", "en", "zh-Hans", "zh-Hant"]
    assert caps["voice_catalogue"][0]["voices"][0]["id"] == "v1"
    assert caps["languages"][0]["voices"][0]["id"] == "v1"
    assert caps["costs"][0]["cost"]["value"] == 100.0
    assert list(walk_numbers(caps)) == []


def test_run_returns_outputs_metrics_and_progress(tmp_path):
    events = []
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    src = tmp_path / "in.srt"
    src.write_text(SRT, encoding="utf-8")
    result = engine.run({"job_id": "j1", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(src)}],
                         "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]},
                         "outputs_dir": str(tmp_path / "out")}, progress=events.append)
    assert result["status"] == "ok", result
    assert result["metrics"]["cues"]["value"] == 2 and result["metrics"]["failed"]["value"] == 0
    assert result["metrics"]["placement_max_ms"] is not None
    assert result["outputs"]
    audio = [o for o in result["outputs"] if o["kind"] == "audio"]
    assert audio and os.path.exists(audio[0]["path"]) and audio[0]["size_bytes"] > 0
    assert audio[0]["verified"] is True
    stages = [e["stage"] for e in events]
    assert stages[0] == "starting" and stages[-1] == "done"
    assert "synthesizing" in stages
    stored = StateStore(str(tmp_path / "state.json"), "tts").get()
    assert stored["last_run"]["status"] == "ok"
    assert stored["costs"][0]["cost"]["basis"] == "measured"


def test_run_cancels_before_the_next_unit(tmp_path):
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    src = tmp_path / "in.srt"
    src.write_text(SRT, encoding="utf-8")
    result = engine.run({"job_id": "j2", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(src)}],
                         "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]},
                         "outputs_dir": str(tmp_path / "out")},
                        cancel=lambda: True)
    assert result["status"] == "cancelled"
    assert result["outputs"] == []


def test_run_refuses_a_missing_input(tmp_path):
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    result = engine.run({"job_id": "j3", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(tmp_path / "nope.srt")}],
                         "options": {"languages": [{"tag": "en"}]},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed" and "subtitles not found" in result["errors"][0]["detail"]


def test_state_keeps_one_key_per_engine(tmp_path):
    path = str(tmp_path / "state.json")
    StateStore(path, "tts").update({"defaults": {"provider": "edge"}})
    StateStore(path, "ocr").update({"defaults": {"provider": "local"}})
    assert StateStore(path, "tts").get()["defaults"]["provider"] == "edge"
    assert StateStore(path, "ocr").get()["defaults"]["provider"] == "local"
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    assert set(data["engines"]) == {"tts", "ocr"}


def _manifest(engine_id, operation, languages, needs_key=False):
    return {"id": engine_id, "operations": [{"id": operation}],
            "providers": [{"id": "p", "needs_key": needs_key}]}


def _caps(engine_id, languages, cost):
    return {"engine": engine_id,
            "languages": [{"tag": t} for t in languages],
            "costs": [{"operation": "dub", "unit": "audio_second", "format": "mp3",
                       "cost": contract.measured(cost, "ms per audio second", "seed"),
                       "secondary_costs": []}]}


def test_dispatch_picks_by_capability_and_measured_cost():
    job = {"operation": "dub", "languages": ["ar"], "format": "mp3", "units": 12.0}
    decision = dispatch(job,
                        [_manifest("tts", "dub", ["ar"]), _manifest("slow", "dub", ["ar"])],
                        {"tts": _caps("tts", ["ar"], 60.0), "slow": _caps("slow", ["ar"], 400.0)})
    assert decision["chosen"] == "tts"
    chosen = [c for c in decision["candidates"] if c["engine"] == "tts"][0]
    assert chosen["estimated_cost_ms"] == 720.0
    assert any("measured 60.0 ms" in reason for reason in chosen["reasons"])


def test_dispatch_explains_why_an_engine_is_out():
    job = {"operation": "dub", "languages": ["ja"], "format": "mp3"}
    decision = dispatch(job, [_manifest("tts", "dub", ["ar"])], {"tts": _caps("tts", ["ar"], 60.0)})
    assert decision["chosen"] is None
    assert any("does not cover ja" in r for r in decision["candidates"][0]["reasons"])


def test_dispatch_refuses_an_engine_whose_key_is_missing():
    job = {"operation": "dub", "languages": ["ar"], "format": "mp3"}
    decision = dispatch(job, [_manifest("keyed", "dub", ["ar"], needs_key=True)],
                        {"keyed": _caps("keyed", ["ar"], 10.0)})
    assert decision["chosen"] is None
    assert any("needs a key" in r for r in decision["candidates"][0]["reasons"])


def test_expiry_rule_is_ninety_days_or_a_version_change():
    import datetime as dt
    manifest = contract.Engine(state_path="/tmp/never-written.json").manifest()
    caps = contract.Engine(state_path="/tmp/never-written.json").capabilities(live=False)
    assert manifest["expiry_rule"] == contract.EXPIRY_RULE == caps["expiry_rule"]
    ram = manifest["resources"]["ram_mb"]
    assert ram["measured_version"] == contract.VERSION
    measured = dt.date.fromisoformat(ram["measured_at"])
    assert dt.date.fromisoformat(ram["expires_at"]) == measured + dt.timedelta(days=90)

    fresh = contract.measured(1.0, "unit", "seed")
    assert contract.envelope_expired(fresh) is False
    assert contract.envelope_expired(dict(fresh, measured_version="0.0.1")) is True
    assert contract.envelope_expired(dict(fresh, expires_at="2020-01-01")) is True
    assert contract.envelope_expired({}) is True


def test_a_tolerance_is_exactly_half_the_published_range():
    """Two decimals, because a one-decimal half is a stand-in for the real number.

    A spread of 54.9 halves to 27.45. Rounded to one decimal it is 27.5, which is not
    the number the refresh rule compares against; the gate then passes or fails on its
    own slack rather than on the arithmetic.
    """
    samples = [{"value": 100.0, "at": "2026-12-26"}, {"value": 154.9, "at": "2026-12-26"}]
    envelope = contract.cost_envelope(samples, "ms per audio second", "synthetic")
    tolerance = contract.tolerance_of(envelope)
    low, high = envelope["range"]["low"], envelope["range"]["high"]
    assert tolerance["value"] == round((high - low) / 2.0, 2), tolerance
    assert tolerance["value"] == 27.45, tolerance


def test_cost_entries_carry_range_expiry_and_tolerance(tmp_path):
    state_path = str(tmp_path / "state.json")
    StateStore(state_path, "tts").update({"cost_samples": [
        {"operation": "dub", "format": "mp3", "wall": 107.1, "size": 19.7,
         "at": "2026-12-26", "version": contract.VERSION},
        {"operation": "dub", "format": "mp3", "wall": 131.2, "size": 20.1,
         "at": "2026-12-26", "version": contract.VERSION},
        {"operation": "dub", "format": "mp3", "wall": 164.3, "size": 19.9,
         "at": "2026-12-26", "version": contract.VERSION}]})
    entry = contract.Engine(state_path=state_path).capabilities(live=False)["costs"][0]
    assert entry["cost"]["value"] == 131.2          # median
    assert entry["cost"]["range"] == {"low": 107.1, "high": 164.3}
    assert entry["samples"]["value"] == 3
    assert entry["tolerance"]["basis"] == "policy"
    assert entry["tolerance"]["value"] == 28.6                  # 50% of the 57.2 spread
    # exactly half the published range, at two decimals: a value rounded to one
    # decimal is a stand-in for the number the refresh rule compares against
    low, high = entry["cost"]["range"]["low"], entry["cost"]["range"]["high"]
    assert entry["tolerance"]["value"] == round((high - low) / 2.0, 2), entry["tolerance"]
    assert entry["cost_state"] == "current" and entry["usable"] is True
    assert entry["expired"] is False


def test_an_expired_cost_is_unknown_and_not_usable(tmp_path):
    state_path = str(tmp_path / "state.json")
    StateStore(state_path, "tts").update({"cost_samples": [
        {"operation": "dub", "format": "mp3", "wall": 100.0, "size": 20.0,
         "at": "2026-01-01", "version": "0.3.0"} for _ in range(3)]})
    entry = contract.Engine(state_path=state_path).capabilities(live=False)["costs"][0]
    assert entry["expired"] is True
    assert entry["cost_state"] == "unknown" and entry["usable"] is False
    assert "not used as a number" in entry["note"]


def test_one_measurement_is_not_a_range(tmp_path):
    state_path = str(tmp_path / "state.json")
    StateStore(state_path, "tts").update({"cost_samples": [
        {"operation": "dub", "format": "mp3", "wall": 120.0, "size": 20.0,
         "at": "2026-12-26", "version": contract.VERSION}]})
    entry = contract.Engine(state_path=state_path).capabilities(live=False)["costs"][0]
    assert entry["cost_state"] == "unknown" and entry["usable"] is False
    assert entry["cost"]["range"] == {"low": 120.0, "high": 120.0}
    assert "needs 3" in entry["note"]


def test_verified_is_only_set_after_a_file_is_read_back(tmp_path):
    from tts_engine import verify
    good = tmp_path / "good.srt"
    good.write_text(SRT, encoding="utf-8")
    assert verify.readback(str(good), "subtitles", {"cues": 2})["ok"] is True
    assert verify.readback(str(good), "subtitles", {"cues": 9})["ok"] is False

    broken = tmp_path / "broken.mp3"
    broken.write_bytes(b"not audio at all")
    result = verify.readback(str(broken), "audio", {"total_ms": 4000})
    assert result["ok"] is False and result["detail"]

    missing = verify.readback(str(tmp_path / "absent.wav"), "audio", {})
    assert missing["ok"] is False and "missing" in missing["detail"]

    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    src = tmp_path / "in.srt"
    src.write_text(SRT, encoding="utf-8")
    run = engine.run({"job_id": "j4", "operation": "dub",
                      "inputs": [{"kind": "subtitles", "path": str(src)}],
                      "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]},
                      "outputs_dir": str(tmp_path / "out")})
    assert run["status"] == "ok", run
    assert all(o["readback"] for o in run["outputs"])
    assert all(o["verified"] is True for o in run["outputs"])


def test_run_refuses_text_in_a_language_no_voice_covers(tmp_path):
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    src = tmp_path / "in.srt"
    src.write_text(SRT, encoding="utf-8")
    result = engine.run({"job_id": "j5", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(src)}],
                         "options": {"provider": "tone", "text_language": "sw",
                                     "languages": [{"tag": "en", "voice": "tone-en"}]},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed"
    assert result["outputs"] == []
    assert "sw" in result["errors"][0]["detail"] and "does not translate" in result["errors"][0]["detail"]


def test_run_stops_before_dispatch_when_an_external_binary_is_missing(tmp_path, monkeypatch):
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    monkeypatch.setattr(engine, "check_binaries", lambda: ["ffmpeg is required (>= 6.0)"])
    src = tmp_path / "in.srt"
    src.write_text(SRT, encoding="utf-8")
    result = engine.run({"job_id": "j6", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(src)}],
                         "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed" and "ffmpeg" in result["errors"][0]["detail"]


def test_conformance_checks_all_pass():
    engine = contract.Engine(state_path="/tmp/never-written.json")
    checks = engine.conformance_checks()
    assert checks and all(c["ok"] for c in checks), [c for c in checks if not c["ok"]]


def test_a_backfilled_envelope_is_expired_and_says_why():
    legacy = {"value": 100.0, "unit": "ms per audio second", "basis": "measured",
              "measured_at": "2026-11-01", "sample": "seed", "source": "linux-ci",
              "derived_from": None}
    assert "measured_version" not in legacy
    upgraded = contract.upgrade_envelope(legacy)
    assert upgraded["measured_version"] is None
    assert upgraded["version_note"]
    assert upgraded["expires_at"] == "2027-01-30"
    assert contract.envelope_expired(upgraded) is True
    # a fresh measurement carries the version and is not expired
    assert contract.envelope_expired(contract.measured(1.0, "unit", "seed")) is False


def test_an_unproven_language_runs_but_warns(tmp_path, monkeypatch):
    monkeypatch.setattr(contract, "PROVEN_LANGUAGES", [("ar", "Arabic")])
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    src = tmp_path / "in.srt"
    src.write_text(SRT, encoding="utf-8")
    result = engine.run({"job_id": "j7", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(src)}],
                         "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "ok", result
    assert any("en is not one of the proven languages" in w for w in result["warnings"])


def test_a_proven_language_carries_no_such_warning(tmp_path):
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    src = tmp_path / "in.srt"
    src.write_text(SRT, encoding="utf-8")
    result = engine.run({"job_id": "j8", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(src)}],
                         "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "ok", result
    assert not any("proven languages" in w for w in result["warnings"])


def test_a_missing_binary_refusal_names_the_binary_and_what_to_install(tmp_path, monkeypatch):
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    monkeypatch.setattr(contract.shutil, "which", lambda name: None)
    problems = engine.check_binaries()
    assert problems and all("install it" in p for p in problems)
    assert any(p.startswith("ffmpeg 6.0") for p in problems)


def test_a_failed_run_does_not_overwrite_the_cost_envelope(tmp_path):
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    seed = {"operation": "dub", "unit": "audio_second", "format": "mp3",
            "cost": contract.measured(100.0, "ms per audio second", "seed"),
            "secondary_costs": [contract.measured(20.0, "KB per audio second", "seed")]}
    StateStore(str(tmp_path / "state.json"), "tts").update({"costs": [seed]})
    src = tmp_path / "in.srt"
    src.write_text(SRT, encoding="utf-8")
    result = engine.run({"job_id": "j9", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(src)}],
                         "options": {"provider": "tone", "text_language": "sw",
                                     "languages": [{"tag": "en", "voice": "tone-en"}]},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed"
    costs = engine.capabilities(live=False)["costs"]
    assert costs[0]["cost"]["value"] == 100.0
    assert costs[0]["samples"]["value"] == 1
