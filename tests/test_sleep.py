import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
import asyncio


class SleepTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Use a temp sqlite file DB for isolation
        cls.tmpdir = tempfile.TemporaryDirectory()
        db_path = os.path.join(cls.tmpdir.name, 'test_sleep.db')
        os.environ['MEDMIND_DB_URL'] = f'sqlite:///{db_path}'

        # Import app after setting env var
        from app import main as app_main  # noqa
        from app.database import SessionLocal
        from app.models import Base
        from app.database import engine

        # Create tables
        Base.metadata.create_all(bind=engine)

        cls.app_main = app_main
        cls.SessionLocal = SessionLocal

    @classmethod
    def tearDownClass(cls):
        cls.tmpdir.cleanup()

    def test_duration_validation(self):
        from app.utils.time_utils import compute_duration_minutes
        utc = timezone.utc
        now = datetime(2024, 1, 1, 22, 0, tzinfo=utc)
        later = now + timedelta(hours=8)
        self.assertEqual(compute_duration_minutes(now, later), 480)
        with self.assertRaises(ValueError):
            compute_duration_minutes(later, now)
        with self.assertRaises(ValueError):
            compute_duration_minutes(now, now)
        with self.assertRaises(ValueError):
            compute_duration_minutes(now, now + timedelta(hours=20))

    def test_post_get_roundtrip_and_stats(self):
        from app import schemas
        from app.main import create_sleep, list_sleep, sleep_stats
        utc = timezone.utc
        base = datetime.now(tz=utc) - timedelta(days=3)
        nights = [
            (base, base + timedelta(hours=4)),   # 240m
            (base + timedelta(days=1), base + timedelta(days=1, hours=7, minutes=30)),  # 450m
            (base + timedelta(days=2), base + timedelta(days=2, hours=6)),  # 360m
        ]
        async def run_flow():
            db = self.SessionLocal()
            try:
                for i, (s, e) in enumerate(nights):
                    body = schemas.SleepSessionCreate(
                        start_time=s,
                        end_time=e,
                        quality=3 + (i % 3),
                        notes=f'night {i+1}',
                        tz_offset_minutes=0,
                    )
                    created = await create_sleep(body, db)  # type: ignore
                    self.assertGreater(created.duration_minutes, 0)

                # Query explicit range covering our nights
                from_str = (base.date()).isoformat()
                to_str = (base.date() + timedelta(days=5)).isoformat()
                items = await list_sleep(from_str, to_str, db)  # type: ignore
                self.assertGreaterEqual(len(items), 3)

                stats = await sleep_stats(30, db)  # type: ignore
                self.assertAlmostEqual(stats.avg_duration_minutes, 350.0, places=1)
                self.assertGreaterEqual(stats.median_duration_minutes, 240.0)
            finally:
                db.close()

        asyncio.run(run_flow())


if __name__ == '__main__':
    unittest.main()
