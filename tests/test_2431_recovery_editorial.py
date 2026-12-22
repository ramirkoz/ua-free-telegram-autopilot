"""2.4.31 isolated regression tests; no external network or deliveries."""
import tempfile
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from telegram_autopilot.v2.ai_gateway import AIGateway, _failure_meta
from telegram_autopilot.v2.domain import ProviderState
from telegram_autopilot.v2.provider_api import _classify_http
from telegram_autopilot.v2.storage import V2Store
from telegram_autopilot.v2.regional_final_facts_2430 import source_reason
from telegram_autopilot.v2.editorial_policy_2415 import RULE as CREATIVE
from telegram_autopilot.v2.editorial_policy_2420 import RULE as SCIENCE
from telegram_autopilot.v2.writing_quality_2416 import WRITING_RULE

class Recovery(unittest.TestCase):
    def test_auth_and_model_access_are_distinct(self):
        for code, detail in ((403, 'Forbidden'), (401, 'Invalid API key'),
                             (403, 'not authorized to access this model; invalid credentials')):
            self.assertEqual(_failure_meta(_classify_http(code, detail, {}))[2], 'provider')
        self.assertEqual(_failure_meta(_classify_http(403, 'You do not have access to this model', {})),
                         (ProviderState.MODEL_UNSUPPORTED, 21600, 'model'))
    def test_transient_function_is_not_retirement(self):
        for code in (400, 409, 422, 503):
            error = _classify_http(code, 'Function is DEGRADED and cannot be invoked', {})
            self.assertEqual(_failure_meta(error), (ProviderState.NETWORK_DOWN, 60, 'model'))
        self.assertEqual(_failure_meta(_classify_http(410, 'model retired', {}))[0],
                         ProviderState.MODEL_UNSUPPORTED)
    def test_unavailable_health_snapshot_preserves_default_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway = AIGateway(V2Store(Path(tmp)/'test.db'))
            with patch.object(gateway,'_health_map',side_effect=OSError('read failed')):
                self.assertEqual(gateway._outage_retry_seconds([], {'openrouter'}),180)

    def test_old_model_success_does_not_override_provider_auth(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway = AIGateway(V2Store(Path(tmp)/'test.db'))
            cfg = SimpleNamespace()
            with patch.object(gateway, '_configured', return_value=True), patch.object(gateway, '_provider_slots', return_value=[SimpleNamespace(model='a'), SimpleNamespace(model='b')]), patch.object(gateway, '_openrouter_budget_status', return_value=(True,'')), patch.object(gateway.store, 'wake_blocked', return_value=3) as wake:
                gateway._mark_success('openrouter','a','a')
                wake.reset_mock()
                gateway._mark_model_failure('openrouter','b',_classify_http(403,'Forbidden',{}))
                failed=gateway._health_map()['openrouter']
                refreshed=gateway._refresh_provider_summary('openrouter', cfg)
                self.assertEqual(refreshed.state, ProviderState.AUTH_ERROR)
                self.assertEqual(refreshed.cooldown_until, failed.cooldown_until)
                self.assertTrue(gateway._provider_blocked('openrouter'))
                slots=[SimpleNamespace(provider='openrouter',model='a'),SimpleNamespace(provider='openrouter',model='b')]
                self.assertEqual(gateway._outage_retry_seconds(slots, {'openrouter'}),900)
                wake.assert_not_called()
                gateway._mark_probe_success('openrouter','a','a')
                self.assertEqual(gateway._health_map()['openrouter'].state, ProviderState.HEALTHY)
                self.assertFalse(gateway._provider_blocked('openrouter'))
                self.assertEqual(gateway._outage_retry_seconds(slots, {'openrouter'}),180)
                wake.assert_called_once()

class Editorial(unittest.TestCase):
    def test_morning_source_cannot_confirm_same_evening(self):
        stamp='2026-12-21T07:23:00Z'
        title='Увечері 21 грудня відбулося відкриття центру.'
        self.assertEqual(source_reason(dict(title=title,raw_text=title,source_published_at=stamp)),
                         'MONITORING_SOURCE_CHRONOLOGY_2430')
        actual='У громаді відкрили центр допомоги.'
        self.assertEqual(source_reason(dict(title=actual,raw_text=actual,source_published_at=stamp),title),
                         'MONITORING_COPY_CHRONOLOGY_2430')
    def test_no_false_positive_prior_day_or_evening(self):
        for title, stamp in (
            ('Увечері 20 грудня відбулося відкриття центру.', '2026-12-21T07:23:00Z'),
            ('Увечері 21 грудня відбулося відкриття центру.', '2026-12-21T19:23:00+02:00'),
            ('Увечері 21 грудня відбулося відкриття центру.', ''),
            ('У громаді провели фестиваль. Концерт увечері 21 грудня.', '2026-12-21T07:23:00Z')):
            self.assertEqual(source_reason(dict(title=title,raw_text=title,source_published_at=stamp)),'')
    def test_prepared_verified_gallery_recovers_raw_detector_miss(self):
        from test_2430_masspop import fixture, channel, filter_bundle, build_publication_media_bundle
        a, prepared = fixture(n=3, video=False, proof=True, extra=True)
        layout=json.loads(a['article_layout_json'])
        for block in layout['blocks']:
            block['gallery']=False
        a['article_layout_json']=json.dumps(layout)
        with patch('telegram_autopilot.media_pipeline.prepare_article_media',return_value=prepared):
            for lane in (1,2):
                bundle=filter_bundle(build_publication_media_bundle(channel(lane),a))
                self.assertTrue(bundle.gallery_required_2422)
                self.assertEqual(bundle.gallery_items_kept,3)
                self.assertNotIn('not-ours.jpg',' '.join(bundle.encoded_items))
    def test_calibration(self):
        self.assertIn('квартальні прибутки',SCIENCE)
        self.assertIn('ігровий внутрішній кросовер',CREATIVE)
        self.assertIn('а не твердження, що обоє школярі',WRITING_RULE)

if __name__=='__main__':
    unittest.main()
