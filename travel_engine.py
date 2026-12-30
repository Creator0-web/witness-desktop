"""Local-first travel planning and personal experience history.

All amounts are integer US dollars (not accounting records). Balance is the
user-entered *remaining, unspent* travel cash, not an account connection.
No booking, calendar mutation, scoring or network calls occur here.
"""
from __future__ import annotations

import copy
import json
import math
import os
import shutil
import tempfile
import uuid
from datetime import date, timedelta
from pathlib import Path

TIERS = (
    ("Explorer", 1500, 2500, "Economy flights • modest accommodation • standard admission"),
    ("Elevated", 3000, 5000, "Comfortable flights • upscale accommodation • premium activities"),
    ("Premium", 6000, 10000, "Five-star stays • private transfers • premium event access"),
    ("Elite", 12000, 25000, "Luxury villas • private boat experiences • fine dining"),
    ("Prestige", 30000, 60000, "Exceptional stays • yacht day charters • concierge"),
    ("Sovereign", 75000, 150000, "Private estates • multi-day yacht experiences"),
    ("Executive", 150000, 300000, "Selected private aviation • staffed villas • yacht charters"),
    ("Unrestricted", 300000, None, "Long-range private aviation • superyachts • bespoke itineraries"),
)
# Coordinates and ISO codes are for the World archive, not booking data.
DESTINATIONS = (
    ("miami", "Miami", "United States", "USA", 25.76, -80.19),
    ("monaco", "Monaco", "Monaco", "MCO", 43.74, 7.42),
    ("cannes", "Cannes", "France", "FRA", 43.55, 7.02),
    ("ibiza", "Ibiza", "Spain", "ESP", 38.91, 1.43),
    ("switzerland", "Swiss Alps", "Switzerland", "CHE", 46.57, 8.15),
    ("las-vegas", "Las Vegas", "United States", "USA", 36.17, -115.14),
    ("dubai", "Dubai", "United Arab Emirates", "ARE", 25.20, 55.27),
    ("tokyo", "Tokyo", "Japan", "JPN", 35.68, 139.69),
)
TASKS = (("research", "Choose itinerary"), ("flights", "Book transport"),
         ("stay", "Book accommodation"), ("tickets", "Book required event tickets"))
MEDIA_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic", ".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm"}


def _date(value):
    return date.fromisoformat(str(value))


def _amount(value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("Use a non-negative whole-dollar amount.")
    return value


def _level(value):
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 8:
        raise ValueError("Travel level must be 1–8.")
    return value


def _fresh():
    return {"version": 1, "balance": None, "weekly": None, "trips": [], "dismissed": []}


def catalog():
    return [dict(zip(("id", "name", "country", "iso", "lat", "lon"), x)) for x in DESTINATIONS]


def money(n):
    return "Not set" if n is None else f"${n:,}"


def destination(name, country, iso, lat, lon):
    name, country, iso = name.strip(), country.strip(), iso.strip().upper()
    if not name or not country or len(iso) != 3 or not iso.isalpha():
        raise ValueError("Enter a destination, country and three-letter ISO country code.")
    lat, lon = float(lat), float(lon)
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError("Enter valid latitude and longitude.")
    return {"id": f"{iso}:{name.casefold()}", "name": name, "country": country,
            "iso": iso, "lat": lat, "lon": lon}


def _normalized_destination(d):
    out = destination(d["name"], d["country"], d["iso"], d["lat"], d["lon"])
    for item in catalog():
        if item["iso"] == out["iso"] and item["name"].casefold() == out["name"].casefold():
            return item
    return out


class TravelStore:
    def __init__(self, root):
        self.root = Path(root)
        self.path = self.root / "travel.json"
        self.data = _fresh()
        # Never silently start with empty data after a corrupt/unsupported file.
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
            if self.data.get("version") != 1 or not isinstance(self.data.get("trips"), list):
                raise ValueError("Unsupported or invalid travel archive. Restore a backup before editing.")

    def _save(self, new):
        self.root.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".travel-", suffix=".tmp", dir=self.root)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(new, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        self.data = new

    def _change(self, action):
        new = copy.deepcopy(self.data)
        result = action(new)
        self._save(new)
        return copy.deepcopy(result)

    def trips(self, *statuses):
        return copy.deepcopy([t for t in self.data["trips"] if not statuses or t["status"] in statuses])

    @staticmethod
    def _find(data, trip_id):
        for t in data["trips"]:
            if t["id"] == trip_id:
                return t
        raise ValueError("Trip not found.")

    def get(self, trip_id):
        return copy.deepcopy(self._find(self.data, trip_id))

    def set_fund(self, balance, weekly):
        balance, weekly = _amount(balance), _amount(weekly)
        self._change(lambda d: d.update(balance=balance, weekly=weekly))

    def available(self, excluding=None):
        if self.data["balance"] is None:
            return None
        reserved = sum(max(0, t["budget"] - t["paid"])
                       for t in self.trips("confirmed") if t["id"] != excluding)
        return max(0, self.data["balance"] - reserved)

    def dismiss(self, dest_id, tier):
        key = [str(dest_id), _level(tier)]
        def update(d):
            if key not in d["dismissed"]:
                d["dismissed"].append(key)
        self._change(update)

    def reset_dismissed(self):
        self._change(lambda d: d.update(dismissed=[]))

    def plan(self, dest, tier, current_level, start, end, budget, tasks, funding_due,
             title="", source="", today=None, auto_archive=True):
        today = today or date.today()
        tier, current_level = _level(tier), _level(current_level)
        if tier > current_level:
            raise ValueError("This experience is locked at your current Witness level.")
        start, end, fund = _date(start), _date(end), _date(funding_due)
        if start < today or end < start or not today <= fund <= start:
            raise ValueError("Trip and funding dates must be in order and not in the past.")
        budget = _amount(budget)
        if budget == 0:
            raise ValueError("Enter a positive full-trip budget.")
        dest = _normalized_destination(dest)
        steps = []
        for key, label in TASKS:
            due = tasks.get(key)
            if due is None:
                if key == "research":
                    raise ValueError("An itinerary planning deadline is required.")
                continue
            due = _date(due)
            if not today <= due <= start:
                raise ValueError(f"{label} deadline must be between today and departure.")
            steps.append({"key": key, "label": label, "due": due.isoformat(), "done": False})
        if len(steps) < 2:
            raise ValueError("Choose at least one actual booking requirement.")
        t = {"id": uuid.uuid4().hex, "destination": dest, "title": title.strip() or dest["name"],
             "tier": tier, "start": start.isoformat(), "end": end.isoformat(), "budget": budget,
             "paid": 0, "tasks": steps, "funding_due": fund.isoformat(), "source": source.strip(),
             "status": "planning", "auto_archive": bool(auto_archive), "journal": "", "media": []}
        return self._change(lambda d: (d["trips"].append(t), t)[1])

    def reschedule(self, trip_id, start, end, budget, funding_due, deadlines, auto_archive, today=None):
        today = today or date.today()
        start, end, fund = _date(start), _date(end), _date(funding_due)
        budget = _amount(budget)
        if not today <= start <= end or not today <= fund <= start or budget == 0:
            raise ValueError("Enter valid future trip and funding dates and a positive budget.")
        def edit(d):
            t = self._find(d, trip_id)
            if t["status"] != "planning":
                raise ValueError("Only active plans can be rescheduled.")
            for step in t["tasks"]:
                if step["done"]:
                    if _date(step["due"]) > start:
                        raise ValueError("Departure cannot precede a completed booking milestone.")
                    continue
                due = _date(deadlines[step["key"]])
                if not today <= due <= start:
                    raise ValueError("Incomplete deadlines must be between today and departure.")
                step["due"] = due.isoformat()
            t.update(start=start.isoformat(), end=end.isoformat(), budget=budget,
                     funding_due=fund.isoformat(), auto_archive=bool(auto_archive))
        self._change(edit)

    def set_task(self, trip_id, key, done):
        def edit(d):
            t = self._find(d, trip_id)
            if t["status"] != "planning":
                raise ValueError("Only active plans can be edited.")
            for step in t["tasks"]:
                if step["key"] == key:
                    step["done"] = bool(done)
                    return
            raise ValueError("Unknown booking milestone.")
        self._change(edit)

    def set_paid(self, trip_id, paid):
        paid = _amount(paid)
        def edit(d):
            t = self._find(d, trip_id)
            if t["status"] not in ("planning", "confirmed"):
                raise ValueError("Only active trips can be edited.")
            t["paid"] = paid
        self._change(edit)

    def readiness(self, trip_id, today=None):
        t = self.get(trip_id)
        today = today or date.today()
        available = self.available(excluding=trip_id)
        remaining = max(0, t["budget"] - t["paid"])
        gap = None if available is None else max(0, remaining - available)
        weeks = max(0, (_date(t["funding_due"]) - today).days / 7)
        return {"remaining": remaining, "available": available, "gap": gap,
                "weekly_needed": None if gap is None or weeks == 0 else math.ceil(gap / weeks),
                "fully_funded": gap == 0, "all_booked": all(s["done"] for s in t["tasks"])}

    def expire(self, today=None):
        today = today or date.today()
        expired = []
        for t in self.trips("planning"):
            missed = any(not s["done"] and _date(s["due"]) < today for s in t["tasks"])
            # Unknown balance is not evidence of a missed funding goal.
            ready = self.readiness(t["id"], today)
            missed |= _date(t["funding_due"]) < today and ready["gap"] is not None and ready["gap"] > 0
            # Never silently archive an itinerary with recorded spend or actual bookings.
            has_booking = any(s["done"] and s["key"] != "research" for s in t["tasks"])
            if missed and t["auto_archive"] and not t["paid"] and not has_booking:
                expired.append(t["id"])
        if expired:
            def update(d):
                for tid in expired:
                    t = self._find(d, tid)
                    t.update(status="archived", archive_reason="Missed planning deadline")
            self._change(update)
        return expired

    def archive(self, trip_id):
        def edit(d):
            t = self._find(d, trip_id)
            if t["status"] not in ("planning", "confirmed"):
                raise ValueError("Only active trips can be archived.")
            t.update(status="archived", archive_reason="User declined/cancelled")
        self._change(edit)

    def confirm(self, trip_id, current_level, today=None):
        t = self.get(trip_id)
        today = today or date.today()
        if t["status"] != "planning" or _date(t["end"]) < today:
            raise ValueError("Only active, non-past plans can be confirmed.")
        if t["tier"] > _level(current_level):
            raise ValueError("This tier is not currently unlocked.")
        if any(other["id"] != t["id"] and other["start"] <= t["end"] and other["end"] >= t["start"]
               for other in self.trips("confirmed")):
            raise ValueError("Dates overlap an already confirmed trip.")
        ready = self.readiness(trip_id, today)
        if not ready["all_booked"] or not ready["fully_funded"]:
            raise ValueError("Complete the booking checklist and verify available travel funds first.")
        self._change(lambda d: self._find(d, trip_id).update(status="confirmed"))

    def complete(self, trip_id, actual_cost, journal, level_snapshot, today=None):
        t = self.get(trip_id)
        if t["status"] != "confirmed" or _date(t["end"]) > (today or date.today()):
            raise ValueError("Only confirmed trips that have ended can be completed.")
        actual_cost = _amount(actual_cost)
        self._change(lambda d: self._find(d, trip_id).update(
            status="completed", actual_cost=actual_cost, journal=journal.strip(),
            level_snapshot=copy.deepcopy(level_snapshot)))

    def record_past(self, dest, tier, start, end, actual_cost, journal, today=None):
        start, end = _date(start), _date(end)
        if end < start or end > (today or date.today()):
            raise ValueError("Past travel dates must be in order and not in the future.")
        dest = _normalized_destination(dest)
        actual_cost = _amount(actual_cost)
        t = {"id": uuid.uuid4().hex, "destination": dest, "title": dest["name"],
             "tier": _level(tier), "start": start.isoformat(), "end": end.isoformat(),
             "status": "completed", "actual_cost": actual_cost, "journal": journal.strip(),
             "media": [], "level_snapshot": {}, "historical": True}
        return self._change(lambda d: (d["trips"].append(t), t)[1])

    def add_media(self, trip_id, sources):
        t = self.get(trip_id)
        if t["status"] != "completed":
            raise ValueError("Media belongs to completed experiences.")
        folder = self.root / "travel_media" / trip_id
        folder.mkdir(parents=True, exist_ok=True)
        copied = []
        try:
            for raw in sources:
                src = Path(raw)
                if not src.is_file() or src.suffix.lower() not in MEDIA_EXT:
                    raise ValueError(f"Unsupported media: {src.name}")
                target = folder / (uuid.uuid4().hex + src.suffix.lower())
                copied.append((target, {"path": target.relative_to(self.root).as_posix(), "name": src.name}))
                shutil.copy2(src, target)
            self._change(lambda d: self._find(d, trip_id)["media"].extend(m for _, m in copied))
        except Exception:
            for p, _ in copied:
                p.unlink(missing_ok=True)
            raise

    def media_path(self, item):
        target = (self.root / item["path"]).resolve()
        if (self.root / "travel_media").resolve() not in target.parents:
            raise ValueError("Invalid travel media path.")
        return target


def calendar_event(trip):
    """RFC 5545 all-day calendar event for a confirmed trip only."""
    from datetime import datetime, timezone
    if trip["status"] != "confirmed":
        raise ValueError("Only confirmed trips may be exported.")
    def escape(s):
        return str(s).replace("\\","\\\\").replace("\r\n","\\n").replace("\n","\\n").replace("\r","\\n").replace(";","\\;").replace(",","\\,")
    lines = ["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//WITNESS//Travel//EN",
             "CALSCALE:GREGORIAN","BEGIN:VEVENT", "UID:"+trip["id"]+"@witness.local",
             "DTSTAMP:"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
             "DTSTART;VALUE=DATE:"+_date(trip["start"]).strftime("%Y%m%d"),
             "DTEND;VALUE=DATE:"+(_date(trip["end"])+timedelta(days=1)).strftime("%Y%m%d"),
             "SUMMARY:"+escape(trip["title"]), "LOCATION:"+escape(trip["destination"]["name"]+", "+trip["destination"]["country"]),
             "STATUS:CONFIRMED","END:VEVENT","END:VCALENDAR"]
    def fold(line):
        out=[]; current=""
        for ch in line:
            if len((current+ch).encode("utf-8"))>75:
                out.append(current); current=" "
            current+=ch
        return "\r\n".join(out+[current])
    return "\r\n".join(map(fold,lines))+"\r\n"
