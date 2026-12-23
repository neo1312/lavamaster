#!/bin/bash
set -euo pipefail

VPS_HOST="root@5.75.162.179"

stack_config() {
    case "$1" in
        stage)
            STACK_DIR="/app/lavamaster_stage"
            COMPOSE_FILE="docker-compose.stage.yml"
            ENV_FILE=".env.stage"
            STACK_PORT=8085
            ;;
        prod)
            STACK_DIR="/app/lavamaster"
            COMPOSE_FILE="docker-compose.prod.yml"
            ENV_FILE=".env.prod"
            STACK_PORT=8086
            ;;
        prod2)
            STACK_DIR="/app/lavamaster_prod2"
            COMPOSE_FILE="docker-compose.prod2.yml"
            ENV_FILE=".env.prod2"
            STACK_PORT=8089
            ;;
        *)
            echo "Unknown stack: $1" >&2
            exit 1
            ;;
    esac
}

stack_port() {
    stack_config "$1"
    echo "$STACK_PORT"
}

confirm() {
    local prompt="$1"
    local yes="${2:-0}"
    if [ "$yes" = "1" ]; then
        return 0
    fi
    if [ ! -t 0 ]; then
        echo "Refusing to continue without confirmation. Use --yes to skip the prompt." >&2
        exit 1
    fi
    local reply
    read -r -p "$prompt [y/N] " reply
    case "$reply" in
        y|Y|yes|YES) ;;
        *)
            echo "Aborted."
            exit 1
            ;;
    esac
}

deploy_remote() {
    local stack="$1"
    stack_config "$stack"
    local health_host="${VPS_HOST#*@}"
    echo "==> Deploying $stack: $VPS_HOST:$STACK_DIR (:$STACK_PORT)"
    ssh "$VPS_HOST" bash -s -- "$STACK_DIR" "$COMPOSE_FILE" "$ENV_FILE" "$STACK_PORT" "$stack" "$health_host" <<'REMOTE'
set -euo pipefail
DIR="$1"
COMPOSE_FILE="$2"
ENV_FILE="$3"
PORT="$4"
STACK="$5"
HEALTH_HOST="$6"

cd "$DIR"
echo "Pulling main in $DIR ..."
git pull --ff-only

echo "Building and starting $STACK ..."
docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" up -d --build --remove-orphans

echo "Health checking http://$HEALTH_HOST:$PORT/ ..."
code="000"
for _ in $(seq 1 30); do
    code=$(curl -s -o /dev/null -w '%{http_code}' -H "Host: $HEALTH_HOST" "http://127.0.0.1:$PORT/" || true)
    case "$code" in
        2[0-9][0-9]|3[0-9][0-9]) break ;;
    esac
    sleep 2
done

case "$code" in
    2[0-9][0-9]|3[0-9][0-9])
        echo "Health check OK (HTTP $code)."
        ;;
    *)
        echo "Health check failed (HTTP $code). Recent web logs:" >&2
        docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" logs --tail=50 web >&2 || true
        exit 1
        ;;
esac

docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" ps
REMOTE
    echo "==> $stack deployed successfully."
}

usage() {
    cat <<'EOF'
Usage:
  ./deploy.sh local
  ./deploy.sh stage ["commit message"]
  ./deploy.sh prod [--yes]
  ./deploy.sh prod2 [--yes]
  ./deploy.sh prod-all [--yes]

Flow:
  1. local        Run Django dev server locally.
  2. stage        Commit/push local changes (if any), then deploy to staging (:8085).
  3. Test on stage.
  4. prod/prod2   Pull main on the VPS and rebuild that prod stack.
     prod-all     Deploy both prod stacks (:8086 and :8089).
EOF
}

ENV_NAME="${1:-local}"
shift || true

case "$ENV_NAME" in
    local)
        source venv/bin/activate
        python manage.py makemigrations
        python manage.py migrate
        python manage.py runserver 0.0.0.0:8000
        ;;

    stage)
        COMMIT_MSG="${1:-}"
        if [ -n "$(git status --porcelain)" ]; then
            if [ -z "$COMMIT_MSG" ]; then
                echo "Working tree has changes. Pass a commit message:" >&2
                echo "  ./deploy.sh stage \"your message\"" >&2
                git status --short >&2
                exit 1
            fi
            git add .
            git commit -m "$COMMIT_MSG"
        fi
        git push origin main
        deploy_remote stage
        ;;

    prod|prod2)
        YES=0
        if [ "${1:-}" = "--yes" ]; then
            YES=1
        fi
        confirm "Deploy to $ENV_NAME (port $(stack_port "$ENV_NAME"))?" "$YES"
        deploy_remote "$ENV_NAME"
        ;;

    prod-all)
        YES=0
        if [ "${1:-}" = "--yes" ]; then
            YES=1
        fi
        confirm "Deploy to BOTH prod stacks (prod :8086, prod2 :8089)?" "$YES"
        deploy_remote prod
        deploy_remote prod2
        ;;

    *)
        usage
        exit 1
        ;;
esac
