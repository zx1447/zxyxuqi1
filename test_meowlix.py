import datetime as dt
import unittest
from unittest.mock import patch
import meowlix_renew as m
SID='2e30ba63-4310-4a6c-8eee-15c1234a633f'
def renewal(d='2099-12-12T09:04:32+05:30',eligible=False):return {'uuid':SID,'renewAt':d,'renewable':eligible,'overdue':False,'suspended':False}
class Tests(unittest.TestCase):
 def test_aware_date(self):
  self.assertEqual(m.parse_time('2026-12-12T09:04:32+05:30').isoformat(),'2026-12-12T03:34:32+00:00')
  with self.assertRaises(ValueError):m.parse_time('2026-12-12T09:04:32')
 @patch.object(m,'request')
 @patch.object(m,'renewal',return_value=renewal())
 def test_not_eligible_no_post(self,r,req):m.check_and_renew(SID);req.assert_not_called()
 @patch.object(m,'request',return_value=(200,{}))
 @patch.object(m,'renewal',side_effect=[renewal(eligible=True),renewal(d='2099-12-19T09:04:32+05:30')])
 def test_verified(self,r,req):m.check_and_renew(SID);req.assert_called_once()
 @patch.object(m.time,'sleep')
 @patch.object(m,'request',return_value=(200,{}))
 @patch.object(m,'renewal',return_value=renewal(eligible=True))
 def test_200_unchanged_is_failure(self,r,req,sleep):
  with self.assertRaises(RuntimeError):m.check_and_renew(SID)
  req.assert_called_once()
 @patch.object(m,'request')
 @patch.object(m,'power_state',return_value={'current_state':'running','is_suspended':False})
 def test_running_no_start(self,p,r):m.check_power(SID);r.assert_not_called()
 @patch.object(m.time,'sleep')
 @patch.object(m,'request',return_value=(204,{}))
 @patch.object(m,'power_state',side_effect=[{'current_state':'offline','is_suspended':False},{'current_state':'running','is_suspended':False}])
 def test_stopped_start_verify(self,p,r,s):m.check_power(SID);r.assert_called_once()
 @patch.object(m,'request')
 @patch.object(m,'power_state',return_value={'current_state':'offline','is_suspended':True})
 def test_suspended_no_start(self,p,r):
  with self.assertRaises(RuntimeError):m.check_power(SID)
  r.assert_not_called()
 @patch.object(m,'resources',return_value=[{'uuid':SID,'server_owner':False}])
 @patch.object(m,'TOKEN','test')
 def test_no_owned_servers_fails(self,r):
  with self.assertRaises(RuntimeError):m.run()
 @patch.object(m,'check_power')
 @patch.object(m,'check_and_renew',side_effect=RuntimeError('error'))
 @patch.object(m,'resources',return_value=[{'uuid':SID,'server_owner':True}])
 @patch.object(m,'TOKEN','test')
 def test_power_checked_when_renewal_fails(self,r,ren,power):
  with self.assertRaises(RuntimeError):m.run()
  power.assert_called_once()
if __name__=='__main__':unittest.main()
