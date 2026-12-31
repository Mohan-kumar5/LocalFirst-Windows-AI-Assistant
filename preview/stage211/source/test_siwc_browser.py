"""Exact trusted handoff exercised with dummy coordinator, no OS or provider call."""
import unittest
from dataclasses import replace
from urllib.parse import urlsplit,parse_qsl,urlencode
from unittest.mock import Mock,patch
import test_siwc_coordinator as coord
from test_siwc_identity import HAVE_JOSE
from test_siwc_vault import HAVE_CRYPTO
from test_siwc_manual_transport import callback
from localfirst_siwc_coordinator import _prepare_native_operator_candidate,_ReviewedManualFlowCandidate
from localfirst_siwc_profiles import ProfileFlowError
from localfirst_siwc_browser import _windows_system_open

@unittest.skipUnless(HAVE_JOSE and HAVE_CRYPTO,'fixture crypto unavailable')
class BrowserHandoffTests(unittest.TestCase):
    def setUp(self):
        self.fixture=coord.CoordinatorTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.flow=self.fixture.flow;self.opener=Mock(return_value=True)
    def launch(self,start,**kw):
        args=dict(confirmed=True,plan_permission_confirmed=True,_fixture_opener=self.opener);args.update(kw)
        return self.flow.request_browser_handoff(start,**args)
    def test_exact_dynamic_and_returning_once(self):
        s=self.fixture.begin(3);self.assertEqual(self.launch(s),'browser_launch_requested')
        self.opener.assert_called_once_with(s.authorization_url)
        with self.assertRaises(ProfileFlowError):self.launch(s)
        self.fixture.prepare(s);callback(s,client='oaiapp_dummy_one');self.assertEqual(self.flow.finish(),'fixture_record_saved')
        s2=self.fixture.begin(3);self.assertEqual(self.launch(s2),'browser_launch_requested')
        q=dict(parse_qsl(urlsplit(s2.authorization_url).query));self.assertEqual(q['client_id'],'oaiapp_dummy_one');self.assertNotIn('agent_name_hint',q)
        self.assertEqual(self.opener.call_count,2)
    def test_wrong_uri_or_selection_never_open(self):
        s=self.fixture.begin()
        for t in (replace(s,slot=2),replace(s,redirect_uri='http://localhost:1234/auth/callback'),
            replace(s,authorization_url=s.authorization_url.replace('https://auth.openai.com','https://evil.invalid')),
            replace(s,authorization_url=s.authorization_url+'&state=duplicate'),
            replace(s,authorization_url=s.authorization_url+'#fragment')):
            with self.assertRaises(ProfileFlowError):self.launch(t)
        for kw in ({'confirmed':False},{'plan_permission_confirmed':False},{'active':lambda:False},{'_fixture_opener':None}):
            with self.assertRaises(ProfileFlowError):self.launch(s,**kw)
        self.opener.assert_not_called()
        self.flow.cancel()
        with self.assertRaises(ProfileFlowError):self.launch(s)
    def test_uncertain_native_request_consumes_attempt(self):
        s=self.fixture.begin();self.opener.side_effect=RuntimeError('dummy secret')
        with self.assertRaisesRegex(ProfileFlowError,'launch request refused'):self.launch(s)
        self.assertEqual(self.flow.pending_status(),'none')
        with self.assertRaises(ProfileFlowError):self.launch(s)
        self.assertEqual(self.opener.call_count,1)
        self.fixture.token_factory.assert_not_called()
    def test_callback_before_browser_and_registration_change(self):
        s=self.fixture.begin();callback(s,client='oaiapp_dummy_one')
        with self.assertRaises(ProfileFlowError):self.launch(s)
        self.flow.cancel()
        s=self.fixture.begin();self.fixture.enrollment.remember_pending(1,'oaiapp_other')
        with self.assertRaises(ProfileFlowError):self.launch(s)
        self.opener.assert_not_called()

@unittest.skipUnless(HAVE_JOSE and HAVE_CRYPTO,'synthetic crypto unavailable')
class AuthorizationUsageGateTests(unittest.TestCase):
    def setUp(self):
        from localfirst_siwc_usage import _ProtectedUsagePause
        from test_siwc_dispatch import UsageFixture
        from test_siwc_refresh import LeaseFixture
        from pathlib import Path
        self.f=coord.CoordinatorTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        root=Path(self.f.temp.name)
        self.f.vault._store=LeaseFixture(root/'profiles.bin')
        self.usage=_ProtectedUsagePause(self.f.enrollment.host(),UsageFixture(root/'usage.bin'),self.f.protect)
        self.usage.initialize_new_installation(confirmed=True);self.baseline=self.usage.status()
        self.f.flow._bind_authorization_usage(self.usage,self.baseline)
        self.opener=Mock(return_value=True)
    def launch(self,start):
        return self.f.flow.request_browser_handoff(start,confirmed=True,plan_permission_confirmed=True,_fixture_opener=self.opener)
    def test_pending_before_browser_refuses_without_reset(self):
        start=self.f.begin(2)
        with self.usage.lease():self.usage.begin()
        hold=self.usage.status()
        with self.assertRaises(ProfileFlowError):self.launch(start)
        self.opener.assert_not_called();self.f.token_factory.assert_not_called()
        self.assertEqual(self.usage.status(),hold);self.assertEqual(self.f.flow.pending_status(),'none')
    def test_pending_after_callback_refuses_exchange_and_preserves_hold(self):
        start=self.f.begin(2);self.launch(start);self.f.prepare(start);callback(start,client='oaiapp_dummy_one')
        with self.usage.lease():self.usage.begin()
        hold=self.usage.status()
        with self.assertRaises(ProfileFlowError):self.f.flow.finish()
        self.f.token_factory.assert_not_called();self.assertIsNone(self.f.vault.load_selected(2));self.assertEqual(self.usage.status(),hold)
        self.assertEqual(self.f.flow.pending_status(),'none')
    def test_busy_lease_and_successful_exact_slot(self):
        with self.usage.lease():
            with self.assertRaises(ProfileFlowError):self.f.begin(2)
        start=self.f.begin(2);self.assertEqual(self.launch(start),'browser_launch_requested')
        # Lease is NOT held across human callback wait.
        with self.usage.lease():self.assertEqual(self.usage.status(),self.baseline)
        self.f.prepare(start);callback(start,client='oaiapp_dummy_one')
        self.assertEqual(self.f.flow.finish(),'fixture_record_saved')
        self.assertIsNotNone(self.f.vault.load_selected(2));self.assertIsNone(self.f.vault.load_selected(1));self.assertEqual(self.usage.status(),self.baseline)
        self.f.token_factory.assert_called_once()
class NativeCompositionGateTests(unittest.TestCase):
    def test_default_native_disabled_before_storage_or_browser(self):
        with patch('localfirst_windows_vault._open_candidate') as store:
            with self.assertRaises(ProfileFlowError):_prepare_native_operator_candidate('ignored',slot=1)
            store.assert_not_called()
    def test_windows_system_browser_uses_exact_native_open_not_shell(self):
        with patch('localfirst_siwc_browser.os.name','nt'),patch('localfirst_siwc_browser.os.startfile',create=True) as launch:
            self.assertTrue(_windows_system_open('https://auth.openai.com/api/accounts/authorize?dummy'))
            launch.assert_called_once_with('https://auth.openai.com/api/accounts/authorize?dummy','open')
            with self.assertRaises(ProfileFlowError):_windows_system_open('https://evil.invalid/')
            self.assertEqual(launch.call_count,1)


    def test_backend_composition_requires_runtime_probe_not_assertion_flags(self):
        # Actual native runtime composition is unavailable in cloud.
        with self.assertRaises(ProfileFlowError):
            _prepare_native_operator_candidate('dummy',slot=1,operator_confirmed=True)
        self.assertFalse(hasattr(_ReviewedManualFlowCandidate,'_native_operator_prepared'))
