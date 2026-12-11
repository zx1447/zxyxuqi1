import unittest
from unittest.mock import Mock, patch
import requests
import nexcodea_power as n

class Tests(unittest.TestCase):
    def setUp(self):
        p=patch('builtins.print');p.start();self.addCleanup(p.stop)
    @patch('nexcodea_power.get_state',return_value='running')
    def test_running_no_post(self,get_state):
        s=Mock();n.ensure_running(s);s.post.assert_not_called()
    @patch('nexcodea_power.time.sleep')
    @patch('nexcodea_power.get_state',side_effect=['offline','starting','running'])
    def test_offline_start_and_verify(self,get_state,sleep):
        s=Mock();s.post.return_value.status_code=204;n.ensure_running(s)
        s.post.assert_called_once_with(n.BASE+'/power',json={'signal':'start'},timeout=25,allow_redirects=False)
    @patch('nexcodea_power.time.sleep')
    @patch('nexcodea_power.get_state',side_effect=['offline','running'])
    def test_timeout_no_repeat(self,get_state,sleep):
        s=Mock();s.post.side_effect=requests.Timeout();n.ensure_running(s);self.assertEqual(s.post.call_count,1)
    @patch('nexcodea_power.get_state',return_value='stopping')
    def test_stopping_no_start(self,get_state):
        s=Mock()
        with self.assertRaises(RuntimeError):n.ensure_running(s)
        s.post.assert_not_called()
    @patch('nexcodea_power.time.sleep')
    @patch('nexcodea_power.get_state',return_value='starting')
    def test_starting_timeout_fails_no_post(self,get_state,sleep):
        s=Mock()
        with self.assertRaises(RuntimeError):n.ensure_running(s)
        s.post.assert_not_called()
    def test_suspended(self):
        s=Mock();r=Mock(status_code=200);r.json.return_value={'attributes':{'is_suspended':True,'current_state':'offline'}};s.get.return_value=r
        with self.assertRaises(RuntimeError):n.ensure_running(s)
        s.post.assert_not_called()
    def test_unknown(self):
        s=Mock();r=Mock(status_code=200);r.json.return_value={'attributes':{'is_suspended':False,'current_state':'unknown'}};s.get.return_value=r
        with self.assertRaises(RuntimeError):n.ensure_running(s)
        s.post.assert_not_called()
    @patch('nexcodea_power.get_state',return_value='offline')
    def test_rejected(self,get_state):
        s=Mock();s.post.return_value.status_code=403
        with self.assertRaises(RuntimeError):n.ensure_running(s)
        self.assertEqual(s.post.call_count,1)
if __name__=='__main__':unittest.main()
