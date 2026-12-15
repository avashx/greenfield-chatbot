"""The web server. Run with: python app.py, then open http://localhost:8000

It serves the page in static/ and passes messages to the chatbot in agent.py.
There are no booking rules here.
"""
import os

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agent import Chat
from booking import ROOT, Shop, nice_date, nice_time

MAX_CHATS = 200

app = FastAPI(title="Greenfield Motors")
shop = Shop()
chats = {}  # chat_id -> Chat. Kept in memory, so restarting the server clears them.


class Message(BaseModel):
    chat_id: str = Field(min_length=8, max_length=64)  # random ID made by the browser
    text: str = Field(min_length=1, max_length=1000)


@app.post("/api/chat")
def send_message(message: Message):
    if not os.getenv("GEMINI_API_KEY"):
        raise HTTPException(500, "GEMINI_API_KEY is missing. Copy .env.example to .env and add your key.")
    if message.chat_id not in chats:
        if len(chats) >= MAX_CHATS:
            chats.pop(next(iter(chats)))  # forget the oldest chat
        chats[message.chat_id] = Chat(shop)
    chat = chats[message.chat_id]
    reply = chat.send(message.text)
    # True when this reply is a booking summary, so the page can show a "Yes" button.
    awaiting_yes = chat.session.draft is not None and not chat.session.draft_seen
    return {"reply": reply, "awaiting_yes": awaiting_yes}


@app.get("/api/info")
def info():
    """Services and live slots for the sidebar."""
    return {
        "services": [{"name": name, **details} for name, details in shop.services.items()],
        "slots": [{"day": nice_date(s["start"]), "time": nice_time(s["start"]), "free": s["free"]}
                  for s in shop.all_slots()],
    }


# Must come last: it handles every address not matched above.
app.mount("/", StaticFiles(directory=ROOT / "static", html=True))

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
