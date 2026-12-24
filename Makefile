SHELL := /bin/bash
.DEFAULT_GOAL := help
PY := .venv/bin/python
APPS := ledger recorder floci postgres seaweedfs rabbitmq private-api private-worker-1 private-worker-2
PRIVATE := postgres seaweedfs rabbitmq private-api private-worker-1 private-worker-2

help:
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "make %-14s %s\n", $$1, $$2}'

check-tools:
	@command -v docker >/dev/null || { echo "Install Docker Desktop first"; exit 1; }
	@docker info >/dev/null 2>&1 || { echo "Start Docker Desktop first"; exit 1; }
	@command -v uv >/dev/null || { echo "Install uv first: brew install uv"; exit 1; }

build/requirements.txt: uv.lock
	@mkdir -p build
	uv export -q --frozen --no-dev --no-emit-project -o $@

setup: check-tools build/requirements.txt ## Install everything, train the risk model and build the images
	uv sync -q --frozen
	$(PY) scripts/make_env.py
	$(PY) scripts/build_lambda.py
	$(MAKE) -s model
	docker compose pull -q floci postgres seaweedfs rabbitmq
	docker pull -q public.ecr.aws/lambda/python:3.12
	$(MAKE) -s images
	@echo "Setup finished. Next: make demo"

images: build/requirements.txt
	@mkdir -p results
	$(PY) scripts/build_lambda.py
	docker build -q --target app -t splitrestore-app:local -f docker/app.Dockerfile .
	docker build -q -t splitrestore-tofu:local -f docker/tofu.Dockerfile .
	docker build -q --target control -t splitrestore-control:local -f docker/app.Dockerfile .

model: ## Train the risk model (skipped if it exists)
	$(PY) -m splitrestore.cli train

up: check-tools ## Start both deployments with empty stores
	@test -f .env || { echo "Run make setup first"; exit 1; }
	docker compose up -d --wait --wait-timeout 180 $(APPS)
	$(MAKE) -s ca
	$(MAKE) -s infra
	$(PY) -W ignore -m splitrestore.cli prepare

ca: ## Copy the public CA certificate for programs on this Mac
	@mkdir -p var
	docker compose cp private-api:/ca/ca.crt var/ca.crt

infra: ## Create the AWS resources in the local emulator
	@mkdir -p var
	$(PY) scripts/wait_emulator.py
	docker compose run --rm -T tofu apply -input=false -auto-approve -no-color -state=/state/terraform.tfstate > var/tofu.log 2>&1 || { tail -30 var/tofu.log; exit 1; }
	@grep "Apply complete" var/tofu.log

smoke: ## Prove that every emulated AWS service works
	$(PY) scripts/wait_emulator.py
	$(PY) scripts/smoke_emulator.py

demo: up ## Start everything and open the dashboard
	docker compose up -d --wait --wait-timeout 120 control
	@echo "Dashboard: http://localhost:8090"
	@if [ -z "$$SR_NO_OPEN" ]; then open http://localhost:8090 2>/dev/null || true; fi

demo-cli: ## The whole disaster in the terminal: make demo-cli DEP=public
	$(PY) -W ignore -m splitrestore.cli disaster --deployment $(or $(DEP),private)

test-unit: ## Tests that need no containers
	$(PY) -m pytest -m "not e2e" -n 4

test: test-unit up ## All tests, including both deployments end to end
	$(PY) -W ignore -m pytest -m e2e -W ignore::DeprecationWarning

experiments-fast: ## E1, E2, E3 and E6 (no containers)
	@mkdir -p var
	$(PY) -m experiments.run e1 & p1=$$!; $(PY) -m experiments.run e2 & p2=$$!; $(PY) -m experiments.run e3 e6 & p3=$$!; \
	wait $$p1 && wait $$p2 && wait $$p3
	$(PY) -m experiments.report

experiments: experiments-fast up ## All experiments, charts and tables
	@echo "Each deployment is measured while the other one is stopped."
	docker compose stop -t 5 control $(PRIVATE)
	$(PY) -W ignore -m experiments.run e4-public live-public
	docker compose stop -t 5 floci
	docker compose up -d --wait --wait-timeout 180 $(PRIVATE)
	$(PY) -W ignore -m splitrestore.cli prepare --deployments private
	$(PY) -W ignore -m experiments.run e4-private live-private
	$(PY) -m experiments.report
	docker build -q --target control -t splitrestore-control:local -f docker/app.Dockerfile .

cloudsim: ## Extra: recovery time against the number of VMs
	docker build -q -t splitrestore-cloudsim:local extras/cloudsim
	docker run --rm splitrestore-cloudsim:local > results/extras/cloudsim.csv
	$(PY) -m extras.cloudsim.plot

vm-snapshot: ## Extra: Linux VM snapshot and restore with Lima
	bash extras/vm-snapshot/run.sh

clean: ## Remove this project's containers, volumes, images and build files (results are kept)
	-docker ps -aq --filter network=splitrestore-net --filter name=floci-aws-medroute | xargs docker rm -f
	docker compose --profile tools down -v --remove-orphans
	-docker image rm splitrestore-app:local splitrestore-control:local splitrestore-tofu:local splitrestore-cloudsim:local
	rm -rf .venv build var .env dashboard/dist dashboard/node_modules .pytest_cache .hypothesis
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
	@echo "Clean. Results and documents were kept."

.PHONY: ca help check-tools setup images model up infra smoke demo demo-cli test-unit test experiments-fast experiments cloudsim vm-snapshot clean
