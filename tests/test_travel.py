import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from travel_engine import TravelStore, catalog, calendar_event

TODAY = date(2027, 1, 1)


class TravelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = TravelStore(self.root)
        self.dest = catalog()[0]

    def tearDown(self):
        self.tmp.cleanup()

    def plan(self, tier=1, level=2, start=30, budget=1500):
        return self.store.plan(
            self.dest,tier,level,TODAY+timedelta(days=start),TODAY+timedelta(days=start+5),budget,
            {"research":TODAY+timedelta(days=5),"flights":TODAY+timedelta(days=10),
             "stay":TODAY+timedelta(days=10)},TODAY+timedelta(days=10),today=TODAY)

    def checklist(self,t):
        for s in t["tasks"]:
            self.store.set_task(t["id"],s["key"],True)

    def test_level_and_funding_gates(self):
        with self.assertRaises(ValueError): self.plan(3,2)
        t=self.plan()
        with self.assertRaises(ValueError): self.store.confirm(t["id"],2,TODAY)
        self.checklist(t)
        self.store.set_fund(1000,125)
        self.assertEqual(self.store.readiness(t["id"],TODAY)["weekly_needed"],350)
        with self.assertRaises(ValueError): self.store.confirm(t["id"],2,TODAY)
        self.store.set_fund(1500,125)
        self.store.confirm(t["id"],2,TODAY)
        self.assertEqual(self.store.get(t["id"])["status"],"confirmed")

    def test_no_double_count_or_overlap(self):
        self.store.set_fund(2000,100)
        a=self.plan(); b=self.plan(start=50); c=self.plan(start=32,budget=100)
        self.checklist(a);self.checklist(b);self.checklist(c)
        self.store.set_paid(a["id"],500) # balance is the unspent cash after this payment
        self.store.confirm(a["id"],2,TODAY)
        self.assertEqual(self.store.available(),1000)
        with self.assertRaises(ValueError): self.store.confirm(b["id"],2,TODAY)
        with self.assertRaisesRegex(ValueError,"overlap"): self.store.confirm(c["id"],2,TODAY)

    def test_expiry_never_discards_booked_or_paid_plan(self):
        a=self.plan(); b=self.plan(); c=self.plan()
        self.store.set_task(b["id"],"flights",True)
        self.store.set_paid(c["id"],50)
        self.assertEqual(self.store.expire(TODAY+timedelta(days=6)),[a["id"]])
        self.assertEqual(len(self.store.trips("planning")),2)

    def test_reschedule(self):
        t=self.plan()
        self.store.reschedule(t["id"],TODAY+timedelta(days=40),TODAY+timedelta(days=45),2000,
                              TODAY+timedelta(days=15),{s["key"]:TODAY+timedelta(days=15) for s in t["tasks"]},
                              True,TODAY)
        self.assertEqual(self.store.get(t["id"])["budget"],2000)
        self.assertEqual(self.store.expire(TODAY+timedelta(days=6)),[])

    def test_archive_repeated_visits_with_media(self):
        for tier in (1,1,2):
            t=self.store.record_past(self.dest,tier,TODAY-timedelta(days=3),TODAY,120,"Good trip",TODAY)
        source=self.root/"photo.jpg";source.write_bytes(b"test media")
        self.store.add_media(t["id"],[source])
        source.unlink()
        fresh=TravelStore(self.root)
        self.assertEqual(len(fresh.trips("completed")),3)
        self.assertEqual([x["tier"] for x in fresh.trips("completed")],[1,1,2])
        self.assertEqual(fresh.media_path(fresh.get(t["id"])["media"][0]).read_bytes(),b"test media")

    def test_complete_and_calendar(self):
        self.store.set_fund(2000,100)
        t=self.plan();self.checklist(t)
        with self.assertRaises(ValueError): calendar_event(t)
        self.store.confirm(t["id"],2,TODAY)
        ics=calendar_event(self.store.get(t["id"]))
        self.assertIn("DTSTART;VALUE=DATE:20270131",ics)
        self.assertIn("DTEND;VALUE=DATE:20270206",ics)
        with self.assertRaises(ValueError): self.store.complete(t["id"],1400,"reflection",{"current_level":1},TODAY)
        self.store.complete(t["id"],1400,"reflection",{"current_level":1},TODAY+timedelta(days=36))
        self.assertEqual(self.store.get(t["id"])["tier"],1)
        self.assertEqual(self.store.get(t["id"])["status"],"completed")

    def test_corrupt_file_not_overwritten(self):
        p=self.root/"travel.json";p.write_text("bad")
        with self.assertRaises(ValueError): TravelStore(self.root)
        self.assertEqual(p.read_text(),"bad")

    def test_pass_and_reset(self):
        self.store.dismiss(self.dest["id"],1);self.store.dismiss(self.dest["id"],1)
        self.assertEqual(len(self.store.data["dismissed"]),1)
        self.store.reset_dismissed();self.assertFalse(self.store.data["dismissed"])


if __name__=="__main__":
    unittest.main()
