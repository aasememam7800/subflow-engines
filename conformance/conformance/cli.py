"""python -m conformance run|selftest"""
from __future__ import annotations

import argparse
import os
import sys

from . import runner, spec


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="conformance",
        description="The shared conformance gate for the three engines.")
    parser.add_argument("--version", action="version", version=spec.GATE_VERSION)
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run the gate against engine packages")
    run.add_argument("--engine", action="append", required=True, metavar="PATH[:ID]",
                     help="an engine package directory, optionally with the id to "
                          "report it under")
    run.add_argument("--absent", action="append", metavar="ID=REASON",
                     help="an engine that does not exist yet: recorded as absent "
                          "with this reason, never as a pass")
    run.add_argument("--job", action="append", metavar="ID=FILE",
                     help="a JSON file with {operation, options} to use instead of "
                          "the job derived from the manifest")
    run.add_argument("--allow-network", action="store_true",
                     help="let the engine reach the network during the run and the "
                          "live capability call (capabilities(live=False) is always "
                          "tested with the network blocked)")
    run.add_argument("--router-mode", choices=("correct", "naive"), default="correct",
                     help="naive is the fault injection for check 11")
    run.add_argument("--contract-versions", default=None,
                     help="comma-separated contract versions this run judges against, "
                          "the last one being the implemented version. Without it the "
                          "layer named by --layer is asked; with neither the gate "
                          "reports a gate error and exits 2 rather than judging "
                          "against a set of its own")
    run.add_argument("--layer", default=os.environ.get("CONFORMANCE_LAYER", ""),
                     help="the integration layer to ask for the contract set, as a "
                          "dotted module (engine_link.link) or the path of its package "
                          "directory. It is imported as a package, so a layer with "
                          "relative imports works; a single .py file is refused")
    run.add_argument("--implemented-version", default="",
                     help="the contract version the runtime implements, when it is not "
                          "the only version in the set. Required when --contract-versions "
                          "names more than one version: the order of a list is not a "
                          "statement about the runtime")
    run.add_argument("--layer-root", default=os.environ.get("CONFORMANCE_LAYER_ROOT", ""),
                     help="a directory to put on sys.path before importing --layer, "
                          "for a layer that is not installed")
    run.add_argument("--input-shape", choices=("list", "mapping"), default="list",
                     help="the shape the harness builds a job's inputs in. 'mapping' "
                          "is the 1.0 shape and the fault injection for check 14: "
                          "the gate must see it, and an engine must refuse it")
    run.add_argument("--routing-pair", default=None,
                     help="a JSON file with the capability pair check 11 routes on")
    run.add_argument("--json-out", default=None)
    run.add_argument("--md-out", default=None)
    run.add_argument("--probe-timeout", type=int, default=600)
    run.add_argument("--allow-basis", action="append",
                     choices=("measured", "derived", "policy"), default=None,
                     help="adds a basis value to the contract's set; it can never "
                          "narrow it. Contract v1.3 already admits measured, "
                          "derived and policy, so no flag is needed for them")

    self_test = sub.add_parser(
        "selftest", help="prove every check can fail: run the reference engine and "
                         "one deliberately broken variant per check")
    self_test.add_argument("--json-out", default=None)
    self_test.add_argument("--record-out", dest="record_out", default="",
                           help="write the self-test record (header plus this run's text) "
                                "to this path; a holder of the archive can delete the "
                                "shipped record, run this, and diff")
    self_test.add_argument("--keep", default=None,
                           help="keep the generated fixtures in this directory")

    package = sub.add_parser(
        "package", help="build the shipped archive and prove it: no bytecode, and "
                        "a clean unpack prints the version it shipped")
    package.add_argument("--out", required=True)

    args = parser.parse_args(argv)
    if args.command == "package":
        from .packaging import main as package_main
        return package_main(["--out", args.out])
    if args.command == "run":
        return runner.main_run(args)
    from .selftest import main as selftest_main, record_header, record_stamp
    record_out = getattr(args, "record_out", "")
    if not record_out:
        return selftest_main(args)
    # THE RECORD IS WRITTEN HERE, BY THE TREE, AND THE SHIPPED FILE IS BYTE-IDENTICAL TO
    # WHAT THIS PRODUCES. A holder of the archive deletes selftest.txt, runs this, and
    # diffs; if the two differ, the shipped record was not made by the tree.
    import contextlib
    import io
    import json as _json
    import tempfile
    buffer = io.StringIO()
    temporary = not args.json_out
    if temporary:
        args.json_out = os.path.join(tempfile.mkdtemp(), "selftest.json")
    with contextlib.redirect_stdout(buffer):
        code = selftest_main(args)
    text = buffer.getvalue()
    import sys as _sys
    _sys.stdout.write(text)
    with open(args.json_out, encoding="utf-8") as handle:
        data = _json.load(handle)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    header = record_header(spec.GATE_VERSION, record_stamp(root), data)
    from .selftest import shape_paths
    with open(record_out, "w", encoding="utf-8") as handle:
        handle.write("\n".join(header) + "\n\n" + shape_paths(text))
    return code
