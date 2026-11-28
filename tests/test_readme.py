from conftest import REPO


def test_readme_describes_the_new_setup():
    t = (REPO / "README.md").read_text()
    for s in ["./aiwr init", "./aiwr add-role", "./aiwr up", "stacks/", "templates/roles/",
              "host.env", "/etc/claude-code/CLAUDE.md", "smb://", "claude-home/<role>/",
              "WORKSPACE_UID", "github_token_code"]:
        assert s in t
    for gone in ["make init", "make up", "make login", "CLAUDE_HOSTNAME", ".env.example",
                 "claude-remote", "docker-compose.yml"]:
        assert gone not in t
