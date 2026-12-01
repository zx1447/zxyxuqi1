import unittest
from unittest.mock import Mock, patch
from urllib.parse import quote
import hostrix_renew as h

class HostrixTests(unittest.TestCase):
    def test_time(self):
        self.assertEqual(h.seconds_left('Your server is expiring in 2 Days 3 Hours 4 Minutes.'), 183840)
        self.assertIsNone(h.seconds_left('No expiry'))
    def test_claim_extraction(self):
        inner = 'https://hostrix.website/servers/abcdef123456/renew/claim?t=example'
        page = '<a href="https://cuty.io/quick?url=' + quote(inner, safe='') + '">Add 32 Hours (Ad) ↗</a>'
        self.assertEqual(h.claim_links(page, 'abcdef123456')[32], inner)
    def test_claim_wrong_host_refused(self):
        inner = 'https://attacker.invalid/servers/abcdef123456/renew/claim?t=example'
        page = '<a href="https://cuty.io/quick?url=' + quote(inner, safe='') + '">Add 32 Hours (Ad) ↗</a>'
        with self.assertRaises(RuntimeError): h.claim_links(page, 'abcdef123456')
    def test_power_checked_even_when_renewal_fails(self):
        client = Mock()
        with patch.object(h, 'renew', side_effect=RuntimeError('page error')):
            with self.assertRaises(RuntimeError): h.process(client, 'abcdef123456', False)
        client.ensure_running.assert_called_once_with('abcdef123456')
    def test_dry_run_does_not_start(self):
        client = Mock()
        with patch.object(h, 'renew'):
            h.process(client, 'abcdef123456', True)
        client.ensure_running.assert_not_called()
        client.status.assert_called_once()
if __name__ == '__main__': unittest.main()
