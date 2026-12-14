from pathlib import Path

from swarm.modules.loader import ModuleDir, load_module
from swarm.modules.manifest import read_manifest
from swarm.testing.siblings import load_sibling

HERE = Path(__file__).resolve().parent
FakeGitHub = load_sibling(__file__, "fake_github").FakeGitHub


def make(tmp_path):
    remotes = tmp_path / "remotes"
    remotes.mkdir(exist_ok=True)
    fake = FakeGitHub(remotes)
    module_dir = HERE.parent
    md = ModuleDir(path=module_dir, manifest=read_manifest(module_dir), builtin=True)
    module = load_module(md, "test", {
        "owner": "o", "token": {"env": "SWARM_TEST_GITHUB_TOKEN"}, "api_url": fake.url,
        "remote_url": str(remotes) + "/{name}.git", "project_number": 1,
    })
    module._token = "test-token"
    return module, fake


def arrange(module_type, scenario, tmp_path):
    return make(tmp_path)[0]
