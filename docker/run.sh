#!/usr/bin/env bash
set -euo pipefail

image=${1:-robo-tres-rodas:local}
mode=${2:-vision}
shift 2 || true

renderer=${RENDERER:-auto}
model=${MODEL:-2}
level=${LEVEL:-1.0}
turn_gain=${TURN_GAIN:-0.1}
force_gain=${FORCE_GAIN:-2.0}
record=${RECORD:-auto}
project_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)

if [[ -z ${DISPLAY:-} || ! -d /tmp/.X11-unix ]]; then
    echo 'A simulação gráfica precisa de uma sessão Linux com X11 ou XWayland (DISPLAY). Use "make check" para validar sem janela.' >&2
    exit 1
fi
if ! command -v xauth >/dev/null; then
    echo 'Instale xauth no computador (Ubuntu/Debian: sudo apt install xauth).' >&2
    exit 1
fi

# Copia somente o cookie X11 da sessão atual sem abrir acesso global.
xauth_file=$(mktemp /tmp/omnibot-xauth.XXXXXX)
trap 'rm -f -- "$xauth_file"' EXIT
cookie=$(xauth nlist "$DISPLAY")
if [[ -z $cookie ]]; then
    echo 'Cookie X11 não encontrado. Execute na sessão gráfica do seu usuário e confira DISPLAY e XAUTHORITY.' >&2
    exit 1
fi
printf '%s\n' "$cookie" | sed 's/^..../ffff/' | xauth -f "$xauth_file" nmerge -

args=(
    --rm --init
    --user "$(id -u):$(id -g)"
    --env "DISPLAY=$DISPLAY"
    --env XAUTHORITY=/tmp/omnibot.xauth
    --env MUJOCO_GL=glfw
    --mount type=bind,src=/tmp/.X11-unix,dst=/tmp/.X11-unix,readonly
    --mount "type=bind,src=$xauth_file,dst=/tmp/omnibot.xauth,readonly"
    --mount "type=bind,src=$project_dir,dst=/app,readonly"
)

if [[ -t 0 && -t 1 ]]; then
    args+=(-it)
else
    args+=(-i)
fi

if [[ $renderer == auto ]]; then
    if command -v nvidia-smi >/dev/null && nvidia-smi -L >/dev/null 2>&1 &&
       [[ $(docker info --format '{{if index .Runtimes "nvidia"}}yes{{end}}') == yes ]]; then
        renderer=nvidia
    elif [[ -d /dev/dri ]]; then
        renderer=mesa
    else
        renderer=software
    fi
fi

case "$renderer" in
nvidia)
    args+=(--gpus all
        --env NVIDIA_DRIVER_CAPABILITIES=graphics,display,utility
        --env __NV_PRIME_RENDER_OFFLOAD=1
        --env __GLX_VENDOR_LIBRARY_NAME=nvidia
        --env LIBGL_ALWAYS_SOFTWARE=0)
    ;;
mesa)
    if [[ ! -d /dev/dri ]]; then
        echo 'Dispositivos Mesa indisponíveis em /dev/dri.' >&2
        exit 1
    fi
    args+=(--env LIBGL_ALWAYS_SOFTWARE=0 --device /dev/dri)
    for device in /dev/dri/*; do
        if [[ -c $device ]]; then
            args+=(--group-add "$(stat -c '%g' "$device")")
        fi
    done
    ;;
software)
    args+=(--env LIBGL_ALWAYS_SOFTWARE=1)
    ;;
*)
    echo 'RENDERER inválido. Use auto, nvidia, mesa ou software.' >&2
    exit 1
    ;;
esac

echo "Modo: $mode | Renderização: $renderer"

case "$mode" in
vision)
    args+=(--network none)
    exec docker run "${args[@]}" "$image" \
        python3 /app/keyboard_bluetooth.py --mujoco --simulation-only \
        --model "$model" --level "$level" \
        --sim-turn-gain "$turn_gain" --sim-force-gain "$force_gain" "$@"
    ;;
simulate)
    args+=(--network host)
    exec docker run "${args[@]}" "$image" \
        python3 /app/simulate.py --model "$model" "$@"
    ;;
duo)
    mkdir -p "$project_dir/dados"
    args+=(
        --network host
        --mount "type=bind,src=$project_dir/dados,dst=/app/dados"
        --mount type=bind,src=/run/dbus/system_bus_socket,dst=/run/dbus/system_bus_socket
    )
    exec docker run "${args[@]}" "$image" \
        python3 /app/keyboard_bluetooth.py --mujoco \
        --model "$model" --level "$level" \
        --sim-turn-gain "$turn_gain" --sim-force-gain "$force_gain" \
        --record "$record" "$@"
    ;;
*)
    echo "Modo inválido: $mode (use vision, simulate ou duo)." >&2
    exit 1
    ;;
esac
