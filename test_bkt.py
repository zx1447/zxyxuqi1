import unittest
from unittest.mock import patch
import renew_bkt as b
class Tests(unittest.TestCase):
 @patch.object(b,'game_stats',return_value={'status':'running','stats':{'status':'running'}})
 @patch.object(b,'api')
 def test_running_no_start(self,api,stats):
  self.assertEqual(b.ensure_started(),(True,'running'));api.assert_not_called()
 @patch.object(b,'game_stats',side_effect=[{'status':'stopped','stats':{'status':'offline'}},{'status':'running','stats':{'status':'running'}}])
 @patch.object(b,'api',return_value=(204,{}))
 @patch.object(b.time,'sleep')
 def test_offline_start_confirmed(self,sleep,api,stats):
  self.assertEqual(b.ensure_started(),(True,'running'));api.assert_called_once()
 @patch.object(b,'game_stats',return_value={'status':'stopped','stats':{'status':'offline'}})
 @patch.object(b,'api',return_value=(429,{}))
 @patch.object(b.time,'sleep')
 def test_rate_limit_is_not_success(self,sleep,api,stats):
  ok,msg=b.ensure_started();self.assertFalse(ok);api.assert_called_once()
 @patch.object(b,'game_stats',return_value={'status':'unknown','stats':{}})
 @patch.object(b,'api')
 def test_unknown_never_started(self,api,stats):
  ok,msg=b.ensure_started();self.assertFalse(ok);api.assert_not_called()
 @patch.object(b,'game_stats',side_effect=[{'status':'starting','stats':{'status':'starting'}},{'status':'running','stats':{'status':'running'}}])
 @patch.object(b,'api')
 @patch.object(b.time,'sleep')
 def test_starting_not_restarted(self,sleep,api,stats):
  self.assertEqual(b.ensure_started(),(True,'running'));api.assert_not_called()
 @patch.object(b,'game_stats',return_value={})
 @patch.object(b,'api')
 def test_unreadable_not_started(self,api,stats):
  ok,msg=b.ensure_started();self.assertFalse(ok);api.assert_not_called()
if __name__=='__main__':unittest.main()
