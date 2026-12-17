import sqlite3
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from telegram_autopilot.v2 import newsdesk_2427 as desk


class Newsdesk(unittest.TestCase):
    def test_schedule(self):
        raw = '22.01.2026 з 10:00 до 12:00 відбудеться пряма «гаряча» телефонна лінія.'
        def utc(h):
            return datetime(2026,1,22,h,tzinfo=timezone.utc)
        self.assertEqual(desk.window(raw,utc(7)), 'майбутня')
        self.assertEqual(desk.window(raw,utc(8)), 'чинна')
        self.assertIn('TENSE',desk.issue('regional',dict(raw_text=raw),'Могли звернутися',utc(9)))
        self.assertIn('EXPIRED',desk.issue('regional',dict(raw_text=raw),'Лінія',utc(10)))
        for extra in [' 23.01.2026',' 15:00–16:00']:
            self.assertFalse(desk.window(raw+extra,utc(10)))
        self.assertFalse(desk.window(raw.replace('відбудеться','відбулася'),utc(10)))

    def test_place(self):
        a = dict(raw_text='Працює центр — Озерська громада')
        post='Працює центр в Озерській громаді.'
        self.assertIn('SOURCE_ONLY',desk.issue('regional',a,post))
        self.assertFalse(desk.issue('regional',a,'Повідомила Озерська громада.'))
        self.assertFalse(desk.issue('regional',dict(raw_text=post+' — Озерська громада'),post))

    def test_copy(self):
        self.assertTrue(desk.issue('creative',{},'Подробиць про матеріал немає.'))
        self.assertFalse(desk.issue('creative',{},'Ціну поки не підтвердили.'))
        self.assertTrue(desk.issue('science',{},'Авіатаксик'))
        self.assertFalse(desk.issue('science',{},'Авіатаксі'))
        self.assertTrue(desk.issue('regional',{},'У 15 років очолив департамент міста.'))
        self.assertFalse(desk.issue('regional',{},'У 15 років очолив учнівську раду.'))

    def test_history(self):
        with sqlite3.connect(':memory:') as db:
            db.execute('CREATE TABLE articles(id INTEGER PRIMARY KEY,channel_id,stage,published_at,final_text)')
            def add(msg):
                db.execute("INSERT INTO articles VALUES(NULL,1,'PUBLISHED',datetime('now'),?)",(msg,))
            queue=[dict(rank_title=t,rank_body='') for t in ['Gaming','Art']]
            add('Ігровий світ')
            self.assertEqual(queue,desk.balance(db,1,queue))
            add('Відеогра')
            self.assertEqual(queue[::-1],desk.balance(db,1,queue))
            self.assertEqual(queue,desk.balance(db,2,queue))
            add('У Запорізькій області зафіксували 52 удари по 12 населених пунктах.')
            source='52 удари по 12 населених пунктах Запорізької області. Поранено дитину.'
            def hint(n,text):
                return desk.update_hint(SimpleNamespace(connect=lambda:db),SimpleNamespace(id=n),{},text)
            self.assertTrue(hint(1,source))
            self.assertFalse(hint(2,source))
            self.assertFalse(hint(1,source.replace('52','53')))
            self.assertFalse(hint(1,source.replace('Запорізької','Сумської')))
