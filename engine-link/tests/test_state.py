"""Where the app keeps state, and where one job may write."""

from __future__ import annotations

import os
import stat

import pytest

from engine_link import errors, state
from engine_link.errors import EngineLinkError


def test_the_state_root_is_created(tmp_path):
    root = os.path.join(str(tmp_path), "deep", "state")
    assert state.prepare_root(root) == os.path.abspath(root)
    assert os.path.isdir(root)


def test_no_state_root_is_refused_with_a_code():
    with pytest.raises(EngineLinkError) as caught:
        state.prepare_root("")
    assert caught.value.code == errors.STATE_ROOT_MISSING


def test_a_state_root_that_cannot_be_created_is_refused(tmp_path):
    blocker = tmp_path / "a-file"
    blocker.write_text("not a directory")
    with pytest.raises(EngineLinkError) as caught:
        state.prepare_root(str(blocker / "state"))
    assert caught.value.code == errors.STATE_NOT_WRITABLE


@pytest.mark.skipif(os.name == "nt",
                    reason="on Windows a directory's mode does not deny writing, so "
                           "this test cannot create the condition it needs")
def test_an_unwritable_state_root_is_refused(tmp_path):
    root = tmp_path / "read-only"
    root.mkdir()
    os.chmod(root, stat.S_IRUSR | stat.S_IXUSR)
    try:
        with pytest.raises(EngineLinkError) as caught:
            state.prepare_root(str(root))
        assert caught.value.code == errors.STATE_NOT_WRITABLE
    finally:
        os.chmod(root, stat.S_IRWXU)


def test_each_engine_gets_one_directory_named_by_its_id(tmp_path):
    root = state.prepare_root(str(tmp_path / "state"))
    first = state.engine_dir(root, "ocr")
    second = state.engine_dir(root, "tts")
    assert os.path.dirname(first) == os.path.dirname(second) == root
    assert os.path.basename(first) == "ocr"
    assert os.path.isdir(second)


def test_an_engine_id_with_a_path_separator_cannot_escape(tmp_path):
    root = state.prepare_root(str(tmp_path / "state"))
    path = state.engine_dir(root, "../outside")
    assert os.path.dirname(os.path.abspath(path)) == os.path.abspath(root)


def test_state_inside_an_engine_package_is_refused(tmp_path):
    package = tmp_path / "engine"
    package.mkdir()
    with pytest.raises(EngineLinkError) as caught:
        state.engine_dir(str(package), "x", str(package))
    assert caught.value.code == errors.STATE_INSIDE_ENGINE


def test_a_job_gets_a_working_directory_no_other_job_has_used(tmp_path):
    root = state.prepare_root(str(tmp_path / "state"))
    first = state.workspace(None, root, "job-1")
    second = state.workspace(None, root, "job-1")
    assert first != second
    assert os.path.isdir(first) and os.path.isdir(second)
    assert os.path.dirname(first) == os.path.join(root, "jobs")


def test_a_working_directory_is_never_reused(tmp_path, monkeypatch):
    root = state.prepare_root(str(tmp_path / "state"))
    monkeypatch.setattr(state.secrets, "token_hex", lambda _n: "deadbeef")
    state.workspace(None, root, "same")
    with pytest.raises(EngineLinkError) as caught:
        state.workspace(None, root, "same")
    assert caught.value.code == errors.WORKSPACE_EXISTS


@pytest.mark.skipif(os.name == "nt",
                    reason="on Windows a directory's mode does not deny writing, so "
                           "this test cannot create the condition it needs")
def test_an_unwritable_output_directory_is_refused(tmp_path):
    root = state.prepare_root(str(tmp_path / "state"))
    base = tmp_path / "out"
    base.mkdir()
    os.chmod(base, stat.S_IRUSR | stat.S_IXUSR)
    try:
        with pytest.raises(EngineLinkError) as caught:
            state.workspace(str(base), root, "job")
        assert caught.value.code == errors.STATE_NOT_WRITABLE
    finally:
        os.chmod(base, stat.S_IRWXU)


def test_an_output_base_that_is_a_file_is_refused(tmp_path):
    """The portable form of the case above: a base that cannot be a directory.

    A mode bit is how POSIX denies writing and Windows does not deny it that
    way, so this is the case that has to run on both.
    """

    root = state.prepare_root(str(tmp_path / "state"))
    blocker = tmp_path / "out"
    blocker.write_text("not a directory")
    with pytest.raises(EngineLinkError) as caught:
        state.workspace(str(blocker), root, "job")
    assert caught.value.code == errors.STATE_NOT_WRITABLE


def test_a_state_root_inside_the_layers_own_package_is_refused(monkeypatch, tmp_path,
                                                              brand):
    """Run state must not land beside the layer's own code.

    It happened: a run whose state root pointed inside this package left a
    directory of engine state in a signed checkout, where a commit picked it up.
    """

    from engine_link import link as link_module

    package = tmp_path / "pkg"
    (package / "engine_link").mkdir(parents=True)
    monkeypatch.setattr(link_module, "PACKAGE_ROOT", str(package))
    with pytest.raises(EngineLinkError) as caught:
        link_module.EngineLink([], str(package / "diagnose"), brand)
    assert caught.value.code == errors.STATE_INSIDE_PACKAGE
    assert str(package / "diagnose") in caught.value.detail
    assert not (package / "diagnose").exists(), "the refusal came before any write"


def test_a_state_root_beside_the_package_is_allowed(monkeypatch, tmp_path, brand):
    """Sharing a parent with the package is not the same as being inside it."""

    from engine_link import link as link_module

    package = tmp_path / "pkg"
    (package / "engine_link").mkdir(parents=True)
    monkeypatch.setattr(link_module, "PACKAGE_ROOT", str(package))
    link = link_module.EngineLink([], str(tmp_path / "state"), brand)
    assert link.state_root == str(tmp_path / "state")
    assert (tmp_path / "state").is_dir()


def test_a_digest_notices_a_change(tmp_path):
    root = tmp_path / "tree"
    root.mkdir()
    (root / "a.txt").write_text("one")
    before = state.tree_digest(str(root))
    (root / "a.txt").write_text("two")
    assert state.tree_digest(str(root)) != before
    (root / "a.txt").write_text("one")
    assert state.tree_digest(str(root)) == before
