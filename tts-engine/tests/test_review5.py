"""Nothing the engine does writes beside its own code.

Found by running the gate against a fresh extraction instead of a working tree:
the first live voice-catalogue fetch created tts_engine/.cache/edge_voices.json
inside the package. The gate's c08 asks what a run ADDED, so on a machine where
the file already existed every run passed. With the package directory read-only,
as a wheel in site-packages or a read-only code mount has it, list_voices()
raised PermissionError and a normal deployment could not list voices at all.

These tests are written to fail on that build and pass on this one.
"""
import asyncio
import os
import shutil
import subprocess
import sys

import pytest

from tts_engine import contract
from tts_engine.dub import DubOptions, dub_file
from tts_engine.providers import edge as edge_module
from tts_engine.providers.edge import EdgeProvider, cache_dir_beside_state
from tts_engine.privacy import require_consent
from tts_engine.providers.tone import ToneProvider
from tts_engine.verify import verify_dir

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = os.path.join(ROOT, "tts_engine")

FAKE_VOICES = [
    {"ShortName": "ar-EG-SalmaNeural", "Locale": "ar-EG", "Gender": "Female",
     "FriendlyName": "Microsoft Salma Multilingual"},
    {"ShortName": "en-US-AriaNeural", "Locale": "en-US", "Gender": "Female",
     "FriendlyName": "Microsoft Aria Online"},
]


@pytest.fixture
def fake_service(monkeypatch):
    """The voice list without the network."""
    calls = {"n": 0}

    async def list_voices():
        calls["n"] += 1
        return FAKE_VOICES

    monkeypatch.setattr(edge_module.edge_tts, "list_voices", list_voices)
    return calls


def consented(provider):
    """Edge refuses without recorded consent; these tests are about the
    cache, so they affirm the notice explicitly (the service is faked)."""
    require_consent(provider, affirmed_this_run=True)
    return provider


def package_files():
    found = set()
    for base, dirs, names in os.walk(PACKAGE):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in names:
            found.add(os.path.relpath(os.path.join(base, name), PACKAGE))
    return found


def read_only_copy(tmp_path):
    """A copy of the package in a directory that can be made read-only.

    chmod does not stick on the project directory in this environment, so the
    read-only case is built where it does: a copy under the temporary directory,
    with its mode bits cleared, driven in a subprocess so nothing already
    imported can hide the failure.
    """
    root = tmp_path / "install"
    shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(
        "__pycache__", ".pytest_cache", "out", ".git", ".cache"))
    for base, dirs, _ in os.walk(root / "tts_engine"):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        os.chmod(base, 0o555)
    os.chmod(root / "tts_engine", 0o555)
    if os.access(str(root / "tts_engine"), os.W_OK):
        pytest.skip("this filesystem does not honour a read-only directory")
    return root


def run_in(root, code, tmp_path, extra_env=None):
    env = dict(os.environ, PYTHONPATH=str(root), PYTHONDONTWRITEBYTECODE="1")
    env.update(extra_env or {})
    return subprocess.run([sys.executable, "-c", code], cwd=str(root), env=env,
                          capture_output=True, text=True)


def test_the_cache_location_is_inside_the_state_directory(tmp_path):
    state = str(tmp_path / "state" / "engine-state.json")
    cache = cache_dir_beside_state(state)
    assert cache == os.path.join(str(tmp_path / "state"), "voice-cache")
    assert PACKAGE not in os.path.abspath(cache)
    assert cache_dir_beside_state("") == ""


def test_listing_voices_writes_nothing_beside_the_code(fake_service):
    before = package_files()
    voices = asyncio.run(consented(EdgeProvider()).list_voices())
    assert [v.short_name for v in voices] == ["ar-EG-SalmaNeural", "en-US-AriaNeural"]
    assert package_files() == before, "listing voices added a file to the package"


def test_listing_voices_works_with_the_package_directory_read_only(tmp_path):
    root = read_only_copy(tmp_path)
    code = """
import asyncio, sys
import edge_tts
async def fake():
    return [{"ShortName": "ar-EG-SalmaNeural", "Locale": "ar-EG", "Gender": "Female",
             "FriendlyName": "Salma"}]
edge_tts.list_voices = fake
from tts_engine.privacy import require_consent
from tts_engine.providers.edge import EdgeProvider
provider = EdgeProvider()
require_consent(provider, affirmed_this_run=True)
voices = asyncio.run(provider.list_voices())
print("VOICES", len(voices), voices[0].short_name)
"""
    done = run_in(root, code, tmp_path)
    assert done.returncode == 0, done.stderr
    assert "VOICES 1 ar-EG-SalmaNeural" in done.stdout


def test_the_whole_dub_path_runs_with_the_package_directory_read_only(tmp_path):
    """The test that would have caught the read-only case without being told where.

    The whole CLI path, from reading subtitles to encoding audio and verifying
    it, against an install the engine cannot write to.
    """
    root = read_only_copy(tmp_path)
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,300 --> 00:00:02,500\nhello there, this is a test.\n",
                   encoding="utf-8")
    out = tmp_path / "out"
    done = subprocess.run(
        [sys.executable, "-m", "tts_engine", "dub", "--srt", str(src),
         "--provider", "tone", "--voice", "tone-en", "--out", str(out), "--verify"],
        cwd=str(root), capture_output=True, text=True,
        env=dict(os.environ, PYTHONPATH=str(root), PYTHONDONTWRITEBYTECODE="1"))
    assert done.returncode == 0, done.stderr + done.stdout
    assert '"ok": true' in done.stdout
    assert not os.path.exists(os.path.join(str(root), "tts_engine", ".cache"))


def test_a_whole_dub_writes_nothing_beside_the_code(tmp_path):
    """The portable half of the read-only pair: nothing is added to the package.

    The two tests above need a directory that really cannot be written, which needs
    chmod to stick and a filesystem that honours it - neither is true on Windows, so
    they are called not-proven there. This one asserts the property that makes the
    read-only case survivable, on any platform: a whole CLI dub, from subtitles to
    verified audio, adds no file to the package and leaves no .cache beside it.
    """
    before = package_files()
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,300 --> 00:00:02,500\nhello there, this is a test.\n",
                   encoding="utf-8")
    out = tmp_path / "out"
    done = subprocess.run(
        [sys.executable, "-m", "tts_engine", "dub", "--srt", str(src),
         "--provider", "tone", "--voice", "tone-en", "--out", str(out), "--verify"],
        cwd=str(ROOT), capture_output=True, text=True,
        env=dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1"))
    assert done.returncode == 0, done.stderr + done.stdout
    assert '"ok": true' in done.stdout
    assert package_files() == before, "a whole dub added a file to the package"
    assert not os.path.exists(os.path.join(PACKAGE, ".cache"))


def test_the_engine_caches_the_catalogue_in_the_state_directory(tmp_path, fake_service):
    state = str(tmp_path / "state" / "engine-state.json")
    engine = contract.Engine(state_path=state, provider_name="edge")
    caps = engine.capabilities(live=True, online_consent=True)
    assert caps["languages"], caps
    cache = os.path.join(str(tmp_path / "state"), "voice-cache", "edge_voices.json")
    assert os.path.exists(cache), "the catalogue was not cached in the state directory"
    assert fake_service["n"] == 1
    # live still means probed now: the cache is a fallback, not a substitute
    engine.capabilities(live=True, online_consent=True)
    assert fake_service["n"] == 2


def test_a_cache_that_cannot_be_written_costs_a_refetch_not_a_run(tmp_path, fake_service):
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("this is a file, so a cache directory cannot be made here")
    provider = consented(EdgeProvider(cache_dir=str(blocker / "cache")))
    voices = asyncio.run(provider.list_voices())
    assert len(voices) == 2, "a failed cache write took the voice list with it"


def test_the_fallback_cache_is_read_when_the_service_is_down(tmp_path, monkeypatch,
                                                            fake_service):
    cache = tmp_path / "cache"
    provider = consented(EdgeProvider(cache_dir=str(cache)))
    asyncio.run(provider.list_voices())              # writes the cache
    assert os.path.exists(cache / "edge_voices.json")

    async def offline():
        raise OSError("no network")

    monkeypatch.setattr(edge_module.edge_tts, "list_voices", offline)
    fresh = consented(EdgeProvider(cache_dir=str(cache)))
    voices = asyncio.run(fresh.list_voices())
    assert [v.short_name for v in voices] == ["ar-EG-SalmaNeural", "en-US-AriaNeural"]


def test_no_cache_means_no_file_anywhere(tmp_path, monkeypatch):
    """With no cache directory given, a failed fetch fails rather than inventing a file."""
    async def offline():
        raise OSError("no network")

    monkeypatch.setattr(edge_module.edge_tts, "list_voices", offline)
    before = package_files()
    with pytest.raises(Exception):
        asyncio.run(consented(EdgeProvider()).list_voices())
    assert package_files() == before
