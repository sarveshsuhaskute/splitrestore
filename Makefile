SHELL := /bin/bash
.DEFAULT_GOAL := help
PY := .venv/bin/python
TOFU := docker compose run --rm -T tofu
APPS := ledger recorder floci postgres seaweedfs rabbitmq private-api private-worker-1 private-worker-2

help:
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "make %-14s %s\n", $$1, $$2}'

check-tools:
	@command -v docker >/dev/null || { echo "Install Docker Desktop first"; exit 1; }
	@docker info >/dev/null 2>&1 || { echo "Start Docker Desktop first"; exit 1; }
	@command -v uv >/dev/null || { echo "Install uv first: brew install uv"; exit 1; }

build/requirements.txt: uv.lock
	@mkdir -p build
	uv export -q --frozen --no-dev --no-emit-project -o $@

setup: check-tools build/requirements.txt ## Install everything and build the images
	$(PY) --version 2>/dev/null || true
	uv sync -q --frozen
	$(PY) scripts/make_env.py
	$(PY) scripts/build_lambda.py
	docker compose pull -q --ignore-buildable $(filter-out ledger recorder private-%,$(APPS))
	docker pull -q public.ecr.aws/lambda/python:3.12
	docker build -q --target app -t splitrestore-app:local -f docker/app.Dockerfile .
	docker build -q -t splitrestore-tofu:local -f docker/tofu.Dockerfile .
	docker build -q --target control -t splitrestore-control:local -f docker/app.Dockerfile .
	@echo "Setup finished. Next: make demo"

up: check-tools ## Start both deployments
	$(PY) scripts/build_lambda.py
	docker compose up -d --wait $(APPS)
	$(MAKE) -s infra
	$(PY) -m splitrestore.cli prepare

infra: ## Create the AWS resources in the local emulator
	$(PY) scripts/wait_emulator.py
	@mkdir -p var
	$(TOFU) apply -input=false -auto-approve -no-color -state=/state/terraform.tfstate > var/tofu.log || { tail -30 var/tofu.log; exit 1; }
	@tail -1 var/tofu.log
