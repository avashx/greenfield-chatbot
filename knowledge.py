"""Reads the knowledge base.

The LLM gets the full text. The booking rules need exact numbers, so this file
also extracts services and opening hours. Both come from the same file, so
editing the knowledge base updates the answers and the rules together.
"""
import re
from datetime import datetime
from pathlib import Path

KB_PATH = Path(__file__).parent / "starter_data" / "knowledge_base.md"
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def load_text():
    return KB_PATH.read_text(encoding="utf-8")


def parse_services(text):
    """Table rows -> {"Oil change": {"price": 2500, "minutes": 45}, ...}"""
    services = {}
    for line in text.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) == 3 and cells[1].startswith("₹"):
            name, price, duration = cells
            number, unit = duration.split()
            minutes = int(number) * (60 if unit.startswith("hour") else 1)
            services[name] = {"price": int(price[1:].replace(",", "")), "minutes": minutes}
    return services


def parse_hours(text):
    """Hours lines -> {"Monday": (open, close), ..., "Sunday": None}"""
    hours = {}
    pattern = r"- (\w+day)(?:–(\w+day))?: (?:(\S+ [AP]M) – (\S+ [AP]M)|Closed)"
    for first, last, opens, closes in re.findall(pattern, text):
        start, end = DAYS.index(first), DAYS.index(last or first)
        for day in DAYS[start : end + 1]:
            hours[day] = (_to_time(opens), _to_time(closes)) if opens else None
    return hours


def _to_time(text):
    return datetime.strptime(text, "%I:%M %p").time()
