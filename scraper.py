import asyncio
import csv
import json
import os
from datetime import datetime
from urllib.parse import quote
from playwright.async_api import async_playwright

SESSION_FILE = "session/cookies.json"
LOG_FILE = "search_log.csv"

CITY_SLUGS = {
    "москва": "moscow",
    "санкт-петербург": "saint-petersburg",
    "спб": "saint-petersburg",
    "питер": "saint-petersburg",
    "новосибирск": "novosibirsk",
    "екатеринбург": "yekaterinburg",
    "нижний новгород": "nizhny-novgorod",
    "казань": "kazan",
    "красноярск": "krasnoyarsk",
    "омск": "omsk",
    "самара": "samara",
    "уфа": "ufa",
    "ростов-на-дону": "rostov-on-don",
    "краснодар": "krasnodar",
    "пермь": "perm",
    "воронеж": "voronezh",
    "волгоград": "volgograd",
    "кемерово": "kemerovo",
    "тюмень": "tyumen",
    "иркутск": "irkutsk",
    "хабаровск": "khabarovsk",
    "владивосток": "vladivostok",
    "барнаул": "barnaul",
    "тольятти": "tolyatti",
    "ижевск": "izhevsk",
    "ульяновск": "ulyanovsk",
    "саратов": "saratov",
    "томск": "tomsk",
    "оренбург": "orenburg",
    "новокузнецк": "novokuznetsk",
    "рязань": "ryazan",
    "набережные челны": "naberezhnye-chelny",
    "ярославль": "yaroslavl",
    "астрахань": "astrakhan",
    "пенза": "penza",
    "липецк": "lipetsk",
    "тула": "tula",
    "киров": "kirov",
    "чебоксары": "cheboksary",
    "калининград": "kaliningrad",
    "курск": "kursk",
    "магнитогорск": "magnitogorsk",
    "тверь": "tver",
    "белгород": "belgorod",
    "сочи": "sochi",
    "архангельск": "arkhangelsk",
    "владимир": "vladimir",
    "чита": "chita",
    "мурманск": "murmansk",
    "нижний тагил": "nizhny-tagil",
    "улан-удэ": "ulan-ude",
    "якутск": "yakutsk",
    "ставрополь": "stavropol",
    "симферополь": "simferopol",
    "брянск": "bryansk",
    "иваново": "ivanovo",
    "сургут": "surgut",
    "махачкала": "makhachkala",
    "нижневартовск": "nizhnevartovsk",
    "череповец": "cherepovets",
    "вологда": "vologda",
    "смоленск": "smolensk",
    "курган": "kurgan",
    "владикавказ": "vladikavkaz",
    "саранск": "saransk",
    "балашиха": "balashikha",
    "подольск": "podolsk",
    "химки": "khimki",
}


def city_to_slug(city: str) -> str | None:
    return CITY_SLUGS.get(city.lower().strip())


def _extract_price(price_data: dict) -> float | None:
    if not isinstance(price_data, dict):
        return None
    new = price_data.get("new", {})
    if not isinstance(new, dict):
        return None
    ptype = new.get("type")
    if ptype == "value":
        v = new.get("value")
        return v / 100.0 if v is not None else None
    elif ptype == "range":
        v = new.get("from")
        return v / 100.0 if v is not None else None
    return None


def _extract_old_price(price_data: dict) -> float | None:
    if not isinstance(price_data, dict):
        return None
    old = price_data.get("old", {})
    if not isinstance(old, dict):
        return None
    v = old.get("value")
    return v / 100.0 if v is not None else None


def _parse_items(raw_items: list) -> list[dict]:
    offers = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        title = item.get("title") or item.get("name") or ""
        if not title:
            continue

        top_segments = item.get("segments") or []
        sub_items = item.get("items", [])

        if sub_items:
            for sub in sub_items:
                if not isinstance(sub, dict):
                    continue
                partner = sub.get("partner") or {}
                store = partner.get("name", "Магазин")
                price = _extract_price(sub.get("priceData"))
                old_price = _extract_old_price(sub.get("priceData"))
                sub_title = sub.get("title") or title
                segments = sub.get("segments") or top_segments
                if price is not None:
                    offers.append({
                        "name": sub_title,
                        "store": store,
                        "price": price,
                        "old_price": old_price,
                        "segments": segments,
                    })
        else:
            price = _extract_price(item.get("priceData"))
            old_price = _extract_old_price(item.get("priceData"))
            partner = item.get("partner") or {}
            store = partner.get("name", "") if isinstance(partner, dict) else ""
            if price is not None:
                offers.append({
                    "name": title,
                    "store": store or "Магазин",
                    "price": price,
                    "old_price": old_price,
                    "segments": top_segments,
                })

    return offers


def _deduplicate(offers: list[dict]) -> list[dict]:
    seen = set()
    result = []
    for o in offers:
        # Ключ дедупликации: магазин + первые 40 символов названия + цена
        key = (o["store"], o["name"][:40].lower().strip(), round(o["price"]))
        if key not in seen:
            seen.add(key)
            result.append(o)
    return result


def save_to_log(city: str, query: str, offers: list[dict]):
    """Сохраняет результаты поиска в CSV-файл для анализа цен."""
    file_exists = os.path.exists(LOG_FILE)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    with open(LOG_FILE, "a", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(["дата", "город", "запрос", "магазин", "товар", "цена", "было"])
        for o in offers:
            writer.writerow([
                ts, city, query,
                o["store"], o["name"],
                f"{o['price']:.2f}",
                f"{o['old_price']:.2f}" if o.get("old_price") else "",
            ])


# Заблокированные типы ресурсов — не нужны для получения данных
_BLOCK_TYPES = {"image", "stylesheet", "font", "media"}
_BLOCK_PATTERNS = ["*.png", "*.jpg", "*.jpeg", "*.gif", "*.svg", "*.woff", "*.woff2", "*.css"]


async def search_offers(city_slug: str, query: str, city_name: str = "") -> list[dict]:
    url = f"https://edadeal.ru/{city_slug}/offers/search?keywords={quote(query)}"
    collected: list[dict] = []
    got_result = asyncio.Event()

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--blink-settings=imagesEnabled=false"],
        )
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            locale="ru-RU",
        )

        # Загружаем куки для ускорения (пропускаем SSO-редиректы)
        if os.path.exists(SESSION_FILE):
            with open(SESSION_FILE, "r", encoding="utf-8") as f:
                cookies = json.load(f)
            await context.add_cookies(cookies)

        page = await context.new_page()

        # Блокируем картинки, шрифты, стили — они не нужны для данных
        async def block_resources(route):
            if route.request.resource_type in _BLOCK_TYPES:
                await route.abort()
            else:
                await route.continue_()

        await page.route("**/*", block_resources)

        # Перехватываем ответ поискового API
        async def on_response(response):
            if "search.edadeal.io/api/v4/search" in response.url:
                ct = response.headers.get("content-type", "")
                if "json" in ct:
                    try:
                        data = await response.json()
                        if isinstance(data, dict) and "items" in data:
                            parsed = _parse_items(data["items"])
                            collected.extend(parsed)
                            if parsed:
                                got_result.set()
                    except Exception:
                        pass

        page.on("response", on_response)

        await page.goto(url, wait_until="domcontentloaded", timeout=30000)

        # Убираем диалог подтверждения города если появился
        try:
            btn = await page.wait_for_selector('button:has-text("Да")', timeout=2000)
            await btn.click(force=True)
        except Exception:
            pass

        # Ждём результатов — либо получили данные, либо таймаут 8 сек
        try:
            await asyncio.wait_for(got_result.wait(), timeout=8.0)
        except asyncio.TimeoutError:
            pass

        # Сохраняем куки для следующего запуска
        os.makedirs("session", exist_ok=True)
        cookies_data = await context.cookies()
        with open(SESSION_FILE, "w", encoding="utf-8") as f:
            json.dump(cookies_data, f, ensure_ascii=False)

        await browser.close()

    # Дедупликация
    collected = _deduplicate(collected)

    # Сохраняем в лог для анализа
    if collected and city_name:
        save_to_log(city_name, query, collected)

    return collected
