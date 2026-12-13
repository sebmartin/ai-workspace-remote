# Only `make smb` reads values from .env, two keys taken with sed the way
# scripts/init.sh's `get` does, never by including or sourcing the file. That
# keeps make's include-and-quote rules out of the picture. `make check` only
# tests whether .env exists.

.PHONY: help init build up down restart rebuild logs ps shell login \
        plugins backup-now check smb

help: ## Show this help
	@grep -hE '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) \
	  | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

init: ## Set up, or re-check, everything .env describes
	@./scripts/init.sh

# Code's Dockerfile builds FROM chat's image, which has to exist locally before
# code builds, so chat goes first.
build: ## Build the images, the shared Claude base first
	docker compose build chat
	docker compose build

up: build ## Build anything stale and start the stack. Run this after any .env change
	docker compose up -d

# --profile '*' so a samba container started under an earlier COMPOSE_PROFILES
# is removed too: Compose skips inactive profiles on down, which would leave the
# share running after Samba was turned off.
down: ## Stop the stack, including Samba whatever COMPOSE_PROFILES says
	docker compose --profile '*' down

restart: ## Restart both roles, which picks up a new Claude or plugin version, or a role's CLAUDE.md and settings.json
	docker compose restart chat code

# --pull is never given to code, whose base image exists only locally.
rebuild: ## Rebuild from scratch, refreshing base images and apt packages
	docker compose build --pull --no-cache $$(docker compose config --services | grep -vx code)
	docker compose build --no-cache code
	docker compose up -d

logs: ## Follow logs
	docker compose logs -f --tail=100

ps: ## Show container status and health
	docker compose ps

# Runs as the claude user. A claude run as root rewrites /config/.claude.json as
# root, and the next restart then loses every Remote Control session.
# `docker compose exec <role> bash` still gives root.
shell: ROLE ?= chat
shell: ## Shell into a role as claude: make shell ROLE=code (default chat)
	docker compose exec -u claude $(ROLE) bash

# `run`, not `exec`: nothing is up yet, and the service cannot start without
# credentials. Signing in is all this does, once for each role. The entrypoint
# answers Claude's other first-run questions on every start.
login: ROLE ?= code
login: build
login: ## Sign a role in, once each: make login ROLE=chat (default code)
	docker compose run --rm $(ROLE) claude auth login
	@echo
	@echo "  Signed in. Start the stack with:  make up"

# There is no discovery: NetBIOS is off and nothing advertises over mDNS, so
# the address has to come from somewhere. Here. The port is shown only when it
# is not the default 445.
smb: ## Print the SMB address, user and password
	@get() { sed -n "s/^$$1=//p" .env 2>/dev/null | tail -1 | sed 's/[[:space:]]*$$//'; }; \
	if ! get COMPOSE_PROFILES | tr ',' '\n' | grep -qx samba; then \
	  echo "  Samba is off. Set COMPOSE_PROFILES=samba in .env, or run make init, then make up."; \
	  exit 0; \
	fi; \
	port="$$(get SMB_PORT)"; \
	if [ -n "$$port" ] && [ "$$port" != 445 ]; then port=":$$port"; else port=""; fi; \
	addr="$$(hostname -I 2>/dev/null | awk '{print $$1}')"; \
	[ -n "$$addr" ] || addr="$$(hostname)"; \
	if [ -s secrets/smb_password ]; then pw="$$(cat secrets/smb_password)"; \
	else pw="(not set, run make init)"; fi; \
	printf '\n  smb://claude@%s%s/workspace\n\n' "$$addr" "$$port"; \
	printf '  user      claude\n'; \
	printf '  password  %s\n\n' "$$pw"

# Runs as the claude user, for the same reason as `shell`: a claude run as root
# rewrites /config/.claude.json as root, and the next restart then loses every
# Remote Control session.
plugins: ## Show which plugins and versions are actually live
	@for role in chat code; do \
	  echo "$$role"; \
	  docker compose exec -u claude $$role claude plugin list --json | jq '[.[] | {id, version, enabled}]'; \
	done

backup-now: ## Run a snapshot and a transcript copy immediately
	docker compose exec backup /opt/aiwr/commit.sh
	docker compose exec backup /opt/aiwr/transcripts.sh

check: ## Validate the compose file and the shell scripts, and run the tests
	@if [ -f .env ]; then docker compose config -q && echo "compose: ok"; \
	else echo "compose: no .env here, skipped (tests/test_compose_config.py checks the file)"; fi
	@command -v shellcheck >/dev/null 2>&1 \
	  && shellcheck -x scripts/init.sh claude/entrypoint.sh samba/entrypoint.sh \
	       backup/entrypoint.sh backup/scripts/*.sh claude/root-shell.bashrc \
	  && echo "shellcheck: ok" \
	  || echo "shellcheck: not installed, skipped"
	uv run --with pytest pytest -rs tests
