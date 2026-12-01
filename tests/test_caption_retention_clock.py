"""Caption retention is measured on the clock of the write, not the wall clock (independent of today's date)."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from food_trends.instagram_storage import InstagramStorage
from food_trends.storage import Storage

# Far in the past, so the old wall-clock purge would always see these rows as expired.
T0 = datetime(2020, 1, 15, 3, 0, tzinfo=timezone.utc)
MEDIA = {'id': '9001', 'published_at': T0.isoformat(), 'media_type': 'IMAGE',
         'permalink': 'https://www.instagram.com/p/x/', 'caption': '#두쫀쿠 #디저트'}


class CaptionRetentionClockTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.storage = Storage.create(Path(self.temp.name) / 'test.sqlite3')
        self.store = InstagramStorage(self.storage, '17841400000000000', caption_retention_days=30)
        tag = self.store.register('두쫀쿠')
        self.run_id = self.store.start_run(tag['id'], origin='mock')

    def tearDown(self):
        self.temp.cleanup()

    def media(self):
        with self.storage.reader() as db:
            return dict(db.execute('SELECT caption,caption_purged_at FROM instagram_media WHERE id=?', (MEDIA['id'],)).fetchone())

    def test_a_write_keeps_the_caption_it_just_captured_at_its_own_time(self):
        self.store.finish_run(self.run_id, {MEDIA['id']: dict(MEDIA)}, 1, 1, observed_at=T0.isoformat())
        self.assertEqual(self.media(), {'caption': MEDIA['caption'], 'caption_purged_at': None})

    def test_cutoff_and_purge_stamp_use_the_same_given_clock(self):
        self.store.finish_run(self.run_id, {MEDIA['id']: dict(MEDIA)}, 1, 1, observed_at=T0.isoformat())
        with self.storage.connect() as db:
            self.assertEqual(self.store.analysis.purge_expired(db, now=T0 + timedelta(days=29)), 0)
        self.assertIsNotNone(self.media()['caption'])
        later = T0 + timedelta(days=31)
        with self.storage.connect() as db:
            self.assertEqual(self.store.analysis.purge_expired(db, now=later.isoformat()), 1)
        self.assertEqual(self.media(), {'caption': None, 'caption_purged_at': later.isoformat()})

    def purge_at(self, now):
        with self.storage.connect() as db:
            return self.store.analysis.purge_expired(db, now=now)

    def test_retention_boundary_is_pinned_to_the_second(self):
        self.store.finish_run(self.run_id, {MEDIA['id']: dict(MEDIA)}, 1, 1, observed_at=T0.isoformat())
        window = timedelta(days=30)
        self.assertEqual(self.purge_at(T0 + window - timedelta(seconds=1)), 0)  # just before: kept
        self.assertEqual(self.purge_at(T0 + window), 0)  # exactly 30 days: kept (the SQL cutoff is strict '<')
        self.assertIsNotNone(self.media()['caption'])
        after = T0 + window + timedelta(seconds=1)
        self.assertEqual(self.purge_at(after), 1)  # just after: purged, stamped with the same clock
        self.assertEqual(self.media(), {'caption': None, 'caption_purged_at': after.isoformat()})

    def test_missing_capture_time_falls_back_to_first_seen(self):
        self.store.finish_run(self.run_id, {MEDIA['id']: dict(MEDIA)}, 1, 1, observed_at=T0.isoformat())
        first_seen = T0 - timedelta(days=5)
        with self.storage.connect() as db:
            db.execute('UPDATE instagram_media SET caption_captured_at=NULL,first_seen=? WHERE id=?', (first_seen.isoformat(), MEDIA['id']))
        window = timedelta(days=30)
        self.assertEqual(self.purge_at(first_seen + window), 0)
        self.assertEqual(self.purge_at(first_seen + window + timedelta(seconds=1)), 1)

    def test_default_is_still_the_real_clock(self):
        self.store.finish_run(self.run_id, {MEDIA['id']: dict(MEDIA)}, 1, 1, observed_at=T0.isoformat())
        before = datetime.now(timezone.utc)
        with self.storage.connect() as db:
            self.assertEqual(self.store.analysis.purge_expired(db), 1)  # 2020 is far past 30 days on the wall clock
        stamp = datetime.fromisoformat(self.media()['caption_purged_at'])
        self.assertGreaterEqual(stamp, before)

    def test_naive_time_is_rejected(self):
        with self.storage.connect() as db, self.assertRaises(ValueError):
            self.store.analysis.purge_expired(db, now=datetime(2020, 1, 1))


if __name__ == '__main__':
    unittest.main()
