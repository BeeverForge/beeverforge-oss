TEST = "tests/test_the_default_front_end_is_its_own_module.py"
APP = "beeverforge/api/app.py"
FRONT = "beeverforge/frontend.py"
GUIDE = "docs/reference/building-a-front-end.md"

MUTATIONS = [
    ("the API serves the page: `_read_panel` is defined in app.py", APP, "app = FastAPI(title=",
     "def _read_panel():\n    return \"\"\n\n\napp = FastAPI(title="),
    ("the example calls an address not in the contract", GUIDE,
     '    const projects = await api("/api/v1/projects");',
     '    const projects = await api("/api/v1/not-a-route");'),
]
