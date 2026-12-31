"""Synthetic and independent ordinary PPTX fixtures; no model/network/file writes by preview."""
import io,json,tempfile,threading,unittest,zipfile
from pathlib import Path
from urllib.request import Request,urlopen
from unittest.mock import patch
from localfirst_core import LocalFirst
from localfirst_policy import PolicyError
from localfirst_pptx import preview_pptx
from localfirst_server import LocalServer
from test_core import FakeModels

P="http://schemas.openxmlformats.org/presentationml/2006/main"
A="http://schemas.openxmlformats.org/drawingml/2006/main"
O="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
R="http://schemas.openxmlformats.org/package/2006/relationships"
CT="http://schemas.openxmlformats.org/package/2006/content-types"
def rels(rows):
    return f'<Relationships xmlns="{R}">'+''.join(f'<Relationship Id="{i}" Type="{O}/{kind}" Target="{t}"/>' for i,kind,t in rows)+'</Relationships>'
def slide(body,show='1'):
    return f'<p:sld xmlns:p="{P}" xmlns:a="{A}" show="{show}"><p:cSld><p:spTree>{body}</p:spTree></p:cSld></p:sld>'
def shape(text,hidden='0'):
    return f'<p:sp><p:nvSpPr><p:cNvPr id="1" name="shape" hidden="{hidden}"/></p:nvSpPr><p:txBody><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:txBody></p:sp>'
def presentation(ids):
    return f'<p:presentation xmlns:p="{P}" xmlns:r="{O}"><p:sldIdLst>'+''.join(f'<p:sldId id="{n}" r:id="{rid}"/>' for n,rid in ids)+'</p:sldIdLst></p:presentation>'
def package(**updates):
    types=f'<Types xmlns="{CT}"><Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
    for n in (1,2,3):types+=f'<Override PartName="/ppt/slides/slide{n}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
    parts={"[Content_Types].xml":types+"</Types>","_rels/.rels":rels([("main","officeDocument","ppt/presentation.xml")]),
           "ppt/presentation.xml":presentation([(256,"two"),(257,"one"),(258,"three")]),
           "ppt/_rels/presentation.xml.rels":rels([("one","slide","slides/slide1.xml"),("two","slide","slides/slide2.xml"),("three","slide","slides/slide3.xml")]),
           "ppt/slides/slide1.xml":slide(shape("Hidden slide"),"0"),
           "ppt/slides/slide2.xml":slide(shape("Engineering தமிழ்")+shape("Hidden shape","1")+f'<p:grpSp>{shape("Grouped words")}</p:grpSp>'),
           "ppt/slides/slide3.xml":slide(shape("Last slide")),
           "ppt/notesSlides/notesSlide1.xml":"<notes>Notes confidential</notes>"}
    parts.update(updates);b=io.BytesIO()
    with zipfile.ZipFile(b,"w",compression=zipfile.ZIP_DEFLATED) as z:
        for k,v in parts.items():z.writestr(k,v)
    return b.getvalue()
class PPTXTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.root=Path(t.name);self.project=self.root/"demo";self.project.mkdir()
        self.file=self.project/"slides.pptx";self.file.write_bytes(package())
        self.arg='{"file":"slides.pptx"}'
    def preview(self,**kw):return preview_pptx(self.project,self.arg,**kw)
    def test_real_order_hidden_shapes_notes_group_excluded(self):
        before=self.file.read_bytes();r=self.preview()
        self.assertIn("Slide 1:\nEngineering தமிழ்",r);self.assertIn("Slide 3:\nLast slide",r)
        self.assertIn("2 previewed, 1 explicitly hidden slides omitted, 3 total",r)
        for v in ("Hidden slide","Hidden shape","Grouped words","Notes confidential","Slide 2:"):
            self.assertNotIn(v,r)
        self.assertEqual(self.file.read_bytes(),before)
    def test_refuse_active_external_traversal_and_malformed(self):
        for updates in [
            {"ppt/vbaProject.bin":"x"},{"ppt/embeddings/ole.bin":"x"},{"../escape":"x"},
            {"ppt/slides/_rels/slide2.xml.rels":f'<Relationships xmlns="{R}"><Relationship Id="x" Type="{O}/hyperlink" Target="https://example.invalid" TargetMode="External"/></Relationships>'},
            {"ppt/slides/slide2.xml":f'<!DOCTYPE x [<!ENTITY a "x">]><p:sld xmlns:p="{P}">&a;</p:sld>'},
            {"ppt/_rels/presentation.xml.rels":rels([("two","slide","../slide2.xml"),("one","slide","slides/slide1.xml"),("three","slide","slides/slide3.xml")])},
            {"ppt/presentation.xml":presentation([(256,"two"),(257,"two")])},
            {"ppt/slides/slide2.xml":slide(shape("weird"),"maybe")},
            {"ppt/bomb.xml":"z"*500000}]:
            self.file.write_bytes(package(**updates))
            with self.subTest(updates=list(updates)),self.assertRaises(PolicyError):self.preview()
    def test_sensitive_and_path_and_arguments(self):
        for q in ('{"file":"../slides.pptx"}','{"file":"slides.pptm"}','{"file":"slides.pptx","file":"other.pptx"}','{"file":"slides.pptx","extra":true}'):
            with self.assertRaises(PolicyError):preview_pptx(self.project,q)
        self.file.write_bytes(package(**{"ppt/slides/slide2.xml":slide(shape("password=abcdefghijklmnop"))}))
        with self.assertRaises(PolicyError):self.preview()
    def test_line_limits_hidden_runs_and_stop(self):
        body=shape("a"*300)+''.join(shape(f"line {i}") for i in range(12))
        body+='<p:sp><p:nvSpPr><p:cNvPr id="1" name="no"/></p:nvSpPr><p:txBody><a:p><a:r><a:rPr><a:noFill/></a:rPr><a:t>invisible text</a:t></a:r></a:p></p:txBody></p:sp>'
        self.file.write_bytes(package(**{"ppt/slides/slide2.xml":slide(body)}))
        r=self.preview();self.assertIn("[truncated]",r);self.assertNotIn("line 7",r);self.assertNotIn("invisible text",r)
        with self.assertRaises(PolicyError):self.preview(should_continue=lambda:False)
        self.file.write_bytes(package(**{"ppt/slides/slide2.xml":slide(body[body.index('<p:sp><p:nvSpPr><p:cNvPr id="1" name="no"'):])}))
        self.assertNotIn("invisible text",self.preview())
    def test_case_duplicate_archive_member_and_hardlink_refused(self):
        self.file.write_bytes(package(**{"PPT/slides/SLIDE2.xml":slide(shape("duplicate"))}))
        with self.assertRaises(PolicyError):self.preview()
        import os
        self.file.unlink()
        outside=self.root/"outside.pptx";outside.write_bytes(package())
        try:os.link(outside,self.file)
        except OSError:self.skipTest("Hardlinks unavailable")
        with self.assertRaises(PolicyError):self.preview()
    def test_fields_and_explicit_no_fill_not_returned(self):
        changed=shape("plain")+'<p:sp><p:nvSpPr><p:cNvPr id="2" name="field"/></p:nvSpPr><p:txBody><a:p><a:fld><a:t>field private</a:t></a:fld></a:p></p:txBody></p:sp>'
        self.file.write_bytes(package(**{"ppt/slides/slide2.xml":slide(changed)}))
        result=self.preview();self.assertIn("plain",result);self.assertNotIn("field private",result)
    def test_real_loopback_and_plugin_revocation(self):
        models=FakeModels();app=LocalFirst(self.root,models)
        with LocalServer(0,app) as server:
            t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            def call():
                data=json.dumps({"project":"demo","prompt":"/pptx "+self.arg,"mode":"gateway","allow_remote":True}).encode()
                with urlopen(Request(server.origin+"/api/chat",data=data,headers={"X-LocalFirst-Token":server.token,"Origin":server.origin,"Content-Type":"application/json"}),timeout=5) as r:
                    return json.loads(r.read())
            try:
                got=call();self.assertTrue(got["ok"]);self.assertEqual(got["route"],"local PowerPoint text preview");self.assertIn("Engineering தமிழ்",got["text"])
                self.assertTrue(app.plugin_preferences("pptx-preview",False,0)["ok"])
                with patch("localfirst_core.preview_pptx") as preview:
                    self.assertFalse(call()["ok"]);preview.assert_not_called()
                self.assertFalse(models.calls)
            finally:server.shutdown();t.join(2)
    def test_independent_python_pptx_if_available(self):
        try:from pptx import Presentation
        except ImportError:self.skipTest("Optional independent fixture generator unavailable")
        p=Presentation();s=p.slides.add_slide(p.slide_layouts[0]);s.shapes.title.text="Engineering தமிழ்"
        s.placeholders[1].text="Verified slide text"
        h=p.slides.add_slide(p.slide_layouts[0]);h.shapes.title.text="Hidden slide";h._element.set("show","0")
        p.save(self.file)
        result=self.preview();self.assertIn("Engineering தமிழ்",result);self.assertIn("Verified slide text",result);self.assertNotIn("Hidden slide",result)
        self.assertEqual(Presentation(self.file).slides[0].shapes.title.text,"Engineering தமிழ்")

if __name__=="__main__":unittest.main()
