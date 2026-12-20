# Shashka server (Render)

Start command (Render dashboard):

    uvicorn main:app --host 0.0.0.0 --port $PORT

Environment variables:
- BOT_TOKEN: Telegram bot token (required; never commit it)
- SHASHKA_DB (optional): SQLite file path
