"""The only new top-level Witness page. All planning stays here until confirmed."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from PySide6.QtCore import QDate, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox,
    QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QScrollArea, QSpinBox, QTextEdit, QVBoxLayout, QWidget, QLayout,
)

import game_engine
import profile_runtime
from travel_engine import TravelStore, TIERS, TASKS, catalog, money, destination
from .travel_globe import TravelGlobe
from .widgets import card
from . import theme


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w:
            w.hide()
            w.deleteLater()
        elif item.layout():
            clear_layout(item.layout())
            item.layout().deleteLater()


def label(text, name=None):
    w = QLabel(str(text))
    w.setTextFormat(Qt.TextFormat.PlainText)
    if name: w.setObjectName(name)
    w.setWordWrap(True)
    return w


def button(text, callback, primary=False):
    b = QPushButton(text)
    if primary: b.setObjectName("Primary")
    b.clicked.connect(lambda _=False: callback())
    return b


def gate_button(b, allowed):
    if not allowed:
        b.setObjectName("")
    b.setEnabled(allowed)


def checkbox_style(w):
    t=theme.current_tokens()
    w.setStyleSheet(f"QCheckBox {{background:transparent;spacing:9px;}} QCheckBox::indicator {{width:15px;height:15px;border:1px solid {t['border_strong']};border-radius:3px;background:{t['input']};}} QCheckBox::indicator:checked {{background:{theme.GREEN};border-color:{theme.GREEN};}}")


def box(parent_layout, strong=False):
    w = card(strong)
    l = QVBoxLayout(w); l.setContentsMargins(15, 12, 15, 14); l.setSpacing(8)
    parent_layout.addWidget(w)
    return l


def dollars(value=0):
    w = QSpinBox(); w.setRange(0, 100_000_000); w.setPrefix("$"); w.setValue(value); w.setGroupSeparatorShown(True)
    return w


def date_field(value):
    w = QDateEdit(QDate(value.year, value.month, value.day))
    w.setDisplayFormat("MMM d, yyyy"); w.setCalendarPopup(True)
    return w


def get_date(w):
    q = w.date()
    return date(q.year(), q.month(), q.day()).isoformat()


def dialog(parent, title):
    d = QDialog(parent); d.setWindowTitle(title); d.setMinimumWidth(480)
    l = QVBoxLayout(d); form = QFormLayout(); l.addLayout(form)
    controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    controls.accepted.connect(d.accept); controls.rejected.connect(d.reject); l.addWidget(controls)
    return d, form


class TravelPage(QScrollArea):
    deadline_count_changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget(); self.setWidget(body)
        outer = QVBoxLayout(body); outer.setContentsMargins(20,18,20,22); outer.setSpacing(12)
        outer.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        h = QHBoxLayout(); h.addWidget(label("TRAVEL", "PageTitle"))
        self.level_label = label("","Muted"); self.level_label.setWordWrap(False); h.addWidget(self.level_label); h.addStretch()
        outer.addLayout(h)
        tabs = QHBoxLayout(); self.group = QButtonGroup(self); self.group.setExclusive(True)
        self.tabs = {}
        for key, name in (("world","WORLD"),("explore","EXPLORE"),("trips","MY TRIPS"),("agent","AGENT")):
            b = QPushButton(name); b.setObjectName("Tab"); b.setCheckable(True)
            self.group.addButton(b); tabs.addWidget(b)
            b.clicked.connect(lambda _, k=key: self.switch(k)); self.tabs[key] = b
        tabs.addStretch(); outer.addLayout(tabs)
        self.content = QVBoxLayout(); self.content.setSpacing(12); outer.addLayout(self.content); outer.addStretch(1)
        self.mode = "world"; self.tabs[self.mode].setChecked(True)
        self.store = None; self.store_error = ""; self.level = 1; self.rating = {}
        self.tier = 1; self.destination_id = ""; self._signature = None

    def switch(self, mode):
        self.mode = mode; self.tabs[mode].setChecked(True); self.refresh()

    def _load(self):
        if self.store is None and not self.store_error:
            try: self.store = TravelStore(profile_runtime.data_dir())
            except Exception as e: self.store_error = str(e)
        return self.store is not None

    def _current_level(self):
        self.rating = game_engine.level_status()
        self.level = int(self.rating["current_level"])
        self.level_label.setText(f"LEVEL {self.level} · {self.rating.get('name','').upper()}   •   {self.rating.get('rating',0):,} rating")

    def live_refresh(self):
        # Do not rebuild the globe or reset active controls on shell's 2s timer.
        old = self._signature
        self._current_level()
        if old != (self.level, date.today()) or self.store is None: self.refresh()

    def refresh(self):
        self._current_level()
        self._signature = (self.level, date.today())
        clear_layout(self.content)
        if not self._load():
            self.content.addWidget(label("Travel archive could not be opened. Your files have not been changed. " + self.store_error, "Red"))
            return
        try: self.store.expire()
        except Exception as e:
            self.content.addWidget(label("Unable to check deadlines: " + str(e), "Red"))
        getattr(self, "_show_"+self.mode)()
        self.deadline_count_changed.emit(self.pending_deadline_count())

    def pending_deadline_count(self):
        """Lightweight in-app badge, no network or notifications after archive."""
        if not self._load(): return 0
        try:
            today=date.today()
            limit=today+timedelta(days=7)
            self.store.expire(today)
            count=0
            for t in self.store.trips("planning"):
                count+=sum(not s["done"] and date.fromisoformat(s["due"])<=limit for s in t["tasks"])
                if date.fromisoformat(t["funding_due"])<=limit and not self.store.readiness(t["id"],today)["fully_funded"]:
                    count+=1
            return count
        except Exception:
            return 0

    def _act(self, fn):
        try: fn()
        except Exception as e:
            QMessageBox.warning(self, "Witness Travel", str(e))
        self.refresh()

    def _metrics(self):
        l = box(self.content); h = QHBoxLayout(); l.addLayout(h)
        for title, value in (
            ("TRAVEL CASH", money(self.store.data["balance"])),
            ("AVAILABLE AFTER RESERVATIONS", money(self.store.available())),
            ("CONFIRMED", str(len(self.store.trips("confirmed")))),
        ):
            col = QVBoxLayout(); col.addWidget(label(title,"Eyebrow")); col.addWidget(label(value,"LargeScore")); h.addLayout(col,1)
        h.addWidget(button("UPDATE FUND", self._fund))
        l.addWidget(label("Manual balance · cash remaining after payments; confirmed unpaid costs are reserved.", "Muted"))

    def _fund(self):
        d, f = dialog(self, "Travel fund")
        f.addRow(label("Enter only cash set aside for travel, after essential expenses and money already spent.", "Muted"))
        balance = dollars(self.store.data["balance"] or 0); weekly = dollars(self.store.data["weekly"] or 0)
        f.addRow("Remaining travel cash",balance); f.addRow("Planned weekly contribution",weekly)
        if d.exec(): self._act(lambda: self.store.set_fund(balance.value(),weekly.value()))

    def _all_destinations(self):
        items = {d["id"]:d for d in catalog()}
        for t in self.store.trips():
            d = t["destination"]; items[d["id"]] = d
        return items

    def _show_world(self):
        completed = self.store.trips("completed"); confirmed = self.store.trips("confirmed")
        items = self._all_destinations()
        head = box(self.content); h = QHBoxLayout(); head.addLayout(h)
        for title, value in (("COUNTRIES VISITED",len({t["destination"]["iso"] for t in completed})),
                             ("COMPLETED EXPERIENCES",len(completed)),
                             ("HIGHEST COMPLETED TIER",max((t["tier"] for t in completed), default=0))):
            col = QVBoxLayout(); col.addWidget(label(title,"Eyebrow")); col.addWidget(label(value,"LargeScore")); h.addLayout(col,1)
        h.addWidget(button("RECORD PAST TRIP",lambda: self._plan_dialog(past=True)))
        split = QHBoxLayout(); self.content.addLayout(split,1)
        left = card(True); ll = QVBoxLayout(left); ll.setContentsMargins(12,12,12,12)
        ll.addWidget(label("WORLD MAP","SectionTitle"))
        globe = TravelGlobe(); ll.addWidget(globe,1)
        markers = []
        for key,d in items.items():
            markers.append(dict(d, completed=max((t["tier"] for t in completed if t["destination"]["id"]==key), default=0),
                                confirmed=any(t["destination"]["id"]==key for t in confirmed)))
        globe.set_data(markers,{t["destination"]["iso"] for t in completed})
        ll.addWidget(label("Drag to rotate · scroll to zoom · click a marker. Green: completed · gold: confirmed.", "Muted"))
        ll.addWidget(label("Natural Earth · simplified boundaries; small countries shown by destination markers.", "Muted"))
        split.addWidget(left, 3)
        right = card(); rl = QVBoxLayout(right); rl.setContentsMargins(14,14,14,14)
        rl.addWidget(label("DESTINATION ARCHIVE","SectionTitle"))
        combo = QComboBox()
        for key,d in sorted(items.items(), key=lambda x:(x[1]["country"],x[1]["name"])):
            combo.addItem(f"{d['name']} · {d['country']}",key)
        if self.destination_id not in items:
            self.destination_id = completed[0]["destination"]["id"] if completed else "miami"
        combo.setCurrentIndex(combo.findData(self.destination_id)); rl.addWidget(combo)
        details = QVBoxLayout(); rl.addLayout(details); rl.addStretch(1)
        def show_dest(index):
            key=combo.currentData()
            if not key: return
            self.destination_id=key; globe.focus(items[key])
            clear_layout(details)
            visits=[t for t in completed if t["destination"]["id"]==key]
            details.addWidget(label(items[key]["name"].upper(),"PageTitle"))
            details.addWidget(label(f"{len(visits)} recorded visits · {len({t['tier'] for t in visits})}/8 tiers completed","Muted"))
            if len(visits)>1: details.addWidget(button("COMPARE VISITS",lambda:self._compare(visits)))
            tier_combo=QComboBox()
            for n in range(1,9):
                count=sum(t["tier"]==n for t in visits)
                status=f"{count} completed" if count else "Available" if n<=self.level else "Locked"
                tier_combo.addItem(f"Level {n} · {TIERS[n-1][0]} · {status}",n)
            tier_combo.setCurrentIndex(max((t["tier"] for t in visits),default=1)-1)
            details.addWidget(tier_combo)
            records=QVBoxLayout(); details.addLayout(records)
            def visit_view():
                clear_layout(records); n=tier_combo.currentData()
                records.addWidget(label(TIERS[n-1][3],"Secondary"))
                matches=sorted((t for t in visits if t["tier"]==n),key=lambda t:t["start"],reverse=True)
                if not matches: records.addWidget(label("No completed visits at this tier yet.","Muted"))
                for t in matches:
                    r=box(records); r.addWidget(label(f"{t['start']} – {t['end']}","SectionTitle"))
                    r.addWidget(label(f"{money(t['actual_cost'])} · {len(t['media'])} media files" + (" · historical entry" if t.get("historical") else ""),"Muted"))
                    r.addWidget(button("OPEN EXPERIENCE",lambda tr=t:self._experience(tr)))
            tier_combo.currentIndexChanged.connect(lambda _:visit_view()); visit_view()
        combo.currentIndexChanged.connect(show_dest)
        globe.selected.connect(lambda k:combo.setCurrentIndex(combo.findData(k)))
        split.addWidget(right,2); show_dest(combo.currentIndex())

    def _show_explore(self):
        self._metrics()
        row=QHBoxLayout(); self.content.addLayout(row)
        row.addWidget(label("EXPERIENCE TIER","SectionTitle")); choose=QComboBox()
        for n,v in enumerate(TIERS,1):
            choose.addItem(f"Level {n} · {v[0]}"+(" · Locked" if n>self.level else ""),n)
        choose.setCurrentIndex(self.tier-1); row.addWidget(choose); row.addStretch()
        row.addWidget(button("CUSTOM TRIP",lambda:self._plan_dialog()))
        row.addWidget(button("SHOW PASSED",lambda:self._act(self.store.reset_dismissed)))
        choose.currentIndexChanged.connect(lambda _:self._select_tier(choose.currentData()))
        v=TIERS[self.tier-1]; l=box(self.content,True)
        upper=money(v[2]) if v[2] else "+"
        l.addWidget(label(f"LEVEL {self.tier} · {v[0].upper()}","LargeScore"))
        l.addWidget(label(v[3]))
        l.addWidget(label(f"Illustrative tier range: {money(v[1])} – {upper} · not live quotes. Dates and prices must be researched and entered before planning.","Muted"))
        grid=QGridLayout(); self.content.addLayout(grid)
        options=[d for d in catalog() if [d["id"],self.tier] not in self.store.data["dismissed"]]
        for i,d in enumerate(options):
            widget=card(); c=QVBoxLayout(widget); c.setContentsMargins(14,12,14,12)
            c.addWidget(label(d["country"].upper(),"Eyebrow")); c.addWidget(label(d["name"],"LargeScore"))
            c.addWidget(label("Unlocked for planning" if self.tier<=self.level else f"Requires Witness level {self.tier}","Green" if self.tier<=self.level else "Muted"))
            h=QHBoxLayout(); c.addLayout(h)
            h.addWidget(button("PASS",lambda dest=d:self._act(lambda:self.store.dismiss(dest["id"],self.tier))))
            b=button("START PLANNING",lambda dest=d:self._plan_dialog(dest),True)
            gate_button(b,self.tier<=self.level); h.addWidget(b)
            grid.addWidget(widget,i//2,i%2)
        if not options: self.content.addWidget(label("No suggestions left at this tier. Show passed to reconsider them.","Muted"))

    def _select_tier(self,n):
        if n: self.tier=n; self.refresh()

    def _plan_dialog(self,dest=None,past=False):
        d,f=dialog(self,"Record past experience" if past else "Plan trip")
        known=QComboBox(); known.addItem("Custom destination",None)
        for item in self._all_destinations().values(): known.addItem(f"{item['name']} · {item['country']}",item)
        name=QLineEdit(); country=QLineEdit(); iso=QLineEdit(); iso.setMaxLength(3)
        lat=QDoubleSpinBox(); lat.setRange(-90,90); lat.setDecimals(4)
        lon=QDoubleSpinBox(); lon.setRange(-180,180); lon.setDecimals(4)
        f.addRow("Destination",known); f.addRow("City / region",name); f.addRow("Country",country)
        f.addRow("ISO country code",iso); f.addRow("Latitude",lat); f.addRow("Longitude",lon)
        def populate():
            item=known.currentData()
            for w in (name,country,iso,lat,lon): w.setEnabled(item is None)
            if item: name.setText(item["name"]); country.setText(item["country"]); iso.setText(item["iso"]); lat.setValue(item["lat"]); lon.setValue(item["lon"])
        known.currentIndexChanged.connect(lambda _:populate())
        if dest:
            for i in range(known.count()):
                if known.itemData(i) and known.itemData(i)["id"]==dest["id"]: known.setCurrentIndex(i); break
        else: known.setCurrentIndex(0)
        populate()
        tier=QComboBox()
        for n in range(1,(8 if past else self.level)+1):
            tier.addItem(f"Level {n} · {TIERS[n-1][0]}",n)
        tier.setCurrentIndex(min(self.tier,tier.count())-1)
        f.addRow("Experience tier",tier)
        today=date.today(); first=today-timedelta(days=7) if past else today+timedelta(days=60)
        start=date_field(first); end=date_field(first+timedelta(days=4))
        budget=dollars(0)
        f.addRow("Departure",start); f.addRow("Return",end); f.addRow("Actual cost" if past else "Full trip budget",budget)
        journal=QTextEdit(); journal.setMaximumHeight(75)
        steps={}; enabled={}
        if past: f.addRow("Reflection",journal)
        else:
            title=QLineEdit(); source=QLineEdit(); source.setPlaceholderText("Official event / booking source URL (optional)")
            f.addRow("Trip title (optional)",title); f.addRow("Source",source)
            f.addRow(label("Suggested planning dates only. Enter verified ticket sales/deadline dates from the organizer.", "Muted"))
            for n,(key,text) in enumerate(TASKS):
                w=QWidget(); h=QHBoxLayout(w); h.setContentsMargins(0,0,0,0)
                enabled[key]=QCheckBox("Required"); enabled[key].setChecked(key!="tickets"); enabled[key].setEnabled(key!="research")
                steps[key]=date_field(first-timedelta(days=45 if key=="research" else 30))
                h.addWidget(enabled[key]); h.addWidget(steps[key]); f.addRow(text,w)
            funding=date_field(first-timedelta(days=30)); f.addRow("Funding deadline",funding)
            auto=QCheckBox("Archive if a deadline is missed and nothing is booked"); auto.setChecked(True); f.addRow(auto)
        if not d.exec(): return
        try:
            dest=known.currentData() or destination(name.text(),country.text(),iso.text(),lat.value(),lon.value())
            if past:
                tr=self.store.record_past(dest,tier.currentData(),get_date(start),get_date(end),budget.value(),journal.toPlainText())
                self.destination_id=tr["destination"]["id"]; self.switch("world")
            else:
                self.store.plan(dest,tier.currentData(),self.level,get_date(start),get_date(end),budget.value(),
                                {k:get_date(w) if enabled[k].isChecked() else None for k,w in steps.items()},
                                get_date(funding),title.text(),source.text(),auto_archive=auto.isChecked())
                self.switch("trips")
        except Exception as e: QMessageBox.warning(self,"Witness Travel",str(e))

    def _show_trips(self):
        self._metrics()
        planning=self.store.trips("planning"); confirmed=self.store.trips("confirmed")
        for heading,entries in (("CONFIRMED TRIPS",confirmed),("ACTIVE PLANS",planning)):
            self.content.addWidget(label(heading,"SectionTitle"))
            if not entries: self.content.addWidget(label("No trips here yet.","Muted"))
            for t in sorted(entries,key=lambda t:t["start"]):
                self._trip_card(t)
        archived=self.store.trips("archived")
        if archived:
            l=box(self.content); l.addWidget(label("ARCHIVED · reminders off","SectionTitle"))
            for t in archived: l.addWidget(label(f"{t['title']} · {t['start']} · {t.get('archive_reason','Archived')}","Muted"))

    def _trip_card(self,t):
        l=box(self.content,True); tid=t["id"]
        l.addWidget(label(f"{t['title']}  ·  LEVEL {t['tier']}","LargeScore"))
        l.addWidget(label(f"{t['start']} – {t['end']}  ·  {t['status'].upper()}","Muted"))
        r=self.store.readiness(tid)
        l.addWidget(label(f"Budget {money(t['budget'])}  ·  Paid {money(t['paid'])}  ·  Remaining {money(r['remaining'])}  ·  Funding gap {money(r['gap'])}"))
        if t["source"]: l.addWidget(label("Source: "+t["source"],"Muted"))
        if t["status"]=="planning":
            for s in t["tasks"]:
                check=QCheckBox(f"{s['label']}  ·  {s['due']}"); checkbox_style(check); check.setChecked(s["done"])
                if not s["done"] and date.fromisoformat(s["due"])<date.today(): check.setObjectName("Overdue")
                check.toggled.connect(lambda done,key=s["key"]:self._act(lambda:self.store.set_task(tid,key,done)))
                l.addWidget(check)
            l.addWidget(label(f"Funding deadline: {t['funding_due']}  ·  Needed per week: {money(r['weekly_needed'])}","Green" if r["fully_funded"] else "Secondary"))
            if r["weekly_needed"] is not None and self.store.data["weekly"] is not None:
                planned=self.store.data["weekly"]
                l.addWidget(label(f"Planned contribution: {money(planned)}/week · "+("on track at this rate" if planned>=r["weekly_needed"] else "below required rate"),"Muted"))
        row=QHBoxLayout(); l.addLayout(row)
        row.addWidget(button("UPDATE PAID",lambda:self._paid(t)))
        row.addWidget(button("ARCHIVE",lambda:self._archive(t)))
        if t["status"]=="planning":
            row.addWidget(button("EDIT DEADLINES", lambda:self._reschedule(t)))
            b=button("CONFIRM BOOKINGS",lambda:self._act(lambda:self.store.confirm(tid,self.level)),True)
            gate_button(b,r["all_booked"] and r["fully_funded"] and t["tier"]<=self.level)
            b.setToolTip("Complete required bookings, have sufficient available cash, and meet the current level requirement.")
            row.addWidget(b)
        else:
            row.addWidget(button("EXPORT CALENDAR EVENT",lambda:self._export(t)))
            b=button("COMPLETE EXPERIENCE",lambda:self._complete(t),True)
            gate_button(b,date.fromisoformat(t["end"])<=date.today()); row.addWidget(b)
        row.addStretch()

    def _reschedule(self,t):
        d,f=dialog(self,"Adjust trip plan")
        start=date_field(date.fromisoformat(t["start"])); end=date_field(date.fromisoformat(t["end"]))
        due=date_field(date.fromisoformat(t["funding_due"])); budget=dollars(t["budget"])
        f.addRow("Departure",start); f.addRow("Return",end); f.addRow("Funding due",due); f.addRow("Full trip budget",budget)
        dates={}
        for step in t["tasks"]:
            w=date_field(date.fromisoformat(step["due"])); w.setEnabled(not step["done"])
            dates[step["key"]]=w
            f.addRow(step["label"],w)
        auto=QCheckBox("Archive missed unbooked plans"); auto.setChecked(t["auto_archive"]); f.addRow(auto)
        if d.exec():
            self._act(lambda:self.store.reschedule(t["id"],get_date(start),get_date(end),budget.value(),get_date(due),
                            {k:get_date(w) for k,w in dates.items()},auto.isChecked()))

    def _paid(self,t):
        d,f=dialog(self,"Record actual payments"); w=dollars(t["paid"])
        f.addRow("Total paid so far",w); f.addRow(label("Update your remaining travel cash separately if your balance has changed.","Muted"))
        if d.exec(): self._act(lambda:self.store.set_paid(t["id"],w.value()))

    def _archive(self,t):
        if QMessageBox.question(self,"Archive trip","Stop reminders for this trip? This does not cancel existing reservations or refund payments.")==QMessageBox.StandardButton.Yes:
            self._act(lambda:self.store.archive(t["id"]))

    def _complete(self,t):
        d,f=dialog(self,"Complete experience"); cost=dollars(t["paid"]); journal=QTextEdit()
        f.addRow("Final trip cost",cost); f.addRow("Personal reflection",journal)
        if d.exec():
            try:
                self.store.complete(t["id"],cost.value(),journal.toPlainText(),
                                    {k:self.rating.get(k) for k in ("current_level","name","rating")})
                self.destination_id=t["destination"]["id"]; self.switch("world")
                self._experience(self.store.get(t["id"]))
            except Exception as e: QMessageBox.warning(self,"Witness Travel",str(e))

    def _compare(self,visits):
        d=QDialog(self); d.setWindowTitle("Compare destination experiences"); d.resize(880,570)
        main=QHBoxLayout(d)
        entries=sorted(visits,key=lambda t:(t["tier"],t["start"]))
        for index in (0,len(entries)-1):
            panel=QWidget(); col=QVBoxLayout(panel); main.addWidget(panel,1)
            chooser=QComboBox()
            for t in entries:
                chooser.addItem(f"Level {t['tier']} · {t['start']} – {t['end']}",t["id"])
            chooser.setCurrentIndex(index); col.addWidget(chooser)
            scroll=QScrollArea(); scroll.setWidgetResizable(True); body=QWidget(); scroll.setWidget(body)
            content=QVBoxLayout(body); col.addWidget(scroll,1)
            def render(_=0, chooser=chooser, content=content):
                clear_layout(content)
                t=self.store.get(chooser.currentData())
                content.addWidget(label(f"{t['title']} · Level {t['tier']}","LargeScore"))
                content.addWidget(label(f"{money(t['actual_cost'])} · {len(t['media'])} media files","Secondary"))
                content.addWidget(label(t["journal"] or "No reflection recorded."))
                for m in t["media"]:
                    path=self.store.media_path(m)
                    if path.suffix.lower() in (".jpg",".jpeg",".png",".webp",".gif"):
                        pix=QPixmap(str(path))
                        if not pix.isNull():
                            thumb=QLabel();thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
                            thumb.setPixmap(pix.scaled(260,180,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
                            content.addWidget(thumb)
                    content.addWidget(button("OPEN "+m["name"],lambda p=path:QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))))
                content.addStretch(1)
            chooser.currentIndexChanged.connect(render);render()
        d.exec()

    def _experience(self,t):
        d=QDialog(self); d.setWindowTitle(t["title"]+" · Level "+str(t["tier"])); d.resize(720,550)
        layout=QVBoxLayout(d); layout.addWidget(label(f"{t['start']} – {t['end']} · {money(t['actual_cost'])}","LargeScore"))
        snap=t.get("level_snapshot",{})
        if snap: layout.addWidget(label(f"Witness at completion: Level {snap.get('current_level')} · {snap.get('name')} · {snap.get('rating'):,} rating","Muted"))
        layout.addWidget(label(t["journal"] or "No reflection recorded."))
        scroll=QScrollArea(); scroll.setWidgetResizable(True); body=QWidget(); scroll.setWidget(body); grid=QGridLayout(body); layout.addWidget(scroll,1)
        for i,m in enumerate(t["media"]):
            path=self.store.media_path(m); item=card(); col=QVBoxLayout(item)
            if path.suffix.lower() in (".jpg",".jpeg",".png",".webp",".gif"):
                pix=QPixmap(str(path))
                if not pix.isNull():
                    thumb=QLabel(); thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    thumb.setPixmap(pix.scaled(184,128,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)); col.addWidget(thumb)
            col.addWidget(label(m["name"],"Muted"))
            col.addWidget(button("OPEN",lambda p=path:QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))))
            grid.addWidget(item,i//3,i%3)
        def attach():
            files,_=QFileDialog.getOpenFileNames(d,"Import trip photos and videos","","Media (*.jpg *.jpeg *.png *.webp *.gif *.heic *.mp4 *.mov *.m4v *.avi *.mkv *.webm)")
            if files:
                try: self.store.add_media(t["id"],files)
                except Exception as e: QMessageBox.warning(d,"Import failed",str(e)); return
                d.accept(); self.refresh()
        layout.addWidget(button("IMPORT PHOTOS / VIDEOS",attach,True))
        layout.addWidget(button("CLOSE",d.accept)); d.exec()

    def _export(self,t):
        # Confirmed trips only. User explicitly chooses the file and imports it into their calendar.
        file,_=QFileDialog.getSaveFileName(self,"Export confirmed trip", "witness-trip.ics","Calendar (*.ics)")
        if not file: return
        if not file.lower().endswith(".ics"): file+=".ics"
        try:
            from travel_engine import calendar_event
            Path(file).write_bytes(calendar_event(t).encode("utf-8"))
        except Exception as e: QMessageBox.warning(self,"Export failed",str(e))

    def _show_agent(self):
        self._metrics()
        l=box(self.content); l.addWidget(label("DEADLINE MONITOR","SectionTitle"))
        l.addWidget(label("Local reminders only · no AI research, bank connection, email or automatic purchasing is connected yet.","Muted"))
        active=self.store.trips("planning"); today=date.today()
        entries=[]
        for t in active:
            for s in t["tasks"]:
                if not s["done"]: entries.append((s["due"],t,s["label"]))
            r=self.store.readiness(t["id"])
            if not r["fully_funded"]: entries.append((t["funding_due"],t,f"Funding gap {money(r['gap'])} · {money(r['weekly_needed'])}/week needed"))
        if not entries: l.addWidget(label("No open deadlines.","Muted"))
        for due,t,task in sorted(entries,key=lambda x:x[0]):
            days=(date.fromisoformat(due)-today).days
            r=box(self.content)
            r.addWidget(label(("OVERDUE" if days<0 else f"IN {days} DAYS" if days else "TODAY")+f" · {due}","Red" if days<0 else "Gold" if days<=7 else "Eyebrow"))
            r.addWidget(label(t["title"]+" · "+task,"SectionTitle"))
            h=QHBoxLayout(); r.addLayout(h)
            h.addWidget(button("KEEP PLANNING",lambda:self.switch("trips")))
            h.addWidget(button("SKIP TRIP",lambda tr=t:self._archive(tr))); h.addStretch()
