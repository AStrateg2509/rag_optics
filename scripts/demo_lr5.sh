#!/usr/bin/env bash
# Запуск из корня репозитория после docker compose up -d.
set -Eeuo pipefail
pdf=${1:?Укажите путь к PDF}
question=${2:?Укажите вопрос по содержанию PDF}
[[ -r "$pdf" ]] || { echo "Скан недоступен: $pdf" >&2; exit 1; }
report=$(mktemp)
trap 'rm -f "$report"' EXIT
trap 'docker compose ps -a >&2; docker compose logs --tail 12 rag ocr-worker api >&2' ERR

wait_for_stack() {
    local deadline=$((SECONDS + 2400)) states
    while (( SECONDS < deadline )); do
        states=$(docker compose ps -a --format json | jq -s 'flatten')
        if jq -e 'any(.[]; .Health == "unhealthy" or (.State == "exited" and .ExitCode != 0))' <<<"$states" >/dev/null; then
            echo "Один из контейнеров завершился с ошибкой или unhealthy" >&2
            return 1
        fi
        if jq -e '
            ([.[] | select(.Health == "healthy") | .Service] | sort) ==
                ["api","llm","nginx","notification","ocr-worker","postgres","rabbitmq","rag"] and
            ([.[] | select(.State == "exited" and .ExitCode == 0) | .Service] | sort) ==
                ["llm-init","migrate"]
        ' <<<"$states" >/dev/null; then return; fi
        sleep 3
    done
    echo "Истекло время ожидания контейнеров" >&2
    return 1
}

wait_for_stack
# Опубликованный порт учитывает NGINX_PORT из .env.
port=$(docker compose port nginx 80 | head -1)
export API_BASE_URL="http://localhost:${port##*:}/api"
SEED_ADMIN_PASSWORD=$(docker compose run --no-deps --rm -T --entrypoint printenv migrate SEED_ADMIN_PASSWORD)
export SEED_ADMIN_PASSWORD
bash scripts/demo_lr4.sh "$pdf" "$question" | tee "$report"
issue=$(sed -nE 's/^issue=([0-9]+) job=[0-9]+$/\1/p' "$report")
[[ "$issue" =~ ^[0-9]+$ ]]

# down сохраняет именованные тома. После up получаем новый JWT.
docker compose down
docker compose up -d
wait_for_stack
token=$(curl -fsS "$API_BASE_URL/auth/login" -d username=admin@corag.local \
    --data-urlencode "password=$SEED_ADMIN_PASSWORD" | jq -er .access_token)
auth=(-H "Authorization: Bearer $token")
year=$(curl -fsS "${auth[@]}" "$API_BASE_URL/issues/$issue" | jq -er 'select(.status=="indexed") | .year')
curl -fsS "${auth[@]}" "$API_BASE_URL/issues/$issue/pages/1" | jq -e '(.text_md | length) > 0' >/dev/null
payload=$(jq -n --arg q "$question" --argjson y "$year" '{question:$q,year_from:$y,year_to:$y}')
curl -fsS "${auth[@]}" "$API_BASE_URL/rag/ask" --json "$payload" |
    jq -e --argjson id "$issue" 'select(.found and any(.citations[]; .issue_id==$id and .page_number>=1)) | {found,citations}'
echo "После перезапуска выпуск $issue, распознанная страница и источники доступны."
