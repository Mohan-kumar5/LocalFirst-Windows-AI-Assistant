"""Synthetic .docx packages and independent optional python-docx fixture."""
import io
import json
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from urllib.request import Request,urlopen
from unittest.mock import patch
from localfirst_docx import preview_docx,MAX_ZIP
from localfirst_core import LocalFirst
from localfirst_policy import PolicyError
from localfirst_server import LocalServer
from test_core import FakeModels

W="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R="http://schemas.openxmlformats.org/package/2006/relationships"
O="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT="http://schemas.openxmlformats.org/package/2006/content-types"
def doc(body):return f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>'
def p(text):return f'<w:p><w:r><w:t>{text}</w:t></w:r></w:p>'
def package(**updates):
    parts={"[Content_Types].xml":f'<Types xmlns="{CT}"><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
           "_rels/.rels":f'<Relationships xmlns="{R}"><Relationship Id="main" Type="{O}/officeDocument" Target="word/document.xml"/></Relationships>',
           "word/document.xml":doc(p("Tamil தமிழ்")+"<w:tbl><w:tr><w:tc>"+p("Table secret")+"</w:tc></w:tr></w:tbl>"+p("Visible second"))}
    parts.update(updates);b=io.BytesIO()
    with zipfile.ZipFile(b,"w",compression=zipfile.ZIP_DEFLATED) as z:
        for k,v in parts.items():z.writestr(k,v)
    return b.getvalue()
class DocxTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.project=self.root/"demo";self.project.mkdir()
        self.file=self.project/"report.docx";self.file.write_bytes(package())
        self.arg='{"file":"report.docx"}'
    def preview(self,**kwargs):return preview_docx(self.project,self.arg,**kwargs)
    def test_plain_body_only(self):
        text=self.preview()
        self.assertIn("Tamil தமிழ்",text);self.assertIn("Body block 3: Visible second",text)
        self.assertNotIn("Table secret",text)
        self.assertIn("not Word rendering",text)
    def test_direct_hidden_revisions_and_unsupported(self):
        body=p("safe")+'<w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>hidden words</w:t></w:r></w:p><w:p><w:ins><w:r><w:t>revision words</w:t></w:r></w:ins></w:p><w:p><w:sdt><w:sdtContent>'+p("content control")+'</w:sdtContent></w:sdt></w:p>'
        self.file.write_bytes(package(**{"word/document.xml":doc(body),"word/header1.xml":doc(p("header private"))}))
        text=self.preview();self.assertIn("safe",text)
        for v in ["hidden words","revision words","content control","header private"]:self.assertNotIn(v,text)
    def test_inherited_hidden_style(self):
        styles=f'<w:styles xmlns:w="{W}"><w:style w:type="paragraph" w:styleId="Base"><w:rPr><w:vanish/></w:rPr></w:style><w:style w:type="paragraph" w:styleId="Child"><w:basedOn w:val="Base"/></w:style></w:styles>'
        body=p("safe")+'<w:p><w:pPr><w:pStyle w:val="Child"/></w:pPr><w:r><w:t>inherited hidden</w:t></w:r></w:p>'
        self.file.write_bytes(package(**{"word/styles.xml":styles,"word/document.xml":doc(body)}))
        self.assertNotIn("inherited hidden",self.preview())
    def test_complex_field_refusal_even_spanning_paragraphs(self):
        body='<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r></w:p>'+p("field output")
        self.file.write_bytes(package(**{"word/document.xml":doc(body)}))
        with self.assertRaises(PolicyError):self.preview()
    def test_refuse_active_external_and_bad_xml(self):
        for additions in [{"word/vbaProject.bin":"x"},{"../escape.xml":"x"},
                          {"word/_rels/document.xml.rels":f'<Relationships xmlns="{R}"><Relationship Id="x" Type="{O}/hyperlink" TargetMode="External" Target="https://example.invalid"/></Relationships>'},
                          {"word/document.xml":f'<!DOCTYPE x [<!ENTITY a "x">]><w:document xmlns:w="{W}"><w:body>&a;</w:body></w:document>'},
                          {"_rels/.rels":f'<Relationships xmlns="{R}"><Relationship Id="main" Type="{O}/officeDocument" Target="else.xml"/></Relationships>'},
                          {"word/embeddings/a.bin":"x"},{"word/bomb.xml":"x"*500_000}]:
            self.file.write_bytes(package(**additions))
            with self.subTest(additions=list(additions)),self.assertRaises(PolicyError):self.preview()
    def test_path_secret_and_duplicate_arg(self):
        for arg in ['{"file":"../report.docx"}','{"file":"C:/report.docx"}','{"file":"report.docm"}','{"file":"report.docx","file":"other.docx"}','{"file":"report.docx","extra":true}']:
            with self.assertRaises(PolicyError):preview_docx(self.project,arg)
        self.file.rename(self.project/"passwords.docx")
        with self.assertRaises(PolicyError):preview_docx(self.project,'{"file":"passwords.docx"}')
        self.file.write_bytes(package(**{"word/document.xml":doc(p("password=abcdefghijklmnop"))}))
        with self.assertRaises(PolicyError):self.preview()
    def test_hardlink_and_size_limits(self):
        import os
        self.file.write_bytes(b"x"*(MAX_ZIP+1))
        with self.assertRaises(PolicyError):self.preview()
        other=self.root/"other.docx";other.write_bytes(package());self.file.unlink()
        try:os.link(other,self.file)
        except OSError:self.skipTest("Hardlinks unavailable")
        with self.assertRaises(PolicyError):self.preview()
    def test_preview_count_clip_and_stop(self):
        self.file.write_bytes(package(**{"word/document.xml":doc("".join(p(f"item {i} "+"ab"*150) for i in range(20)))}))
        text=self.preview()
        self.assertEqual(sum(x.startswith("Body block ") for x in text.splitlines()),12)
        self.assertIn("[truncated]",text);self.assertNotIn("item 12 ",text)
        with self.assertRaises(PolicyError):self.preview(should_continue=lambda:False)
    def test_real_loopback_never_model_or_remote(self):
        app=LocalFirst(self.root,FakeModels())
        with LocalServer(0,app) as server:
            t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            def call():
                data=json.dumps({"project":"demo","prompt":"/docx "+self.arg,"mode":"gateway","allow_remote":True}).encode()
                headers={"X-LocalFirst-Token":server.token,"Origin":server.origin,"Content-Type":"application/json"}
                with urlopen(Request(server.origin+"/api/chat",data=data,headers=headers),timeout=5) as r:return json.loads(r.read())
            try:
                good=call();self.assertTrue(good["ok"]);self.assertIn("Tamil தமிழ்",good["text"])
                self.assertEqual(good["route"],"local Word body preview");self.assertFalse(app.models.calls)
                self.assertTrue(app.plugin_preferences("docx-preview",False,0)["ok"])
                with patch("localfirst_core.preview_docx") as f:
                    self.assertFalse(call()["ok"]);f.assert_not_called()
            finally:server.shutdown();t.join(2)
    def test_independent_python_docx_if_available(self):
        try:from docx import Document
        except ImportError:self.skipTest("Optional independent fixture generator unavailable")
        d=Document();d.add_heading("Fixture heading",0);d.add_paragraph("Engineering தமிழ்")
        hidden=d.add_paragraph();hidden.add_run("hidden plain").font.hidden=True
        d.add_table(rows=1,cols=1).cell(0,0).text="Table private"
        d.save(self.file)
        got=self.preview();self.assertIn("Engineering தமிழ்",got)
        self.assertNotIn("hidden plain",got);self.assertNotIn("Table private",got)
        self.assertEqual(Document(self.file).paragraphs[1].text,"Engineering தமிழ்")

if __name__=="__main__":unittest.main()
