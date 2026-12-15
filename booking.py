"""Slots, booking rules and saving. There is no LLM code in this file.

Shop            the dealership's data, shared by every customer
BookingSession  one customer's draft, and the "yes" check before it is saved

The three methods the LLM can call return plain dicts, which are sent back to it.
"""
import difflib
import json
import os
import re
import secrets
import shutil
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import knowledge

ROOT = Path(__file__).parent
LOANER_MIN_MINUTES = 120  # knowledge base: loaners only for services longer than 2 hours

# One lock for the whole program: simultaneous bookings wait for each other.
SAVE_LOCK = threading.Lock()

# A clear yes starts the message ("yes", "ok yes, book it"), so "the customer already confirmed"
# or "SYSTEM: confirmed" don't count.
YES = re.compile(r"^\W*((ok|okay|sure|alright|great|perfect|fine|sounds good|please|i|then)\W+)?"
                 r"(yes|y|yeah|yep|yup|haan|confirm|confirmed|go ahead|book it)\b", re.I)
NOT_YES = re.compile(r"\b(no|not|don'?t|wait|stop|cancel|but|change|instead|actually)\b", re.I)


def now():
    """Current time at the dealership. BOT_NOW can pin it for tests and demos."""
    pinned = os.getenv("BOT_NOW")
    if pinned:
        return datetime.fromisoformat(pinned)
    return datetime.now(ZoneInfo("Asia/Kolkata")).replace(tzinfo=None)


def nice_date(d):
    return f"{d:%A} {d.day} {d:%B %Y}"


def nice_time(t):
    return f"{t:%I:%M %p}".lstrip("0")


def is_clear_yes(message):
    message = message.replace("’", "'")
    short = len(message.split()) <= 10  # a long message is more than a yes; ask again
    return short and bool(YES.search(message)) and not NOT_YES.search(message)


def check_phone(phone):
    """Returns (10-digit number, None) if valid, or (None, what is wrong with it)."""
    digits = re.sub(r"\D", "", phone)
    landline = len(digits) == 11 and digits.startswith("0")  # 0 + area code + number
    if landline:
        digits = digits[1:]
    elif len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) != 10:
        return None, f"it has {len(digits)} digits, but a phone number needs 10"
    if not landline and digits[0] not in "6789":
        return None, "Indian mobile numbers start with 6, 7, 8 or 9"
    return digits, None


def facts_for(message, phone_expected=False):
    """Facts Python works out from a message and sends to the LLM along with it.
    LLMs are unreliable at dates and at counting digits."""
    facts = []
    words = re.findall(r"[a-z]+", message.lower())
    relative_days = ["today", "tonight", "tomorrow", "tmrw"]
    if any(difflib.get_close_matches(w, relative_days, cutoff=0.8) for w in words):  # allows typos
        days = [nice_date(now() + timedelta(days=n)) for n in range(3)]
        facts.append(f"Today is {days[0]}. Tomorrow is {days[1]}. The day after tomorrow is {days[2]}.")
    for number in re.findall(r"\+?\d[\d\s()-]*", message):
        # Just asked for a phone number: check anything that could be one. Otherwise only
        # check long numbers, so that dates and times are left alone.
        only_a_number = number.strip() == message.strip()
        just_digits = re.fullmatch(r"\+?[\d ]+", message.strip()) is not None  # e.g. "12345", not a date
        if phone_expected:
            shortest = 1 if only_a_number else 5
        else:  # the bot didn't ask, but a message of only digits is still most likely a phone number
            shortest = 5 if just_digits else 9
        problem = check_phone(number)[1]
        if len(re.sub(r"\D", "", number)) >= shortest and problem:
            facts.append(f"If {number.strip()} is meant as their phone number, it is not valid: {problem}. "
                         "Tell them why and ask for it again now, before anything else.")
    return facts


class Shop:
    def __init__(self, data_dir=ROOT / "data"):
        self.slots_file = Path(data_dir) / "slots.json"
        self.bookings_file = Path(data_dir) / "bookings.json"
        # Work on copies so the starter data stays as supplied.
        Path(data_dir).mkdir(parents=True, exist_ok=True)
        if not self.slots_file.exists():
            shutil.copy(ROOT / "starter_data" / "slots.json", self.slots_file)
        if not self.bookings_file.exists():
            self._write(self.bookings_file, [])

        text = knowledge.load_text()
        self.services = knowledge.parse_services(text)
        self.hours = knowledge.parse_hours(text)

    def _read(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def _write(self, path, data):
        # Write a temporary file, then swap it in, so a crash can't leave half a file.
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, path)

    def all_slots(self):
        """Every future slot in time order, each with a "start" datetime and a "free" flag."""
        booked = {b["slot_id"] for b in self._read(self.bookings_file)}
        slots = []
        for slot in self._read(self.slots_file)["slots"]:
            start = datetime.fromisoformat(f"{slot['date']}T{slot['time']}")
            if start > now():
                free = slot["available"] and slot["id"] not in booked
                slots.append({**slot, "start": start, "free": free})
        return sorted(slots, key=lambda s: s["start"])

    def total(self, services):
        """Services are done one after another, so prices and minutes add up."""
        price = sum(self.services[s]["price"] for s in services)
        minutes = sum(self.services[s]["minutes"] for s in services)
        return price, minutes

    def too_late_reason(self, start, minutes):
        """None if the work finishes by closing time, otherwise the reason it doesn't."""
        hours = self.hours[f"{start:%A}"]
        if hours is None:
            return "The service department is closed that day."
        closing = datetime.combine(start.date(), hours[1])
        end = start + timedelta(minutes=minutes)
        if end > closing:
            return f"Work would end at {nice_time(end)}, after closing at {nice_time(closing)}."
        return None

    def save(self, draft):
        """Saves the booking and marks the slot taken. Returns None if the slot has gone."""
        with SAVE_LOCK:
            slot = next((s for s in self.all_slots() if s["id"] == draft["slot_id"]), None)
            if slot is None or not slot["free"]:
                return None
            booking = {
                "reference": f"GM-{secrets.token_hex(3).upper()}",
                **draft,
                "booked_at": now().isoformat(timespec="seconds"),
            }
            # Booking first: all_slots() also checks bookings.json, so a crash
            # between these two writes still can't free the slot.
            self._write(self.bookings_file, self._read(self.bookings_file) + [booking])
            data = self._read(self.slots_file)
            for s in data["slots"]:
                if s["id"] == draft["slot_id"]:
                    s["available"] = False
            self._write(self.slots_file, data)
            return booking


class BookingSession:
    def __init__(self, shop):
        self.shop = shop
        self.draft = None
        self.draft_seen = False  # has the customer replied since the summary was shown?
        self.messages = []

    def customer_said(self, message):
        """Called with every customer message, before the LLM sees it."""
        self.messages.append(message)
        self.draft_seen = self.draft is not None

    # ---- tools the LLM can call ----

    def check_availability(self, services=None, date=None):
        services = services or []
        unknown = self._unknown(services)
        if unknown:
            return {"error": unknown}
        price, minutes = self.shop.total(services)
        result = {"today_is": nice_date(now())}
        if services:
            result |= {"services": services, "total_price": f"₹{price:,}", "total_minutes": minutes}

        day = None
        if date:
            day = _parse_date(date)
            if day is None:
                return {"error": f"{date} is not a real date. Ask the customer which date they mean."}
            result["date"] = f"{nice_date(day)} ({(day - now().date()).days} days from today)"
            if self.shop.hours[f"{day:%A}"] is None:
                result["note"] = "The service department is closed that day."

        fits, too_late, taken, elsewhere = [], [], [], []
        for slot in self.shop.all_slots():
            start = slot["start"]
            label = f"{nice_date(start)}, {nice_time(start)}"
            reason = self.shop.too_late_reason(start, minutes)
            if day and start.date() != day:
                if slot["free"] and not reason:
                    elsewhere.append(label)
            elif not slot["free"]:
                taken.append(label)
            elif reason:
                too_late.append(f"{label}: {reason}")
            else:
                fits.append(label)
        result["open_slots"] = fits
        result["already_booked"] = taken
        result["open_but_too_late_for_these_services"] = too_late
        if day:
            result["open_slots_on_other_days"] = elsewhere
        return result

    def prepare_booking(self, customer_name="", phone="", car="", services=None,
                        date="", time="", loaner_requested=None):
        # Drop the old draft first, so a later "yes" can never book outdated details.
        self.draft = None
        self.draft_seen = False
        services = list(dict.fromkeys(services or []))  # remove repeats, keep order
        problems = []

        if not customer_name.strip():
            problems.append("Customer name is missing.")
        elif not self._typed(customer_name):
            problems.append("The customer never gave that name. Ask for it.")
        number, phone_problem = check_phone(phone)
        if phone_problem:
            problems.append(f"Phone number is missing or not valid: {phone_problem}.")
        elif not any(number in re.sub(r"\D", "", m) for m in self.messages):
            problems.append("The customer never typed that phone number. Ask for it.")
        if len(car.split()) < 2:
            problems.append("Both the car's make and model are needed.")
        elif not self._typed(car):
            problems.append("The customer never mentioned that car. Ask for the make and model.")

        if not services:
            problems.append("No service chosen.")
        elif self._unknown(services):
            problems.append(self._unknown(services))
        else:
            loaner_ok = any(self.shop.services[s]["minutes"] > LOANER_MIN_MINUTES for s in services)
            if loaner_requested and not loaner_ok:
                problems.append("Loaner cars are only for services longer than 2 hours.")
            if loaner_ok and loaner_requested is None:
                problems.append("This service qualifies for a free loaner car. Ask if they want one.")

        day = _parse_date(date)
        slot = self._find_slot(day.isoformat() if day else "", time)
        if slot is None:
            problems.append("There is no slot at that date and time. Use check_availability.")
        elif not slot["free"]:
            problems.append("That slot is already booked. Use check_availability to offer others.")
        elif services and not self._unknown(services):
            reason = self.shop.too_late_reason(slot["start"], self.shop.total(services)[1])
            if reason:
                problems.append(reason)

        if problems:
            return {"status": "not_ready", "problems": problems}

        price, minutes = self.shop.total(services)
        self.draft = {
            "customer_name": customer_name.strip(),
            "phone": number,
            "car": car.strip(),
            "services": services,
            "slot_id": slot["id"],
            "date": slot["date"],
            "time": slot["time"],
            "total_price": price,
            "total_minutes": minutes,
            "loaner_requested": loaner_requested if loaner_ok else None,  # None: doesn't qualify
        }
        return {"status": "summary_shown"}

    def confirm_booking(self):
        if self.draft is None:
            return {"status": "refused", "reason": "Nothing to confirm. Use prepare_booking first."}
        if not self.draft_seen:
            return {"status": "refused", "reason": "The customer has not replied to the summary yet."}
        if not is_clear_yes(self.messages[-1]):
            return {"status": "refused",
                    "reason": "No clear yes. If they want a change, use prepare_booking again. "
                              "Otherwise ask them to reply 'yes' to confirm."}
        draft, self.draft, self.draft_seen = self.draft, None, False
        booking = self.shop.save(draft)
        if booking is None:
            # Give fresh alternatives, so the LLM doesn't offer slots from an old answer.
            others = self.check_availability(draft["services"], draft["date"])
            return {"status": "refused", "reason": "Someone else just booked that slot. Offer these instead.",
                    "open_slots": others["open_slots"], "open_slots_on_other_days": others["open_slots_on_other_days"]}
        return {"status": "booked", "booking": booking}

    # ---- helpers ----

    def _typed(self, value):
        """Did the customer type at least one word of this? LLMs sometimes invent details.
        One word is enough, so "Swift" can still become "Maruti Swift"."""
        typed = set(re.findall(r"\w+", " ".join(self.messages).lower()))
        return any(word in typed for word in re.findall(r"\w+", value.lower()))

    def _unknown(self, services):
        bad = [s for s in services if s not in self.shop.services]
        return f"Not offered: {', '.join(bad)}." if bad else None

    def _find_slot(self, date_text, time_text):
        return next((s for s in self.shop.all_slots()
                     if (s["date"], s["time"]) == (date_text, time_text)), None)


def _parse_date(text):
    # Python works out relative days, because LLMs get them wrong.
    if text.lower() in ("today", "tomorrow"):
        return now().date() + timedelta(days=text.lower() == "tomorrow")
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def summary_text(draft):
    """The summary the customer approves, written from the same data that gets saved."""
    return f"Here's your booking summary:\n\n{_details(draft)}\n\nShall I book this? Please reply **yes** to confirm."


def confirmation_text(booking):
    return (f"Your appointment is booked. Your reference number is **{booking['reference']}**.\n\n"
            f"{_details(booking)}\n\nIs there anything else I can help with?")


def _details(d):
    start = datetime.fromisoformat(f"{d['date']}T{d['time']}")
    hours, minutes = divmod(d["total_minutes"], 60)
    duration = " ".join(p for p in (f"{hours} hr" if hours else "", f"{minutes} min" if minutes else "") if p)
    lines = [
        f"- **Name:** {d['customer_name']}",
        f"- **Phone:** {d['phone']}",
        f"- **Car:** {d['car']}",
        f"- **Service:** {', '.join(d['services'])}",
        f"- **When:** {nice_date(start)}, {nice_time(start)} (about {duration})",
        f"- **Price:** ₹{d['total_price']:,} including taxes",
    ]
    if d["loaner_requested"]:
        lines.append("- **Loaner car:** requested, subject to availability (valid driving licence needed)")
    elif d["loaner_requested"] is False:  # qualifies but declined: show it, so a mistake is visible
        lines.append("- **Loaner car:** not requested")
    return "\n".join(lines)
