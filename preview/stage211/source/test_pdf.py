"""Synthetic static PDFs and isolated actual worker checks. Native Windows intentionally disabled."""
import json,tempfile,threading,unittest,subprocess
from pathlib import Path
from urllib.request import Request,urlopen
from unittest.mock import patch
from localfirst_pdf import preview_pdf,pdf_available
from localfirst_core import LocalFirst
from localfirst_policy import PolicyError
from localfirst_server import LocalServer
from test_core import FakeModels

def sample(text="Simple engineering text",catalog_extra="",page_extra=""):
    stream=f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("ascii")
    objects=[f"<< /Type /Catalog /Pages 2 0 R {catalog_extra} >>".encode(),
             b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
             f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R {page_extra} >>".encode(),
             b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
             b"<< /Length "+str(len(stream)).encode()+b" >>\nstream\n"+stream+b"\nendstream"]
    raw=b"%PDF-1.4\n";offsets=[]
    for i,obj in enumerate(objects,1):
        offsets.append(len(raw));raw+=str(i).encode()+b" 0 obj\n"+obj+b"\nendobj\n"
    xref=len(raw);raw+=b"xref\n0 6\n0000000000 65535 f \n"
    for offset in offsets:raw+=f"{offset:010d} 00000 n \n".encode()
    raw+=f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return raw

class PDFTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.root=Path(t.name);self.project=self.root/"demo";self.project.mkdir()
        self.file=self.project/"report.pdf";self.file.write_bytes(sample())
        self.arg='{"file":"report.pdf"}'
    def require_worker(self):
        if not pdf_available():self.skipTest("Optional reviewed POSIX PDF parser unavailable")
    def preview(self,**kw):return preview_pdf(self.project,self.arg,**kw)
    def test_unavailable_fails_before_read(self):
        with patch("localfirst_pdf.pdf_available",return_value=False),patch("localfirst_pdf.read_pdf") as read:
            with self.assertRaisesRegex(PolicyError,"Windows support is pending"):self.preview()
            read.assert_not_called()
    def test_real_static_text_and_no_file_change(self):
        self.require_worker();before=self.file.read_bytes()
        result=self.preview();self.assertIn("Page 1: Simple engineering text",result);self.assertIn("not rendered visibility or OCR",result)
        self.assertEqual(self.file.read_bytes(),before)
    def test_active_annotated_and_malformed_refusal(self):
        self.require_worker()
        for raw in [sample(catalog_extra="/OpenAction << /S /JavaScript /JS (alert) >>"),
                    sample(page_extra="/Annots []"),sample(catalog_extra="/Names << /EmbeddedFiles << >> >>"),b"bad pdf"]:
            self.file.write_bytes(raw)
            with self.assertRaises(PolicyError):self.preview()
    def test_secret_before_truncate(self):
        self.require_worker();self.file.write_bytes(sample("x"*1200+" password=abcdefghijklmnop"))
        with self.assertRaises(PolicyError):self.preview()
    def test_scope_and_hardlink_refused(self):
        self.require_worker()
        for arg in ['{"file":"../report.pdf"}','{"file":"report.pdf","file":"other.pdf"}','{"file":"report.exe"}']:
            with self.assertRaises(PolicyError):preview_pdf(self.project,arg)
        import os
        outside=self.root/"outside.pdf";outside.write_bytes(sample());self.file.unlink()
        try:os.link(outside,self.file)
        except OSError:self.skipTest("Hardlinks unavailable")
        with self.assertRaises(PolicyError):self.preview()
    def test_timeout_invalid_and_stale_response(self):
        with patch("localfirst_pdf.pdf_available",return_value=True):
            with patch("localfirst_pdf.subprocess.run",side_effect=subprocess.TimeoutExpired("worker",6)):
                with self.assertRaisesRegex(PolicyError,"timed out"):self.preview()
            for response in [b'{"ok":true,"pages":1,"text":["x"],"extra":"bad"}',b'{"ok":true,"pages":8,"text":["x"]}',b'bad']:
                with patch("localfirst_pdf.subprocess.run",return_value=subprocess.CompletedProcess([],0,response)):
                    with self.assertRaises(PolicyError):self.preview()
            with patch("localfirst_pdf.subprocess.run",return_value=subprocess.CompletedProcess([],0,b'{"ok":true,"pages":1,"text":["x"]}')):
                states=iter([True,True,False])
                with self.assertRaisesRegex(PolicyError,"stopped"):self.preview(should_continue=lambda:next(states))
    def test_real_loopback_and_disable(self):
        self.require_worker();models=FakeModels();app=LocalFirst(self.root,models)
        with LocalServer(0,app) as server:
            t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            def call():
                data=json.dumps({"project":"demo","prompt":"/pdf "+self.arg,"mode":"gateway","allow_remote":True}).encode()
                with urlopen(Request(server.origin+"/api/chat",data=data,headers={"X-LocalFirst-Token":server.token,"Origin":server.origin,"Content-Type":"application/json"}),timeout=12) as r:return json.loads(r.read())
            try:
                result=call();self.assertTrue(result["ok"],result);self.assertIn("Simple engineering text",result["text"])
                self.assertEqual(result["route"],"local PDF text preview");self.assertFalse(models.calls)
                self.assertTrue(app.plugin_preferences("pdf-preview",False,0)["ok"])
                with patch("localfirst_core.preview_pdf") as preview:
                    self.assertFalse(call()["ok"]);preview.assert_not_called()
            finally:server.shutdown();t.join(2)
    def test_independent_reportlab_and_encryption(self):
        self.require_worker()
        try:from reportlab.pdfgen.canvas import Canvas
        except ImportError:self.skipTest("Optional ReportLab fixture generator unavailable")
        from pypdf import PdfReader,PdfWriter
        c=Canvas(str(self.file),pageCompression=0);c.drawString(72,720,"Independent report");c.showPage();c.save()
        self.assertIn("Independent report",self.preview())
        w=PdfWriter();w.add_page(PdfReader(self.file).pages[0]);w.encrypt("test password")
        w.write(self.file)
        with self.assertRaises(PolicyError):self.preview()
if __name__=="__main__":unittest.main()
