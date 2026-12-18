# Entry point for every operation. ENV defaults to test.
#   make setup
#   make lint
#   make check  ENV=test [TAGS=common] [LIMIT=db]
#   make apply  ENV=test [TAGS=common] [LIMIT=db]
#   make bootstrap ENV=test [LIMIT=test-db]     # first run on a fresh VM, as root
#   EXTRA='-e foo=bar' passes extra arguments to ansible-playbook
#   make restore ENV=test SERVICE=mealie [SOURCE=local]  # DESTRUCTIVE: drops and restores one database
#   make apply  ENV=prod CONFIRM=yes            # prod: only after `make check ENV=prod` was reviewed
#   make secrets-init ENV=prod                  # create/complete the env's secrets file (random values + placeholders)

ENV     ?= test
TAGS    ?=
LIMIT   ?=
CONFIRM ?=
EXTRA   ?=
SERVICE ?=
SOURCE  ?= restic

RUN       := mise exec --
INVENTORY := inventories/$(ENV)/hosts.yml
ARGS      := -i $(INVENTORY) $(if $(TAGS),--tags $(TAGS)) $(if $(LIMIT),--limit $(LIMIT)) $(EXTRA)

.DEFAULT_GOAL := help
.PHONY: help setup lint syntax check apply bootstrap restore secrets-init guard-env guard-prod

help: ## Show this help
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

setup: ## Install pinned tools, Python deps, Ansible collections and pre-commit hooks
	mise install
	$(RUN) pip install --quiet --requirement requirements.txt
	$(RUN) ansible-galaxy collection install --requirements-file requirements.yml
	$(RUN) pre-commit install

lint: ## Run all pre-commit hooks (ansible-lint, yamllint, gitleaks, ...) on every file
	$(RUN) pre-commit run --all-files

syntax: guard-env ## Syntax-check all playbooks against ENV's inventory (no host contact)
	$(RUN) ansible-playbook -i $(INVENTORY) --syntax-check playbooks/bootstrap.yml playbooks/site.yml playbooks/restore.yml

check: guard-env ## Dry run with diff (--check --diff)
	$(RUN) ansible-playbook $(ARGS) --check --diff playbooks/site.yml

apply: guard-env guard-prod ## Apply site.yml for real
	$(RUN) ansible-playbook $(ARGS) playbooks/site.yml

bootstrap: guard-env guard-prod ## First run on fresh VMs as root: admin user, SSH keys, sshd hardening
	$(RUN) ansible-playbook $(ARGS) playbooks/bootstrap.yml

restore: guard-env guard-prod ## Restore one database: SERVICE=<db> [SOURCE=restic|local] (DESTRUCTIVE)
	@test -n "$(SERVICE)" || { echo "Set SERVICE=<database>"; exit 1; }
	$(RUN) ansible-playbook $(ARGS) playbooks/restore.yml \
		-e restore_service=$(SERVICE) -e restore_source=$(SOURCE) -e restore_confirm=$(CONFIRM)

secrets-init: guard-env ## Create/complete ENV's secrets.sops.yml: random secrets + CHANGE_ME placeholders
	$(RUN) python scripts/secrets-init.py $(ENV)

guard-env:
	@test -f $(INVENTORY) || { echo "Unknown ENV '$(ENV)': $(INVENTORY) not found"; exit 1; }

guard-prod:
	@if [ "$(ENV)" = "prod" ] && [ "$(CONFIRM)" != "yes" ]; then \
		echo "Refusing to change prod without CONFIRM=yes."; \
		echo "Run 'make check ENV=prod' first and review the diff."; \
		exit 1; \
	fi
