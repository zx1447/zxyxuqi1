import urllib.parse
import unittest
from unittest.mock import patch
from datetime import datetime,timezone,timedelta
import coalbyte_renew as m
NOW=datetime(2026,11,28,tzinfo=timezone.utc)
EMAIL='a@example.test'
BOT='6995c463'; MC='c3f65fbb'
SB='https://example.test'

def data(hours=None, minutes=None, sid=BOT, status='active'):
 if minutes is None: minutes=hours*60 if hours is not None else 0
 exp=(NOW+timedelta(minutes=minutes)).isoformat()
 row={'server_id':sid,'status':status,'user_email':EMAIL,'expires_at':exp}
 pub={'status':'active','expiresAt':exp}
 return row,pub

class GateTests(unittest.TestCase):
 def test_due_bot(self):
  a,b=data(hours=5);self.assertEqual(m.can_write(BOT,a,EMAIL,NOW,b),'READY')
 def test_bot_over_threshold_too_early(self):
  a,b=data(hours=80);self.assertEqual(m.can_write(BOT,a,EMAIL,NOW,b),'TOO_EARLY')
 def test_mc_due_below_threshold(self):
  a,b=data(minutes=2000,sid=MC);self.assertEqual(m.can_write(MC,a,EMAIL,NOW,b),'READY')
 def test_mc_over_threshold_too_early(self):
  a,b=data(minutes=4400,sid=MC);self.assertEqual(m.can_write(MC,a,EMAIL,NOW,b),'TOO_EARLY')
 def test_suspended_is_recoverable(self):
  a,b=data(hours=1,status='suspended');self.assertEqual(m.can_write(BOT,a,EMAIL,NOW,b),'SUSPENDED_RECOVERABLE')
 def test_mc_suspended_ignores_public(self):
  a,b=data(minutes=1,sid=MC,status='suspended');self.assertEqual(m.can_write(MC,a,EMAIL,NOW,None),'SUSPENDED_RECOVERABLE')
 def test_missing_email(self):
  a,b=data(hours=1);a['user_email']=None;self.assertEqual(m.can_write(MC,a,EMAIL,NOW,b),'EMAIL_MISMATCH_OR_MISSING')
 def test_not_in_allowlist(self):
  a,b=data(hours=1);self.assertEqual(m.can_write('deadbeef',a,EMAIL,NOW,b),'NOT_IN_ALLOWLIST')
 def test_plan_minutes_unknown_raises(self):
  with self.assertRaises(RuntimeError): m.plan_minutes('deadbeef')

class RenewTests(unittest.TestCase):
 def test_bot_verified_both_sources(self):
  a,b=data(hours=5);new=NOW+timedelta(days=5)
  a2=dict(a,expires_at=new.isoformat());b2=dict(b,expiresAt=new.isoformat())
  with patch.object(m,'read_row',side_effect=[a,a2]),patch.object(m,'public_renewal',side_effect=[b,b2]),patch.object(m,'patch_row',return_value=new):self.assertTrue(m.renew_one(SB,'key',BOT,EMAIL,NOW))
 def test_mc_verified_long_grant(self):
  a,b=data(minutes=2000,sid=MC);new=NOW+timedelta(minutes=10080)
  a2=dict(a,expires_at=new.isoformat());b2=dict(b,expiresAt=new.isoformat())
  with patch.object(m,'read_row',side_effect=[a,a2]),patch.object(m,'public_renewal',side_effect=[b,b2]),patch.object(m,'patch_row',return_value=new):self.assertTrue(m.renew_one(SB,'key',MC,EMAIL,NOW))
 def test_expiry_unchanged_never_success(self):
  a,b=data(hours=5)
  with patch.object(m,'read_row',side_effect=[a,a]),patch.object(m,'public_renewal',side_effect=[b,b]),patch.object(m,'patch_row',return_value=NOW+timedelta(days=5)):
   self.assertFalse(m.renew_one(SB,'key',BOT,EMAIL,NOW))
 def test_public_unreachable_row_still_authoritative(self):
  a,b=data(hours=5);new=NOW+timedelta(days=5)
  a2=dict(a,expires_at=new.isoformat())
  with patch.object(m,'read_row',side_effect=[a,a2]),patch.object(m,'public_renewal',side_effect=[b,RuntimeError('x')]),patch.object(m,'patch_row',return_value=new):self.assertTrue(m.renew_one(SB,'key',BOT,EMAIL,NOW))
 def test_public_disagreement_fails(self):
  a,b=data(hours=5);new=NOW+timedelta(days=5)
  a2=dict(a,expires_at=new.isoformat());b2=dict(b)  # stale public view
  with patch.object(m,'read_row',side_effect=[a,a2]),patch.object(m,'public_renewal',side_effect=[b,b2]),patch.object(m,'patch_row',return_value=new):self.assertFalse(m.renew_one(SB,'key',BOT,EMAIL,NOW))
 def test_failed_patch_not_retried(self):
  a,b=data(hours=5)
  with patch.object(m,'read_row',return_value=a),patch.object(m,'public_renewal',return_value=b),patch.object(m,'patch_row',side_effect=TimeoutError) as f:
   self.assertFalse(m.renew_one(SB,'key',BOT,EMAIL,NOW));f.assert_called_once()
 def test_too_early_does_not_patch(self):
  a,b=data(hours=80)
  with patch.object(m,'read_row',return_value=a),patch.object(m,'public_renewal',return_value=b),patch.object(m,'patch_row') as f:
   self.assertTrue(m.renew_one(SB,'key',BOT,EMAIL,NOW));f.assert_not_called()
 def test_suspended_dispatches_recovery(self):
  a,b=data(hours=1,status='suspended')
  with patch.object(m,'read_row',return_value=a),patch.object(m,'recover_row',return_value=NOW+timedelta(minutes=90)) as rec,patch.object(m,'patch_row') as pr:
   self.assertTrue(m.renew_one(SB,'key',BOT,EMAIL,NOW));rec.assert_called_once();pr.assert_not_called()
 def test_recovery_failure_reported(self):
  a,b=data(hours=1,status='suspended')
  with patch.object(m,'read_row',return_value=a),patch.object(m,'recover_row',side_effect=RuntimeError('PATCH HTTP 403')) as rec,patch.object(m,'patch_row') as pr:
   self.assertFalse(m.renew_one(SB,'key',BOT,EMAIL,NOW));rec.assert_called_once();pr.assert_not_called()

class RecoverUrlTests(unittest.TestCase):
 def test_where_targets_suspended_row_of_email(self):
  u=m.recover_url(SB,MC,EMAIL)
  q=urllib.parse.parse_qs(urllib.parse.urlsplit(u).query)
  self.assertEqual(q['server_id'],['eq.'+MC]);self.assertEqual(q['user_email'],['eq.'+EMAIL]);self.assertEqual(q['status'],['eq.suspended'])

class PowerTests(unittest.TestCase):
 def test_running_no_power(self):
  with patch.object(m,'real_state',return_value='running'),patch.object(m,'power') as p:
   self.assertTrue(m.ensure_running(BOT));p.assert_not_called()
 def test_unknown_does_not_guess(self):
  with patch.object(m,'real_state',side_effect=TimeoutError),patch.object(m,'power') as p:
   self.assertFalse(m.ensure_running(BOT));p.assert_not_called()
 def test_unexpected_state_no_blind_start(self):
  with patch.object(m,'real_state',return_value='suspended'),patch.object(m,'power') as p:
   self.assertFalse(m.ensure_running(BOT));p.assert_not_called()
 def test_offline_start_then_verified(self):
  with patch.object(m,'real_state',return_value='offline'),patch.object(m,'wait_running',return_value='running') as w,patch.object(m,'power') as p:
   self.assertTrue(m.ensure_running(BOT));p.assert_called_once_with(BOT,'start')
 def test_starting_grace_success(self):
  with patch.object(m,'real_state',return_value='starting'),patch.object(m,'wait_running',return_value='running') as w,patch.object(m,'power') as p:
   self.assertTrue(m.ensure_running(BOT));p.assert_not_called();w.assert_called_once_with(BOT,m.STARTING_GRACE_SECONDS)
 def test_stuck_starting_recycled(self):
  with patch.object(m,'real_state',return_value='starting'),patch.object(m,'wait_running',side_effect=['stuck','offline','running']) as w,patch.object(m,'power') as p:
   self.assertTrue(m.ensure_running(BOT))
   self.assertEqual([c.args[1] for c in p.call_args_list],['stop','start'])
 def test_recycle_final_failure_honest(self):
  with patch.object(m,'real_state',return_value='starting'),patch.object(m,'wait_running',side_effect=['stuck','offline','offline']) as w,patch.object(m,'power') as p:
   self.assertFalse(m.ensure_running(BOT))

class StuckStartRecycleTests(unittest.TestCase):
 def test_offline_start_stuck_recycled(self):
  with patch.object(m,'real_state',return_value='offline'),patch.object(m,'wait_running',side_effect=['stuck','offline','running']),patch.object(m,'power') as p:
   self.assertTrue(m.ensure_running(BOT))
   self.assertEqual([c.args[1] for c in p.call_args_list],['start','stop','start'])
 def test_offline_start_stuck_recycle_fails_honest(self):
  with patch.object(m,'real_state',return_value='offline'),patch.object(m,'wait_running',side_effect=['stuck','offline','stuck']),patch.object(m,'power'):
   self.assertFalse(m.ensure_running(BOT))
 def test_offline_start_reaches_running_no_recycle(self):
  with patch.object(m,'real_state',return_value='offline'),patch.object(m,'wait_running',return_value='running'),patch.object(m,'power') as p:
   self.assertTrue(m.ensure_running(BOT))
   self.assertEqual([c.args[1] for c in p.call_args_list],['start'])

class NotInAccountTests(unittest.TestCase):
 def run_main(self, owned_ids, read_row_effect):
  account={'success':True,'userFound':True,'servers':[{'identifier':s} for s in owned_ids]}
  with patch.object(m,'EMAIL',EMAIL,create=True),patch.object(m,'read_json',return_value=account),patch.object(m,'discover',return_value=(SB,'key')),patch.object(m,'renew_one',return_value=True) as rn,patch.object(m,'read_row',side_effect=read_row_effect),patch.object(m,'ensure_running',return_value=True):
   return m.main(),rn
 def test_missing_from_list_row_exists_renews(self):
  rc,rn=self.run_main([BOT],[{'server_id':MC,'user_email':EMAIL,'status':'active'}])
  self.assertEqual(rc,0)
  self.assertIn(MC,[c.args[2] for c in rn.call_args_list])
 def test_removed_no_row_skips_without_failing(self):
  rc,rn=self.run_main([BOT],RuntimeError('renewal row not unique'))
  self.assertEqual(rc,0)
  self.assertNotIn(MC,[c.args[2] for c in rn.call_args_list])
 def test_row_of_other_email_skips(self):
  rc,rn=self.run_main([BOT],[{'server_id':MC,'user_email':'other@example.test','status':'active'}])
  self.assertEqual(rc,0)
  self.assertNotIn(MC,[c.args[2] for c in rn.call_args_list])
 def test_owned_server_still_renews_normally(self):
  rc,rn=self.run_main([BOT,MC],[{'server_id':MC,'user_email':EMAIL,'status':'active'}])
  self.assertEqual(rc,0)
  self.assertEqual([c.args[2] for c in rn.call_args_list],[MC,BOT])

if __name__=='__main__':unittest.main()

class ReadJsonRetryTests(unittest.TestCase):
 def test_retries_network_errors_then_succeeds(self):
  with patch.object(m,'get',side_effect=[TimeoutError('t'),TimeoutError('t'),(200,'{"ok":1}')]),patch.object(m.time,'sleep',lambda s:None):
   self.assertEqual(m.read_json('https://example.test'),{'ok':1})
 def test_raises_after_all_tries(self):
  with patch.object(m,'get',side_effect=TimeoutError('t')),patch.object(m.time,'sleep',lambda s:None):
   with self.assertRaises(TimeoutError): m.read_json('https://example.test',tries=3)
