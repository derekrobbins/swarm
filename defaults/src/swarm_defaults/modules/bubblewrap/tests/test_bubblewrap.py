from pathlib import Path

from swarm.modules.loader import load_module

HERE = Path(__file__).resolve().parents[1]


def _module(**settings):
    return load_module(HERE, settings)


def test_home_is_hidden_and_only_the_working_copy_and_scratch_are_writable(tmp_path):
    wc, scratch = tmp_path / "wc", tmp_path / "scratch"
    (wc / ".swarm").mkdir(parents=True)
    prefix = _module().command_prefix(str(wc), [str(scratch)], [str(wc / ".swarm")])
    assert prefix[0] == "bwrap" and prefix[-1] == "--"
    pairs = [tuple(prefix[i:i + 3]) for i in range(len(prefix) - 2)]
    assert ("--ro-bind", "/", "/") in pairs
    assert ("--tmpfs", str(Path.home())) in [tuple(prefix[i:i + 2]) for i in range(len(prefix) - 1)]
    assert ("--bind", str(wc), str(wc)) in pairs and ("--bind", str(scratch), str(scratch)) in pairs
    assert ("--ro-bind", str(wc / ".swarm"), str(wc / ".swarm")) in pairs
    # The read-only mount comes after the writable one, so it wins.
    assert prefix.index(str(wc / ".swarm")) > prefix.index(str(wc))
    assert "--unshare-net" not in prefix


def test_exposed_paths_are_shown_read_only(tmp_path):
    tools = tmp_path / "tools"
    tools.mkdir()
    prefix = _module(expose=[str(tools)]).command_prefix(str(tmp_path), [], [])
    i = prefix.index(str(tools))
    assert prefix[i - 1] == "--ro-bind"


def test_a_read_only_path_under_the_hidden_home_is_shown_again(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "module").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    prefix = _module().command_prefix(str(tmp_path / "wc"), [], [str(home / "module")])
    hidden, shown = prefix.index("--tmpfs"), prefix.index(str(home / "module"))
    assert prefix[hidden + 1] == str(home)
    assert prefix[shown - 1] == "--ro-bind" and shown > hidden  # mounted after the empty home, so it is there


def test_a_program_under_the_hidden_home_is_explained_with_the_folder_to_expose(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".pi" / "agent" / "bin").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    pi = str(home / ".pi" / "agent" / "bin" / "pi")
    assert _module().hidden(pi) == (
        f"{pi} is under your home directory, which the sandbox hides from workers: "
        "add ~/.pi to `expose` in the bubblewrap profile")
    assert _module(expose=[str(home / ".pi")]).hidden(pi) is None
    assert _module(expose=["~/.pi"]).hidden(pi) is None
    assert _module().hidden(str(tmp_path / "usr" / "bin" / "node")) is None
