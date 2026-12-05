import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("sandbox", Path(__file__).parent.parent / "dev" / "sandbox.py")
sandbox = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sandbox)


def test_make_try_builds_a_sandbox_that_the_printed_steps_work_in(tmp_path, ast):
    sandbox.build(tmp_path)
    project = tmp_path / "project"
    code, out, _ = ast(project, "use", "../org", "--set", "backend")
    assert code == 0 and "installed  tools:agent/reviewer" in out
    with (project / ".claude/agents/reviewer.md").open("a") as f:
        f.write("edit\n")
    code, out, err = ast(project, "select", "default")
    assert code == 1 and "blocked    tools:agent/reviewer" in err and "installed  tools:skill/review" in out
