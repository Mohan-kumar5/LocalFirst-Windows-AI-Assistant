"""Actual local benchmark path and adversarial NDJSON benchmark collector tests."""
import json,threading,unittest
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from benchmark_hover_fixture_quality import run_fixture
from benchmark_hover_chat_quality import execute_case,PROMPTS

class FixtureQuality(unittest.TestCase):
    def test_actual_authenticated_six_prompts_and_failure_states(self):
        result=run_fixture();self.assertTrue(result['synthetic_only']);self.assertEqual(result['provider_requests'],0)
        summary=result['complete_fixture'];self.assertEqual(summary['case_count'],6);self.assertEqual(summary['completed'],6)
        byname={r['case']:r for r in summary['cases']}
        self.assertEqual(byname['simple']['objective'],'pass')
        self.assertIn('numeric-only pass',byname['tamil']['objective'])
        self.assertIn('numeric-only pass',byname['mixed']['objective'])
        self.assertIn('manual review',byname['dwt']['objective'])
        self.assertGreater(byname['dwt']['visible_chars'],7000)
        self.assertIn('Human review',byname['no_documents']['manual_rubric'])
        faults=[x['cases'][0] for x in result['fault_fixtures']]
        self.assertEqual([x['complete'] for x in faults],[False]*4)
        self.assertEqual([x['partial_preserved'] for x in faults],[True,True,False,False])
        self.assertEqual([x['finish_reason'] for x in faults[:2]],['length','missing_final'])
        self.assertEqual(faults[-1]['task_state'],'cancelled')
        self.assertEqual(len(result['actual_local_http_calls']),10)
    def test_collector_rejects_trailing_and_invalid_envelopes(self):
        final=b'{"type":"final","result":{"ok":true,"text":"4"}}\n'
        delta=b'{"type":"delta","text":"4"}\n'
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                self.send_response(200);self.send_header('Content-Type','application/x-ndjson');self.end_headers();self.wfile.write(self.server.payload)
        with ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
            worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
            try:
                origin='http://127.0.0.1:'+str(server.server_port)
                server.payload=delta+final;self.assertTrue(execute_case(origin,'synthetic','simple')['complete'])
                for payload in (delta+final+delta,delta+final+final,delta+final.rstrip(),delta+b'{"type":"final","type":"final","result":{"ok":true,"text":"4"}}\n',delta+b'{"type":"final","result":{"ok":true,"text":"5"}}\n',delta,delta+b'{bad\n'):
                    server.payload=payload;c=execute_case(origin,'synthetic','simple')
                    self.assertFalse(c['complete']);self.assertIsNone(c['final']);self.assertEqual(c['visible_text'],'4');self.assertIsNotNone(c['transport_error'])
                self.assertIsNotNone(execute_case('https://example.invalid','synthetic','simple')['transport_error'])
            finally:server.shutdown();worker.join(2)
if __name__=='__main__':unittest.main()
