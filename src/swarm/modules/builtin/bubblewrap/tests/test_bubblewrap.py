from pathlib import Path

from swarm.modules.loader import ModuleDir, load_module
from swarm.modules.manifest import read_manifest

HERE = Path(__file__).resolve().parents[1]


def _module(**settings):
    return load_module(ModuleDir(path=HERE, manifest=read_manifest(HERE), builtin=True), "t", settings)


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
