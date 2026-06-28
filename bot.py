import json
import logging
import os
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ConversationHandler,
    ContextTypes,
    filters,
)
from scraper import search_offers, city_to_slug

load_dotenv()

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "")
CITIES_FILE = "user_cities.json"

# Состояния диалога
WAITING_CITY = 1
WAITING_PRODUCT = 2

# user_id -> (city_name, city_slug)
user_cities: dict[int, tuple[str, str]] = {}


def load_cities():
    if os.path.exists(CITIES_FILE):
        with open(CITIES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        for uid, pair in data.items():
            user_cities[int(uid)] = tuple(pair)


def save_cities():
    with open(CITIES_FILE, "w", encoding="utf-8") as f:
        json.dump({str(k): list(v) for k, v in user_cities.items()}, f, ensure_ascii=False)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    city_data = user_cities.get(user_id)
    if city_data:
        city_name, _ = city_data
        await update.message.reply_text(
            f"Текущий город: {city_name}\n"
            "Введите название товара или смените город командой /gorod"
        )
        return WAITING_PRODUCT
    await update.message.reply_text(
        "Введите название города (например: Кемерово, Москва, Новосибирск):"
    )
    return WAITING_CITY


async def cmd_city(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Введите новый город:")
    return WAITING_CITY


async def handle_city(update: Update, context: ContextTypes.DEFAULT_TYPE):
    city_input = update.message.text.strip()
    slug = city_to_slug(city_input)

    if not slug:
        await update.message.reply_text(
            f"Город «{city_input}» не найден.\n"
            "Попробуйте: Москва, Санкт-Петербург, Новосибирск, Кемерово..."
        )
        return WAITING_CITY

    user_id = update.effective_user.id
    user_cities[user_id] = (city_input, slug)
    save_cities()

    await update.message.reply_text(
        f"Город: {city_input}\nТеперь введите название товара:"
    )
    return WAITING_PRODUCT


async def do_search(update: Update, product: str, city_name: str, city_slug: str):
    await update.message.reply_text(
        f"Ищу «{product}» в {city_name}... (10–20 сек)"
    )

    try:
        offers = await search_offers(city_slug, product, city_name)
    except Exception as e:
        logging.error(f"Ошибка поиска: {e}")
        await update.message.reply_text("Ошибка при поиске. Попробуйте позже.")
        return

    if not offers:
        await update.message.reply_text("Совпадений не найдено.")
        return

    # Если есть продукты питания — показываем только их (исключает косметику)
    food_offers = [
        o for o in offers
        if any("продукт" in s.lower() for s in o.get("segments", []))
    ]
    if food_offers:
        offers = food_offers
    else:
        # Нет пищевых — все слова запроса должны быть в названии
        query_words = [w for w in product.lower().split() if len(w) > 3]
        if query_words:
            filtered = [
                o for o in offers
                if all(w[:5] in o["name"].lower() for w in query_words)
            ]
            if filtered:
                offers = filtered

    if not offers:
        await update.message.reply_text("Совпадений не найдено.")
        return

    offers_sorted = sorted(offers, key=lambda x: x["price"])
    total = len(offers_sorted)
    offers_sorted = offers_sorted[:20]
    min_price = offers_sorted[0]["price"]

    lines = [f"«{product}» в {city_name} — {total} предл.:\n"]
    for offer in offers_sorted:
        badge = "🏆 " if offer["price"] == min_price else ""
        price_str = f"{offer['price']:.0f} руб."
        if offer.get("old_price"):
            price_str += f" (было {offer['old_price']:.0f})"
        name = offer["name"][:55] + ("…" if len(offer["name"]) > 55 else "")
        lines.append(f"{badge}{offer['store']}: {price_str}\n   {name}")

    await update.message.reply_text("\n".join(lines))


async def handle_product(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    city_data = user_cities.get(user_id)

    if not city_data:
        await update.message.reply_text(
            "Сначала укажите город командой /start"
        )
        return WAITING_CITY

    city_name, city_slug = city_data
    product = update.message.text.strip()
    await do_search(update, product, city_name, city_slug)
    return WAITING_PRODUCT


async def handle_any_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обрабатывает сообщения вне диалога — если город известен, сразу ищет."""
    user_id = update.effective_user.id
    city_data = user_cities.get(user_id)

    if not city_data:
        await update.message.reply_text(
            "Введите город командой /start"
        )
        return

    city_name, city_slug = city_data
    product = update.message.text.strip()
    await do_search(update, product, city_name, city_slug)


def main():
    if not TELEGRAM_TOKEN:
        raise ValueError("Не задан TELEGRAM_TOKEN в файле .env")

    load_cities()

    app = Application.builder().token(TELEGRAM_TOKEN).build()

    conv = ConversationHandler(
        entry_points=[
            CommandHandler("start", cmd_start),
            CommandHandler("gorod", cmd_city),
        ],
        states={
            WAITING_CITY: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_city)
            ],
            WAITING_PRODUCT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_product)
            ],
        },
        fallbacks=[
            CommandHandler("start", cmd_start),
            CommandHandler("gorod", cmd_city),
        ],
    )

    app.add_handler(conv)
    # Сообщения вне диалога (после перезапуска) — ищем сразу если город известен
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_any_text))

    print("Bot started. Press Ctrl+C to stop.")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
