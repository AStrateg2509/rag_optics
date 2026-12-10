import argparse
import asyncio
import json
from getpass import getpass
from urllib.parse import urlencode

import httpx
from pydantic_settings import BaseSettings, SettingsConfigDict
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    API_BASE_URL: str = "http://localhost/api"
    WS_URL: str = "ws://localhost/ws"


def format_event(event):
    name = event["event"]
    data = event.get("data", {})
    if name == "ocr.progress":
        done, total = data["pages_done"], data["pages_total"]
        progress = "#" * (20 * done // max(total, 1))
        detail = f"job={data['job_id']} [{progress:<20}] {done}/{total}"
    else:
        detail = json.dumps(data or event.get("role"), ensure_ascii=False)
    return f"{event.get('occurred_at', '')} {name} {detail}".strip()


async def run(settings, email, password):
    delay = 1
    async with httpx.AsyncClient() as client:
        while True:
            try:
                response = await client.post(
                    settings.API_BASE_URL.rstrip("/") + "/auth/login",
                    data={"username": email, "password": password},
                )
                if response.status_code in (401, 403):
                    raise SystemExit("Ошибка входа")
                response.raise_for_status()
                query = urlencode({"token": response.json()["access_token"]})
                async with connect(f"{settings.WS_URL}?{query}") as socket:
                    delay = 1
                    async for raw in socket:
                        print(format_event(json.loads(raw)), flush=True)
            except (httpx.HTTPError, OSError, WebSocketException):
                print(f"Соединение прервано. Повтор через {delay} с", flush=True)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--email", required=True)
    parser.add_argument("--password")
    args = parser.parse_args()
    asyncio.run(run(Settings(), args.email, args.password or getpass("Пароль: ")))
