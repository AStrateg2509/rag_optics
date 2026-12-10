#!/usr/bin/env bash
# Запустить из корня репозитория после старта сервисов и ws-client.
set -euo pipefail
pdf=${1:?Укажите путь к скану PDF}
question=${2:?Укажите вопрос по содержанию скана}
base=${API_BASE_URL:-http://localhost/api}
[[ -r "$pdf" ]] || { echo "Скан недоступен: $pdf" >&2; exit 1; }
password=${SEED_ADMIN_PASSWORD:-$(uv run python -c 'from dotenv import dotenv_values; print(dotenv_values(".env").get("SEED_ADMIN_PASSWORD",""))')}
token=$(curl -fsS "$base/auth/login" -d username=admin@corag.local --data-urlencode "password=$password" | jq -er .access_token)
auth=(-H "Authorization: Bearer $token")
# Отдельный демонстрационный выпуск сохраняет ранее загруженные сканы.
# Фильтр RAG принимает год. Отделяем новый скан от копий прошлых демонстраций.
for ((year=2027; year<=2100; year++)); do
    count=$(curl -fsS "$base/issues?year=$year&limit=1" "${auth[@]}" | jq -er '.total')
    (( count > 0 )) || break
done
(( year <= 2100 )) || { echo "Свободный демонстрационный год не найден" >&2; exit 1; }
number=1
issue=$(curl -fsS "$base/issues" "${auth[@]}" --json "{\"year\":$year,\"number\":$number}" | jq -er .id)
curl -fsS "$base/issues/$issue/scan" "${auth[@]}" -F "file=@$pdf;type=application/pdf" >/dev/null
job=$(curl -fsS -X POST "$base/issues/$issue/ocr" "${auth[@]}" | jq -er .id)
echo "issue=$issue job=$job"
deadline=$((SECONDS+7200))
while (( SECONDS < deadline )); do
    status=$(curl -fsS "$base/ocr-jobs/$job" "${auth[@]}")
    echo "$status" | jq -c '{status,pages_done,pages_total,error}'
    [[ $(jq -r .status <<<"$status") != failed ]] || exit 1
    state=$(curl -fsS "$base/issues/$issue" "${auth[@]}" | jq -er .status)
    [[ $state != indexed ]] || break
    sleep 3
done
[[ $state == indexed ]] || { echo "Истекло время ожидания индексации" >&2; exit 1; }
answer=$(curl -fsS "$base/rag/ask" "${auth[@]}" --json "$(jq -n --arg q "$question" --argjson y "$year" '{question:$q,year_from:$y,year_to:$y}')")
jq '{answer,found,citations:[.citations[]|{issue_id,page_number}]}' <<<"$answer"
jq -e --argjson id "$issue" '.found and any(.citations[]; .issue_id==$id and .page_number>=1)' <<<"$answer" >/dev/null
