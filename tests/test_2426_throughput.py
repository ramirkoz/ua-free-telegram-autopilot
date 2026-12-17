from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

from telegram_autopilot.v2.ai_gateway import AIGateway
from telegram_autopilot.v2.cost_quality_232 import retry_instruction_2370
from telegram_autopilot.v2.storage import V2Store, now_iso
from telegram_autopilot.v2.supervisor import SupervisorService


class Throughput(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = V2Store(Path(tmp.name) / 'fixture.sqlite3')
        self.service = SupervisorService.__new__(SupervisorService)
        self.service.store = self.store
        stamp = now_iso()
        with self.store.connect() as db:
            db.execute("INSERT INTO channels(id,name,created_at,updated_at) VALUES(1,'Fixture',?,?)", (stamp,stamp))
            db.execute("INSERT INTO sources(id,channel_id,kind,name,url,enabled,initialized,priority) VALUES(1,1,'rss','Example','https://example.org/rss',1,1,10)")
            for i in range(1,10):
                url = f'https://example.org/{i}'
                db.execute("""INSERT INTO articles(id,channel_id,source_id,external_id,title,source_url,
                    canonical_source_url,raw_text,source_published_at,discovered_at,stage,decision)
                    VALUES(?,1,1,?,'Title',?,?,'Body',?,?,'COLLECTED','PENDING')""",(i,str(i),url,url,stamp,stamp))
                db.execute("""INSERT INTO jobs(id,article_id,channel_id,job_type,state,priority,
                   available_at,created_at,updated_at) VALUES(?,?,1,'process','QUEUED',10,?,?,?)""",
                           (i,i,stamp,stamp,stamp))
            db.execute("UPDATE jobs SET state='WAITING',error_code='QUALITY_RETRY',priority=1 WHERE id<=3")
            db.execute("UPDATE jobs SET available_at='2099-01-01T00:00:00Z' WHERE id=1")

    def test_mixed_turns_respect_due_and_lease(self):
        jobs = [self.store.claim_job(channel_id=1) for _ in range(8)]
        self.assertEqual([bool(j['error_code']) for j in jobs[:4]], [False]*3+[True])
        self.assertEqual({j['id'] for j in jobs}, set(range(2,10)))
        self.assertIsNone(self.store.claim_job(channel_id=1))

    def test_retry_only_and_disabled_source(self):
        with self.store.connect() as db:
            db.execute("UPDATE jobs SET state='WAITING',error_code='MEDIA_PREWRITE'")
            db.execute("UPDATE sources SET enabled=0")
            self.assertIsNone(self.store.claim_job(channel_id=1))
            db.execute("UPDATE sources SET enabled=1")
        self.assertIsNotNone(self.store.claim_job(channel_id=1))

    def test_due_windows(self):
        old = (datetime.now(timezone.utc)-timedelta(minutes=42)).isoformat()
        with self.store.connect() as db:
            db.execute("UPDATE jobs SET state='DONE' WHERE id in (5,6)")
            db.execute("UPDATE articles SET decision='REJECT' WHERE id=5")
            db.execute("UPDATE articles SET decision='DUPLICATE' WHERE id=6")
            db.execute("UPDATE jobs SET updated_at=? WHERE id=6",(old,))
        stats = self.service._channel_stats()['1']
        self.assertEqual(self.service._queue_snapshot()['due'], 6)
        self.assertEqual(stats['due_jobs'], 6)
        self.assertEqual([stats[k] for k in ('jobs_done_10m','jobs_done_30m','jobs_done_60m',
            'rejected_30m','duplicates_30m','duplicates_starvation_window')], [1,1,2,1,0,1])

    def test_reader_order_preserves_fallback(self):
        gateway = AIGateway.__new__(AIGateway)
        q, m = [SimpleNamespace(model=name) for name in ('qwen/qwen3.7-flash','mistralai/mistral-nemo')]
        self.assertEqual(gateway._story_review_order([q,m]), [m,q])
        self.assertEqual(gateway._story_review_order([q]), [q])
        for _ in range(2):
            gateway._note_contract_outcome('reader_gate',m.model,ok=False,error='REVIEW24_CONTRADICTION')
        self.assertEqual(gateway._story_review_order([q,m]), [q,m])
        self.assertIn('fix',retry_instruction_2370(ValueError('REVIEW24_LOCAL_QA_UNRESOLVED')))
