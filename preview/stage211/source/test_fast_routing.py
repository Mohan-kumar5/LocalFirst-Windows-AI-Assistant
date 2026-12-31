"""Fast deterministic routing must not consult a model or hijack complex tasks."""
import tempfile,unittest
from pathlib import Path
from localfirst_core import LocalFirst,fast_arithmetic,fast_app_request
from test_core import FakeModels

class FastRoutingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();root=Path(self.tmp.name);(root/'demo'/'notes').mkdir(parents=True)
        self.model=FakeModels();self.opened=[];self.app=LocalFirst(root,self.model,launcher=lambda app:self.opened.append(app))
    def tearDown(self):self.tmp.cleanup()
    def test_fast_arithmetic_no_model(self):
        cases={'What is 17 times 23?':'391','what is 17 × 23?':'391','calculate 9+8':'17',
               'what is 12 divided by 4?':'3.0','what is -5 minus -2?':'-3',
               '19*23=':'437','what is 0.5 plus 0.25?':'0.75'}
        for prompt,answer in cases.items():
            r=self.app.chat('demo',prompt,'auto',True);self.assertTrue(r['ok'],r)
            self.assertEqual(r['route'],'local calculator');self.assertEqual(r['text'],answer)
        self.assertEqual(self.model.calls,[])
    def test_complex_or_ambiguous_not_calculator(self):
        for prompt in ('Calculate the effect of motor harmonics','What is electrical power?','2024-2028','compare 3+5 versus 9',
                       'what is os.system(1)?'):
            self.assertIsNone(fast_arithmetic(prompt))
            r=self.app.chat('demo',prompt,'auto',False);self.assertTrue(r['ok'],r);self.assertEqual(r['route'],'local')
        self.assertEqual(len(self.model.calls),5)
    def test_unit_conversion_deterministic_and_no_model(self):
        for prompt in ("what is 10 kW in watts?","/convert 10 kW to W","Convert 10 kW to W"):
            result=self.app.chat("demo",prompt,"auto",True)
            self.assertEqual(result["text"],"10 kW = 10000 W")
            self.assertEqual(result["route"],"local unit conversion")
            self.assertTrue(result["ok"])
        for prompt in ("convert 2 kW to kVA","/convert 2 MW to mw"):
            self.assertFalse(self.app.chat("demo",prompt,"gateway",True)["ok"])
        self.assertEqual(self.model.calls,[])
        self.app.stop()
        self.assertFalse(self.app.chat("demo","convert 10 kW to W")["ok"])
    def test_arithmetic_bounds_still_enforced(self):
        for prompt in ('what is 2**1000000?','what is 1/0?'):
            r=self.app.chat('demo',prompt,'auto',True);self.assertFalse(r['ok']);self.assertFalse(self.model.calls)
    def test_exact_natural_app_commands_propose_only(self):
        for prompt,app in [('Open Calculator','calculator'),('Please open notepad','notepad'),
                ('calculator open pannunga','calculator'),('notepad open பண்ணுங்க','notepad'),
                ('கால்குலேட்டரை திற.','calculator'),('launch notepad','notepad')]:
            self.assertEqual(fast_app_request(prompt),app)
            result=self.app.chat('demo',prompt,'auto',True)
            self.assertEqual(result['route'],'approval required');self.assertEqual(result['proposal']['payload'],{'app':app})
            self.assertEqual(self.opened,[]);self.assertEqual(self.model.calls,[])
            p=result['proposal'];self.app.approve('demo',p['id'],p['digest'],False)
        self.assertEqual(self.opened,[])
    def test_ambiguous_negated_partial_and_untrusted_action_text_not_fast_path(self):
        cases=['open','open calc','open calculator?','do not open calculator','open calculator and notepad',
               'open calculator then close it','"open calculator"','open calculator\nopen notepad',
               'open calculator\n','open\tcalculator','open calculator..','open calculator; quit',
               'open powershell','open C:\\Windows\\calc.exe','open calculator if needed',
               'what happens if I open calculator','please open calculator later']
        for prompt in cases:
            with self.subTest(prompt=prompt):
                self.assertIsNone(fast_app_request(prompt))
                r=self.app.chat('demo',prompt,'offline');self.assertNotIn('proposal',r)
        for malformed in [None,True,{'app':'calculator'},'x'*101]:
            self.assertIsNone(fast_app_request(malformed))
        self.assertEqual(self.opened,[]);self.assertEqual(self.model.calls,[])
    def test_natural_app_approval_consumed_and_truthful(self):
        p=self.app.chat('demo','open calculator','auto',True)['proposal']
        self.assertFalse(self.app.approve('demo',p['id'],'invalid',True)['ok'])
        r=self.app.approve('demo',p['id'],p['digest'],True)
        self.assertTrue(r['ok']);self.assertEqual(r['route'],'approved app launch request')
        self.assertIn('window not independently verified',r['text']);self.assertNotIn('postcondition',r)
        self.assertFalse(self.app.approve('demo',p['id'],p['digest'],True)['ok'])
        self.assertEqual(self.opened,['calculator']);self.assertEqual(self.model.calls,[])
    def test_natural_app_canceled_stop_and_plugin_revoked(self):
        p=self.app.chat('demo','open notepad')['proposal']
        self.assertTrue(self.app.plugin_preferences('app-launcher',False,0)['ok'])
        self.assertFalse(self.app.approve('demo',p['id'],p['digest'],True)['ok'])
        self.assertFalse(self.app.chat('demo','open calculator','auto',True)['ok'])
        self.assertTrue(self.app.plugin_preferences('app-launcher',True,1)['ok'])
        p=self.app.chat('demo','open notepad')['proposal'];self.app.stop();self.app.resume()
        self.assertFalse(self.app.approve('demo',p['id'],p['digest'],True)['ok'])
        self.assertEqual(self.opened,[]);self.assertEqual(self.model.calls,[])
    def test_uncertain_launch_no_retry(self):
        def failing(app):
            self.opened.append(app)
            raise OSError("simulated partial launch")
        self.app.launcher=failing;p=self.app.chat('demo','open calculator')['proposal']
        r=self.app.approve('demo',p['id'],p['digest'],True)
        self.assertFalse(r['ok']);self.assertIn('unconfirmed',r['text'])
        self.assertFalse(self.app.approve('demo',p['id'],p['digest'],True)['ok'])
        self.assertEqual(self.opened,['calculator'])
if __name__=='__main__':unittest.main()
