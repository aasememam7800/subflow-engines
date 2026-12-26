"""The job's `inputs`: the list the contract settled, and nothing cleverer.

The field used to be ambiguous — one engine read a mapping keyed by kind, another
a list of `{kind, path}` — so the layer passed an object that answered both. The
engines then settled it: all three now refuse anything that is not a list of
`{kind, path}`, by name, and the tolerant object became the thing they refuse.
These tests hold the layer to the one shape.
"""

from __future__ import annotations

from conftest import inp
from engine_link.jobs import build_job
from engine_link.router import Request, route


def test_the_job_carries_a_plain_list_of_pairs(state_root, brand, stub_dir):
    from conftest import make_engine
    from engine_link import EngineLink

    directory = make_engine(stub_dir, "inputs", id="inputs")
    link = EngineLink([directory], state_root, brand)
    link.discover()
    plan = link.route(Request("echo", {"text": inp("in.txt")}))
    job = build_job(plan, "/tmp/out")
    assert isinstance(job["inputs"], list)
    assert job["inputs"] == [{"kind": "text", "path": inp("in.txt")}]


def test_two_inputs_are_two_entries_in_order():
    from engine_link.model import Plan

    plan = Plan(engine_id="e", operation="op",
                inputs={"image": inp("a.png"), "mask": inp("b.png")},
                options={}, output_base=None, reason="", decisions=[],
                alternatives=[], cost=None, estimate_ms=None, cost_reason="",
                engine_kind="stub", job_id="job-1")
    job = build_job(plan, "/tmp/out")
    assert job["inputs"] == [{"kind": "image", "path": inp("a.png")},
                             {"kind": "mask", "path": inp("b.png")}]


def test_every_entry_has_exactly_kind_and_path():
    from engine_link.model import Plan

    plan = Plan(engine_id="e", operation="op", inputs={"media": inp("in.mp4")},
                options={}, output_base=None, reason="", decisions=[],
                alternatives=[], cost=None, estimate_ms=None, cost_reason="",
                engine_kind="stub", job_id="job-1")
    entry = build_job(plan, "/tmp/out")["inputs"][0]
    assert set(entry) == {"kind", "path"}, "no convenience keys, no mapping"
