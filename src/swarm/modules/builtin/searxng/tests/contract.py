from pathlib import Path

from swarm.modules.loader import ModuleDir, load_module
from swarm.modules.manifest import read_manifest
from swarm.testing.http import RecordedServer, Response


def arrange(module_type, scenario, tmp_path):
    server = RecordedServer()
    page = "<html><body><script>x()</script><p>This is the Swarm contract page.</p></body></html>"
    server.routes[("GET", "/contract")] = Response(200, page, {"Content-Type": "text/html"})
    server.routes[("GET", "/search")] = lambda req: Response(200, {"results": [
        {"title": "Contract", "url": f"{server.url}/contract", "content": "the contract page"}]})
    here = Path(__file__).resolve().parents[1]
    module = load_module(ModuleDir(path=here, manifest=read_manifest(here), builtin=True), "contract", {"url": server.url})
    return module, server.url
