import importlib.util, time, unittest
from pathlib import Path
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('acore', str(Path(__file__).with_name('renew_acorehost.py')))
a = importlib.util.module_from_spec(spec); spec.loader.exec_module(a)
class TestAcore(unittest.TestCase):
 def test_unknown_expiry_tries_renew_once(self):
  with patch.object(a,'req',return_value=(422,{'error':'Renewal is available when less than 8 hours remain'})) as req:
   self.assertEqual(a.renew_server('id',None),(True,'not_due'));req.assert_called_once()
 def test_server_window_controls_renewal(self):
  with patch.object(a,'req',return_value=(422,{'error':'Renewal is available when less than 8 hours remain'})) as req:
   self.assertEqual(a.renew_server('id',time.time()+60*3600),(True,'not_due'));req.assert_called_once()
 def test_accepted_without_expiry_counts_renewed(self):
  with patch.object(a,'req',return_value=(200,{'renewed':True})),patch.object(a.time,'sleep'),patch.object(a,'get_details',return_value={}):
   self.assertEqual(a.renew_server('id',None),(True,'renewed_unverified'))
 def test_confirm_expiry(self):
  now=time.time()
  with patch.object(a,'req',return_value=(200,{'renewed':True})),patch.object(a.time,'sleep'),patch.object(a,'get_details',return_value={'plan_expires_at':now+7200}):
   self.assertEqual(a.renew_server('id',now+3600),(True,'renewed'))
  with patch.object(a,'req',return_value=(200,{'renewed':True})),patch.object(a.time,'sleep'),patch.object(a,'get_details',return_value={}):
   self.assertEqual(a.renew_server('id',now+3600),(True,'renewed_unverified'))
 def test_starting_counts_nonstopped_no_restart(self):
  with patch.object(a,'get_state',return_value=('starting',500,100)), patch.object(a,'wait_running') as wait, patch.object(a,'req') as req:
   self.assertTrue(a.ensure_running('id',False));req.assert_not_called();wait.assert_not_called()
 def test_starting_suspended_disagreement_fails(self):
  with patch.object(a,'get_state',return_value=('starting',500,100)), patch.object(a,'req') as req:
   self.assertFalse(a.ensure_running('id',True));req.assert_not_called()
 def test_wait_accepts_starting_without_claiming_running(self):
  with patch.object(a,'get_state',return_value=('starting',500,100)),patch.object(a.time,'sleep'):
   self.assertTrue(a.wait_running('id',seconds=10))
 def test_offline_still_tries_start(self):
  with patch.object(a,'get_state',return_value=('offline',0,0)), patch.object(a,'wait_running',return_value=True), patch.object(a,'req',return_value=(200,{})) as req:
   self.assertTrue(a.ensure_running('id',False));self.assertEqual(req.call_args.kwargs['body'],{'server':'id'})
 def test_no_repeat_when_transfer(self):
  with patch.object(a,'get_state',return_value=('offline',0,0)),patch.object(a,'wait_running',return_value=False),patch.object(a,'req',return_value=(422,{'message':'Wait for the storage transfer'})) as req:
   self.assertEqual(a.ensure_running('id',False),'pending');req.assert_called_once()
 def test_suspended_409_classified(self):
  with patch.object(a,'req',return_value=(409,{'errors':['server is suspended']})):
   self.assertEqual(a.get_state('id'),('suspended',0,0))
 def test_other_409_not_assumed_suspended(self):
  with patch.object(a,'req',return_value=(409,{'error':'node unavailable'})):
   self.assertEqual(a.get_state('id'),('?',0,0))
 def test_suspended_start_once_even_when_expiry_unknown(self):
  with patch.object(a,'get_state',return_value=('suspended',0,0)),patch.object(a,'wait_running') as wait,patch.object(a,'req',return_value=(422,{'message':'Wait for the storage transfer to finish before starting'})) as req:
   self.assertEqual(a.ensure_running('id',True),'pending');req.assert_called_once();wait.assert_not_called()
 def test_transfer_pending_counts_as_pass(self):
  # 2026-12-18 实证场景：restore 后存储转移进行中，启动被站点要求等待；
  # renew 未到窗口（not_due）+ transfer pending → 本回合按通过计，不误报
  with patch.object(a,'get_details',return_value={}),patch.object(a,'get_state',return_value=('offline',0,0)),patch.object(a,'wait_running',return_value=False),patch.object(a,'req',return_value=(422,{'message':'Wait for the storage transfer to finish before starting'})) as req:
   ok,row,pending=a.inspect_server({'uuid':'1','name':'nice'});self.assertTrue(ok);self.assertTrue(pending)
 def test_disagreement_does_not_start(self):
  with patch.object(a,'get_state',return_value=('suspended',0,0)),patch.object(a,'req') as req:
   self.assertFalse(a.ensure_running('id',False));req.assert_not_called()
 def test_unknown_expiry_still_checks_and_renew_then_restore(self):
  with patch.object(a,'get_details',return_value={}), patch.object(a,'ensure_running',return_value=True) as start,patch.object(a,'req',side_effect=[(422,{'error':'server is suspended'}),(200,{})]) as req:
   ok,row,pending=a.inspect_server({'uuid':'1','is_suspended':True});self.assertTrue(ok);self.assertTrue(pending);start.assert_called_once();self.assertTrue(req.call_args_list[0].args[0].endswith('/renew'));self.assertTrue(req.call_args_list[1].args[0].endswith('/restore'))
 def test_count_once(self):
  with patch.object(a,'req',return_value=(200,{'servers':{'data':[{'uuid':'1'},{'uuid':'2'}]}})),patch.object(a,'inspect_server',side_effect=[(True,('1',),False),(False,('2',),False)]):
   ok,total,rows=a.pass_once();self.assertEqual((ok,total,len(rows)),(1,2,2))
if __name__=='__main__': unittest.main()
