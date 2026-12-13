import unittest
from datetime import datetime
from renew_nexcodea import expiry_from_text, time_extended, ad_tab_loaded, service_state, cooldown_delay, has_safe_buffer, stop_on_ambiguous_completion
from selenium.common.exceptions import TimeoutException

class Tests(unittest.TestCase):
    def test_expiry(self):
        self.assertEqual(expiry_from_text('NICE\nVence: 30/11/2026 04:37\nActivo'), datetime(2026,11,30,4,37))
        self.assertIsNone(expiry_from_text('NICE'))
    def test_extension_checks(self):
        a=datetime(2026,11,30,4,7);b=datetime(2026,11,30,4,37)
        self.assertTrue(time_extended(a,b));self.assertFalse(time_extended(a,a));self.assertFalse(time_extended(None,b))
    def test_site_blank_ad_tab_is_allowed(self):
        self.assertTrue(ad_tab_loaded({'ready':'complete','status':200,'visible_text_chars':0,'visible_media':0}))
    def test_visible_media_passes(self):
        self.assertTrue(ad_tab_loaded({'ready':'complete','status':200,'visible_text_chars':0,'visible_media':1}))
    def test_text_page_can_pass(self):
        self.assertTrue(ad_tab_loaded({'ready':'complete','status':200,'visible_text_chars':50,'visible_media':0}))
    def test_http_error_rejected(self):
        self.assertFalse(ad_tab_loaded({'ready':'complete','status':403,'visible_text_chars':100,'visible_media':2}))
    def test_server_state_matching(self):
        body='NICE\nOnline\nGratis\nGestionar →\nOTHER\nOffline\n'
        self.assertEqual(service_state(body,'NICE'),'online')
        self.assertEqual(service_state(body,'OTHER'),'offline')
        self.assertIsNone(service_state(body,'MISSING'))
    def test_server_state_does_not_borrow_other_server(self):
        body='NICE\nUnknown\nOTHER\nOnline\n'
        self.assertIsNone(service_state(body,'NICE'))
    def test_server_cooldown_is_respected(self):
        self.assertEqual(cooldown_delay(0,10),0)
        self.assertEqual(cooldown_delay(9,20),10)
        self.assertIsNone(cooldown_delay(9,8))
        self.assertTrue(has_safe_buffer(12*3600))
        self.assertFalse(has_safe_buffer(12*3600-1))
    def test_ambiguous_completion_stops_without_retry(self):
        calls = []
        def action():
            calls.append(1)
            raise TimeoutException('after click')
        with self.assertRaisesRegex(RuntimeError, '不重试'):
            stop_on_ambiguous_completion(action)
        self.assertEqual(len(calls), 1)
    def test_verified_completion_returned(self):
        self.assertEqual(stop_on_ambiguous_completion(lambda: 1234), 1234)
    def test_incomplete_rejected(self):
        self.assertFalse(ad_tab_loaded({'ready':'loading','status':200,'visible_text_chars':100,'visible_media':2}))

if __name__ == '__main__': unittest.main()
