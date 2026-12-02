import datetime as dt
import unittest
from unittest.mock import Mock, patch
import renew_arkya as a
UTC = dt.timezone.utc
NOW = dt.datetime(2026,12,2,12,0,tzinfo=UTC)
ID='ef0897ab-919d-4f82-ad72-a178d5aaa6e7'
def res(expires='2026-12-08T12:00:00Z', renewable='2026-12-02T11:00:00Z', state='running'):
    return {'id':ID,'status':'ACTIVE','pricing':{'isFree':True,'freeExpiresAt':expires,'freeRenewableAt':renewable},'power':{'state':state},'capabilities':['powerSignals']}

class Tests(unittest.TestCase):
    def test_timestamp(self):
        self.assertEqual(a.timestamp('2026-12-08T12:00:00Z').tzinfo, UTC)
        with self.assertRaises(ValueError):a.timestamp('2026-12-08T12:00:00')
    @patch.object(a,'now',return_value=NOW)
    def test_unopened_no_mutation(self, *_):
        api=Mock();d=res(renewable='2026-12-03T11:00:00Z');a.check_and_renew(api,ID,d);api.post_once.assert_not_called()
    @patch.object(a,'now',return_value=NOW)
    def test_window_late_fails(self, *_):
        api=Mock();d=res(expires='2026-12-03T09:00:00Z',renewable='2026-12-03T10:00:00Z')
        with self.assertRaises(RuntimeError):a.check_and_renew(api,ID,d)
        api.post_once.assert_not_called()
    @patch.object(a,'now',return_value=NOW)
    def test_verified(self, *_):
        api=Mock();api.post_once.return_value=201;api.resource.return_value=res(expires='2026-12-09T12:00:00Z');a.check_and_renew(api,ID,res());api.post_once.assert_called_once()
    @patch.object(a.time,'sleep',return_value=None)
    @patch.object(a,'now',return_value=NOW)
    def test_http_201_no_expiry_change_fails(self,*_):
        api=Mock();api.post_once.return_value=201;api.resource.return_value=res()
        with self.assertRaises(RuntimeError):a.check_and_renew(api,ID,res())
        api.post_once.assert_called_once()
    @patch.object(a,'now',return_value=NOW)
    def test_unknown_post_but_real_increase_passes(self,*_):
        api=Mock();api.post_once.return_value=None;api.resource.return_value=res(expires='2026-12-09T12:00:00Z');a.check_and_renew(api,ID,res());api.post_once.assert_called_once()
    @patch.object(a.time,'sleep',return_value=None)
    @patch.object(a,'now',return_value=NOW)
    def test_rate_limit_buffer_and_urgent(self,*_):
        api=Mock();api.post_once.return_value=429;api.resource.return_value=res();a.check_and_renew(api,ID,res())
        urgent=res(expires='2026-12-03T08:00:00Z');api.resource.return_value=urgent
        with self.assertRaises(RuntimeError):a.check_and_renew(api,ID,urgent)
    def test_running_no_start(self):
        api=Mock();api.resource.return_value=res();a.ensure_running(api,ID);api.post_once.assert_not_called()
    @patch.object(a.time,'sleep',return_value=None)
    def test_stopped_start_verified(self,*_):
        api=Mock();api.resource.side_effect=[res(state='stopped'),res(state='running')];api.post_once.return_value=200;a.ensure_running(api,ID);api.post_once.assert_called_once_with('/api/resources/'+ID+'/power',{'signal':'start'})
    def test_unknown_state_not_started(self):
        api=Mock();api.resource.return_value=res(state='unknown')
        with self.assertRaises(RuntimeError):a.ensure_running(api,ID)
        api.post_once.assert_not_called()
    @patch.object(a,'ensure_running')
    @patch.object(a,'check_and_renew',side_effect=RuntimeError('bad renewal'))
    def test_power_checked_after_renewal_failure(self,renew,power):
        api=Mock();api.get.return_value={'items':[{'id':ID,'isFree':True,'family':'GAME','rangeCode':'AGS'}]};api.resource.return_value=res()
        with self.assertRaises(RuntimeError):a.run(api)
        power.assert_called_once()
if __name__=='__main__':unittest.main()
