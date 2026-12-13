.DEFAULT_GOAL := help
PROJECT_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
IMAGE ?= robo-tres-rodas:local
PYTHON ?= python3
MODEL ?= 2
LEVEL ?= 1.0
TURN_GAIN ?= 0.1
FORCE_GAIN ?= 2.0
RECORD ?= auto
EXTRA_ARGS ?=

CONTROL = "$(PROJECT_DIR)/keyboard_bluetooth.py" --mujoco --model $(MODEL) --level $(LEVEL) --sim-turn-gain $(TURN_GAIN) --sim-force-gain $(FORCE_GAIN)

.PHONY: help build check docker-vision docker-sim docker-duo duo vision simulate test

help:
	@printf '%s\n' \
		'=== Docker (gêmeo digital containerizado) ===' \
		'make build          Constrói a imagem Docker ($(IMAGE))' \
		'make check          Roda todos os testes e valida o render MuJoCo sem janela' \
		'make docker-vision  Teclado + gêmeo digital MuJoCo via Docker (sem robô físico)' \
		'make docker-sim     Gêmeo digital MuJoCo + interface web via Docker' \
		'make docker-duo     Teclado + robô físico via Bluetooth + MuJoCo via Docker' \
		'' \
		'=== Execução nativa (Python local) ===' \
		'make vision         Teclado + MuJoCo, sem conectar ao robô' \
		'make duo            Teclado + robô físico por Bluetooth + MuJoCo' \
		'make simulate       MuJoCo + interface web local' \
		'make test           Executa os testes unitários localmente' \
		'' \
		'Variáveis opcionais: MODEL=2 LEVEL=1.0 TURN_GAIN=0.1 FORCE_GAIN=2.0 RENDERER=auto'

build:
	docker build -t "$(IMAGE)" "$(PROJECT_DIR)"

check: build
	docker run --rm --network none -e MUJOCO_GL=osmesa "$(IMAGE)" python3 /app/docker/smoke.py --render

docker-vision: build
	MODEL="$(MODEL)" LEVEL="$(LEVEL)" TURN_GAIN="$(TURN_GAIN)" FORCE_GAIN="$(FORCE_GAIN)" \
		bash "$(PROJECT_DIR)/docker/run.sh" "$(IMAGE)" vision $(EXTRA_ARGS)

docker-sim: build
	MODEL="$(MODEL)" \
		bash "$(PROJECT_DIR)/docker/run.sh" "$(IMAGE)" simulate $(EXTRA_ARGS)

docker-duo: build
	MODEL="$(MODEL)" LEVEL="$(LEVEL)" TURN_GAIN="$(TURN_GAIN)" FORCE_GAIN="$(FORCE_GAIN)" RECORD="$(RECORD)" \
		bash "$(PROJECT_DIR)/docker/run.sh" "$(IMAGE)" duo $(EXTRA_ARGS)

duo:
	$(PYTHON) $(CONTROL) --record "$(RECORD)" $(EXTRA_ARGS)

vision:
	$(PYTHON) $(CONTROL) --simulation-only $(EXTRA_ARGS)

simulate:
	$(PYTHON) "$(PROJECT_DIR)/simulate.py" --model $(MODEL) $(EXTRA_ARGS)

test:
	$(PYTHON) -m unittest discover -s "$(PROJECT_DIR)/tests" -v
