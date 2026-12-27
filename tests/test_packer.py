"""The packer's refusals, where they can be tested without a git checkout.

`tools/pack.py` refuses to build an archive from a tree that holds engine state,
because that is run output and never package content. The detection is a pure
function so it can be held to that without packing anything.
"""

from __future__ import annotations

import importlib.util
import pathlib

TOOLS = pathlib.Path(__file__).resolve().parent.parent / "tools" / "pack.py"


def load_pack():
    spec = importlib.util.spec_from_file_location("engine_link_pack", TOOLS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_directory_holding_the_whole_state_trio_is_found(tmp_path):
    pack = load_pack()
    trio = tmp_path / "diagnose" / "formats-engine" / "formats-engine"
    trio.mkdir(parents=True)
    for name in pack.STATE_FILES:
        (trio / name).write_text("{}", encoding="utf-8")
    assert pack.state_directories(tmp_path) == [trio]


def test_two_of_the_three_files_is_not_engine_state(tmp_path):
    """The check is the trio, not any one file: a package may ship a manifest.

    `capability.json` alone is a plausible thing for a package to ship, so a
    refusal on one file would refuse honest trees. All three together is what a
    run leaves behind.
    """

    pack = load_pack()
    partial = tmp_path / "half"
    partial.mkdir()
    (partial / "capability.json").write_text("{}", encoding="utf-8")
    (partial / "audit.json").write_text("{}", encoding="utf-8")
    assert pack.state_directories(tmp_path) == []
