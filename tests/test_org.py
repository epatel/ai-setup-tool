import pytest
from conftest import commit, git


@pytest.fixture
def org(tmp_path, ast, source):
    """An org repo built with ast itself: default set, and proj-fenix that extends it."""
    repo = tmp_path / "org"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    assert ast(repo, "init", "--org")[0] == 0
    commit(repo, {"skills/house-style/SKILL.md": "house style\n"})
    assert ast(repo, "source", "add", source.as_uri(), "--name", "tools")[0] == 0
    assert ast(repo, "source", "add", ".", "--name", "org")[0] == 0
    assert ast(repo, "add", "alpha", "beta", "house-style")[0] == 0  # goes to set 'default'
    assert ast(repo, "set", "new", "proj-fenix", "--extends", "default", "--description", "Fenix")[0] == 0
    assert ast(repo, "add", "reviewer", "--set", "proj-fenix")[0] == 0
    assert ast(repo, "disable", "beta", "--set", "proj-fenix")[0] == 0
    commit(repo, {})
    return repo


def test_org_repo_is_managed_with_ast(ast, org):
    config = (org / "ast-org.toml").read_text()
    assert "[sets.proj-fenix]" in config and "extends = [" in config and '"tools:skill/beta"' in config
    code, out, _ = ast(org, "status")
    assert code == 0 and "proj-fenix: 3 tools" in out and "default: 3 tools" in out
    _, out, _ = ast(org, "list", "--set", "proj-fenix")
    assert "tools:skill/alpha      from default" in out and "excluded: tools:skill/beta" in out

    code, _, err = ast(org, "rm", "alpha", "--set", "proj-fenix")
    assert code == 2 and "inherited" in err
    code, _, err = ast(org, "set", "rm", "default")
    assert code == 2 and "extended by" in err
    assert ast(org, "enable", "beta", "--set", "proj-fenix")[0] == 0
    assert "proj-fenix: 4 tools" in ast(org, "status")[1]


def test_project_uses_and_selects_a_set(ast, project, org):
    code, out, _ = ast(project, "use", "../org")
    assert code == 0 and "pick a set" in out and "proj-fenix" in out
    assert not (project / ".claude").exists()

    code, out, _ = ast(project, "select", "proj-fenix")
    assert code == 0
    assert (project / ".claude/skills/alpha/SKILL.md").exists()
    assert (project / ".claude/skills/house-style/SKILL.md").read_text() == "house style\n"
    assert (project / ".claude/agents/reviewer.md").exists()
    assert not (project / ".claude/skills/beta").exists()
    assert "*  proj-fenix" in ast(project, "select")[1]
    _, out, _ = ast(project, "list")
    assert "set:default" in out and "set:proj-fenix" in out

    assert ast(project, "select", "default")[0] == 0
    assert (project / ".claude/skills/beta").exists()
    assert not (project / ".claude/agents/reviewer.md").exists()


def test_project_adjusts_its_set_locally(ast, project, org):
    ast(project, "use", "../org", "--set", "default")
    code, _, err = ast(project, "rm", "alpha")
    assert code == 2 and "ast disable" in err
    assert ast(project, "disable", "alpha")[0] == 0
    assert not (project / ".claude/skills/alpha").exists()
    assert ast(project, "add", "ship")[0] == 0  # a tool outside the set, from an org source
    assert (project / ".claude/commands/ship.md").exists()
    config = (project / "ast.toml").read_text()
    assert '"tools:command/ship"' in config and '"tools:skill/alpha"' in config
    assert ast(project, "add", "alpha")[0] == 0  # adding a disabled set tool re-enables it
    assert (project / ".claude/skills/alpha").exists()


def test_org_changes_reach_projects_on_update(ast, project, org):
    ast(project, "use", "../org", "--set", "default")
    ast(org, "rm", "beta")
    ast(org, "add", "ship")
    commit(org, {"skills/house-style/SKILL.md": "house style v2\n"})

    code, out, _ = ast(project, "status")
    assert code == 0 and "updates available" in out
    assert "install  tools:command/ship" in out and "remove   tools:skill/beta" in out
    assert (project / ".claude/skills/beta").exists()  # nothing changes until update

    assert ast(project, "update")[0] == 0
    assert not (project / ".claude/skills/beta").exists()
    assert (project / ".claude/commands/ship.md").exists()
    assert (project / ".claude/skills/house-style/SKILL.md").read_text() == "house style v2\n"


def test_use_remove_uninstalls_set_tools(ast, project, org):
    ast(project, "use", "../org", "--set", "default")
    assert ast(project, "use", "--remove")[0] == 0
    assert not (project / ".claude").exists()
    assert "[org]" not in (project / "ast.toml").read_text()


def test_list_tree_shows_set_inheritance(ast, project, org):
    code, out, _ = ast(org, "list", "--tree")
    assert code == 0
    lines = out.splitlines()
    assert lines[0].startswith("default  (3 tools)")
    assert "│   + tools:skill/alpha" in lines
    assert any(line.startswith("└── proj-fenix  (3 tools)  Fenix") for line in lines)
    assert "        + tools:agent/reviewer" in lines and "        - tools:skill/beta" in lines

    assert ast(project, "list", "--tree")[0] == 2  # no org in use yet
    ast(project, "use", "../org", "--set", "proj-fenix")
    assert "proj-fenix  (3 tools)  Fenix  <- selected" in ast(project, "list", "--tree")[1]


def test_setup_prompt_carries_the_org_repos_own_steps(ast, project, org, tmp_path):
    commit(
        org,
        {"prompts/setup.md": "Apply our patterns.\n\n{{include cards/rules.md}}\n", "cards/rules.md": "Rule one.\n"},
    )
    code, out, _ = ast(tmp_path, "prompt", "setup", str(org))  # before the project uses the org repo
    assert code == 0 and out.index("## Steps from the org repo") < out.index("Apply our patterns.")
    assert "Rule one." in out and "do that section now" in out

    ast(project, "use", "../org", "--set", "default")
    ast(project, "update")
    out = ast(project, "prompt", "setup")[1]  # no repo named: the org repo in use
    assert "Apply our patterns." in out and "Rule one." in out
    assert "setup" not in [line.split()[0] for line in ast(project, "prompt")[1].splitlines()[3:]]


def test_adopt_prompt_carries_the_org_repos_own_steps(ast, project, org, tmp_path):
    commit(org, {"prompts/adopt.md": "Map the old record.\n\n{{include cards/old.md}}\n", "cards/old.md": "Old.\n"})
    code, out, _ = ast(tmp_path, "prompt", "adopt", str(org))
    assert code == 0 and f"Run `ast use {org}`" in out
    assert out.index("## Steps from the org repo") < out.index("Map the old record.") and "Old." in out

    ast(project, "use", "../org")
    out = ast(project, "prompt", "adopt")[1]  # no repo named: the org repo in use
    assert "shows an `org:` line" in out and "Map the old record." in out

    out = ast(tmp_path, "prompt", "adopt")[1]  # no org at all: the generic steps only
    assert "## Steps from the org repo" not in out


def test_tool_edits_in_a_set_say_what_happened_and_save_all_or_nothing(ast, org):
    def run(*argv):
        code, out, err = ast(org, *argv, "--set", "proj-fenix")
        return code, (out + err).strip()

    assert run("add", "alpha") == (0, "tools:skill/alpha is in set 'proj-fenix'")  # inherited already
    assert run("add", "beta") == (0, "tools:skill/beta is in set 'proj-fenix'")  # leaves the exclude list
    code, text = run("rm", "alpha")
    assert code == 2 and "tools:skill/alpha is inherited by 'proj-fenix'; exclude it with `ast disable alpha" in text
    assert run("rm", "ship")[1] == "ast: tools:command/ship is not in set 'proj-fenix'"
    assert run("enable", "alpha")[1] == "ast: tools:skill/alpha is not excluded from set 'proj-fenix'"
    assert run("disable", "reviewer")[1] == (
        "ast: tools:agent/reviewer is not inherited by set 'proj-fenix' (use `ast rm --set proj-fenix`)"
    )
    assert run("disable", "alpha") == (0, "tools:skill/alpha excluded from set 'proj-fenix'")
    assert run("enable", "alpha") == (0, "tools:skill/alpha included in set 'proj-fenix'")

    before = (org / "ast-org.toml").read_text()
    assert run("rm", "reviewer", "alpha")[0] == 2  # the second one fails: nothing is saved
    assert (org / "ast-org.toml").read_text() == before
    assert run("rm", "reviewer") == (0, "removed tools:agent/reviewer from set 'proj-fenix'")


def test_tool_edits_in_a_project_say_what_happened_and_save_all_or_nothing(ast, project, org):
    assert ast(project, "use", "../org", "--set", "default")[0] == 0
    code, _, err = ast(project, "rm", "alpha")
    assert code == 2 and "tools:skill/alpha comes from set 'default'; turn it off for this project with" in err
    assert ast(project, "rm", "ship")[2].strip() == "ast: tools:command/ship was not added to this project"
    assert ast(project, "disable", "ship")[2].strip() == (
        "ast: tools:command/ship is not part of this project (add it with `ast add ship`)"
    )
    before = (project / "ast.toml").read_text()
    assert ast(project, "add", "ship", "nope")[0] == 2  # the second one fails: nothing is saved
    assert (project / "ast.toml").read_text() == before
    assert ast(project, "add", "ship", "alpha")[0] == 0  # alpha comes from the set: not added again
    assert '"tools:command/ship"' in (project / "ast.toml").read_text()
    assert '"tools:skill/alpha"' not in (project / "ast.toml").read_text()
    assert ast(project, "disable", "alpha")[0] == 0 and ast(project, "rm", "ship")[0] == 0
    assert not (project / ".claude/skills/alpha").exists() and not (project / ".claude/commands/ship.md").exists()


def test_a_project_can_see_what_a_set_holds_before_selecting_it(ast, project, org):
    ast(project, "use", "../org")
    assert "`ast select --show <set>`" in ast(project, "select")[1]
    code, out, _ = ast(project, "select", "proj-fenix", "--show")
    assert code == 0 and "proj-fenix (extends default):" in out
    assert "tools:skill/alpha      from default" in out and "excluded: tools:skill/beta" in out
    assert "default:" not in out and not (project / ".claude").exists()
    assert "default:" in ast(project, "select", "--show")[1]
    code, _, err = ast(project, "select", "nope", "--show")
    assert code == 2 and "unknown set 'nope'" in err


def test_update_announces_new_prompts_and_tools_that_it_does_not_install(ast, project, org):
    commit(org, {"prompts/old.md": "# Old\n"})
    ast(project, "use", "../org", "--set", "default")
    commit(
        org,
        {
            "prompts/lifecycle.md": "# Lifecycle\n",
            "prompts/setup.md": "Steps for a built-in prompt.\n",
            "cards/lifecycle.md": "# Lifecycle\n",
            "cards/extra.md": "# Extra\n",
        },
    )
    code, out, _ = ast(project, "update")
    assert code == 0 and "up to date" in out
    assert "new in org, not applied: lifecycle (`ast prompt <name>`)" in out
    assert "new in org, not installed: card/extra (`ast add <tool>`)" in out
    assert not (project / "cards").exists()
    assert "new in" not in ast(project, "update")[1]  # said once, when the source moves


def test_update_does_not_announce_a_new_tool_that_the_set_installs(ast, project, org):
    ast(project, "use", "../org", "--set", "default")
    commit(org, {"cards/rules.md": "# Rules\n\nOur rules.\n"})
    ast(org, "add", "org:card/rules", "--set", "default")
    commit(org, {})
    _, out, _ = ast(project, "update")
    assert "installed  org:card/rules" in out and "new in" not in out
