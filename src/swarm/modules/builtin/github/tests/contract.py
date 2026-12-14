from pathlib import Path

from swarm.modules.loader import load_module
from swarm.testing.siblings import load_sibling

HERE = Path(__file__).resolve().parent
FakeGitHub = load_sibling(__file__, "fake_github").FakeGitHub


def make(tmp_path):
    remotes = tmp_path / "remotes"
    remotes.mkdir(exist_ok=True)
    fake = FakeGitHub(remotes)
    module = load_module(HERE.parent, {
        "owner": "o", "token": {"env": "SWARM_TEST_GITHUB_TOKEN"}, "api_url": fake.url,
        "remote_url": str(remotes) + "/{name}.git", "project_number": 1,
    }, environ={"SWARM_TEST_GITHUB_TOKEN": "test-token"})
    return module, fake


def arrange(module_type, scenario, tmp_path):
    return make(tmp_path)[0]
