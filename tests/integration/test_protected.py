import sys

import pytest

from task_guardian import protected as p
from task_guardian import subscriptions as sub


@pytest.fixture
def project(tmp_path, monkeypatch):
    # Protected mode strips GIT_* variables before invoking Git.
    # Keep the fixture independent of the contributor's global Git identity.
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    (tmp_path / ".gitconfig").write_text("[user]\n name = Test\n email = test@example.invalid\n")
    source = tmp_path / "original"
    source.mkdir()
    p.git(source, "init", "-q")
    (source / "test.py").write_text("assert open('app').read().startswith('ok')")
    (source / "app").write_text("ok")
    p.git(source, "add", "test.py", "app")
    p.git(source, "commit", "-qm", "base")
    (source / "app").write_text("private work")
    (source / "untracked").write_text("mine")
    return source, tmp_path / "work"


def test_real_hook_and_abrupt_stop(project, tmp_path):
    source, work = project
    p.protect(source, work, [sys.executable, "test.py"], 10)
    base = p.revision(source, "HEAD")
    assert p.revision(work, p.VERIFIED) == base
    assert not (work / "untracked").exists()
    (work / "app").write_text("ok feature")
    p.git(work, "commit", "-qam", "working feature")
    stable = p.revision(work, "HEAD")
    assert p.revision(work, p.VERIFIED) == stable != base
    (work / "app").write_text("half")
    assert p.report(work) == 1
    assert p.git(work, "show", p.VERIFIED + ":app") == "ok feature"
    p.git(work, "commit", "-qam", "broken")
    assert p.revision(work, p.VERIFIED) == stable
    delivery = tmp_path / "delivery"
    p.deliver(work, delivery)
    assert (delivery / "app").read_text() == "ok feature"
    assert p.revision(delivery, "HEAD") == stable
    assert (work / "app").read_text() == "half"
    with pytest.raises(FileExistsError):
        p.deliver(work, delivery)
    (work / "app").write_text("ok unstaged fix")
    with pytest.raises(ValueError, match="Check failed"):
        p.verify(work)
    assert p.revision(work, p.VERIFIED) == stable
    p.git(work, "commit", "-qam", "repair")
    assert p.report(work) == 0
    assert p.revision(source, "HEAD") == base
    assert (source / "app").read_text() == "private work"
    assert (source / "untracked").read_text() == "mine"
    payload = {"cwd": str(work), "session_id": "session"}
    def prompt():
        return sub.handle("claude", "UserPromptSubmit", payload, tmp_path / "cache", 50)
    assert "increments" in str(prompt())
    assert prompt() == {}


def test_baseline_failure(project):
    source, work = project
    with pytest.raises(ValueError, match="Check failed"):
        p.protect(source, work, [sys.executable, "-c", "exit(1)"], 10)
    assert not p.revision(work, p.VERIFIED)
    with pytest.raises(FileExistsError):
        p.protect(source, work, ["true"], 10)


def test_no_baseline(tmp_path):
    p.git(tmp_path, "init", "-q")
    with pytest.raises(ValueError, match="baseline"):
        p.protect(tmp_path, tmp_path.with_name("new"), ["true"], 10)


def test_ordered_delivery_keeps_highest_passing_outcome(project, tmp_path):
    import shlex

    source, work = project
    def check(word):
        return shlex.join([sys.executable, "-c",
                           f"import sys; sys.exit('{word}' not in open('app').read())"])

    assert p.main(["protect", "--project", str(source), "--output", str(work),
                   "--check", shlex.join([sys.executable, "test.py"]),
                   "--milestone", "record", check("record"),
                   "--milestone", "replay", check("replay")]) == 0
    output = tmp_path / "output"
    assert p.revision(work, p.VERIFIED)
    assert p.report(work) == 1
    with pytest.raises(ValueError, match="No verified"):
        p.deliver(work, output)
    assert not output.exists()

    def change(value):
        (work / "app").write_text(value)
        p.git(work, "commit", "-qam", value)
        return p.revision(work, "HEAD")

    change("ok replay")
    assert not p.delivery_revision(work, "replay")
    first = change("ok record")
    assert p.delivery_revision(work) == first
    assert not p.delivery_revision(work, "replay")
    assert p.report(work) == 0
    both = change("ok record replay")
    assert p.delivery_revision(work) == both
    regression = change("ok record again")
    assert p.revision(work, p.VERIFIED) == regression
    assert p.report(work) == 1
    assert p.delivery_revision(work, "record") == regression
    p.deliver(work, output)
    assert p.revision(output, "HEAD") == both
    assert (output / "app").read_text() == "ok record replay"
    assert p.main(["deliver", "--project", str(work), "--milestone", "record",
                   "--output", str(tmp_path / "record")]) == 0
    assert p.revision(tmp_path / "record", "HEAD") == regression


def test_checks_run_in_separate_exports(project):
    source, work = project
    p.protect(source, work, [sys.executable, "-c", "open('generated', 'w').close()"], 10,
              milestones=[("output", [sys.executable, "-c", "open('generated')"])])
    assert not p.delivery_revision(work)


@pytest.mark.parametrize("checks", [[("a", [])], [("../bad", ["true"])],
                                    [("a", ["true"]), ("a", ["true"])]])
def test_bad_milestones_do_not_create_copy(project, checks):
    source, work = project
    with pytest.raises(ValueError):
        p.protect(source, work, ["true"], 10, milestones=checks)
    assert not work.exists()
