"""Bounded local spreadsheet preview tests with synthetic workbook bytes."""
import io
import json
import tempfile
import unittest
import zipfile
import threading
from pathlib import Path
from urllib.request import Request,urlopen
from unittest.mock import patch
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from localfirst_xlsx import preview_xlsx,MAX_ZIP
from localfirst_policy import PolicyError
from test_core import FakeModels

S="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R="http://schemas.openxmlformats.org/package/2006/relationships"
O="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT="http://schemas.openxmlformats.org/package/2006/content-types"
def package(**changes):
    parts={
        "[Content_Types].xml":f'<Types xmlns="{CT}"><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/></Types>',
        "xl/workbook.xml":f'<workbook xmlns="{S}" xmlns:r="{O}"><sheets><sheet name="Results" sheetId="1" r:id="rId1"/><sheet name="Hidden name" state="hidden" sheetId="2" r:id="rId2"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels":f'<Relationships xmlns="{R}"><Relationship Id="rId1" Type="{O}/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="{O}/worksheet" Target="worksheets/sheet2.xml"/></Relationships>',
        "xl/sharedStrings.xml":f'<sst xmlns="{S}"><si><t>Tamil தமிழ்</t></si></sst>',
        "xl/worksheets/sheet1.xml":f'<worksheet xmlns="{S}"><cols><col min="3" max="3" hidden="1"/></cols><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1"><v>24.5</v></c><c r="C1" t="inlineStr"><is><t>Hidden contents</t></is></c><c r="D1"><f>SUM(B1,B1)</f><v>49</v></c></row><row r="2" hidden="1"><c r="A2" t="inlineStr"><is><t>Hidden row</t></is></c></row><row r="3"><c r="A3" t="inlineStr"><is><t>Visible</t></is></c><c r="B3" t="b"><v>1</v></c></row></sheetData></worksheet>',
        "xl/worksheets/sheet2.xml":f'<worksheet xmlns="{S}"><sheetData><row r="1"><c r="A1"><v>888</v></c></row></sheetData></worksheet>',
    }
    parts.update(changes)
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,"w",compression=zipfile.ZIP_DEFLATED) as z:
        for k,v in parts.items():z.writestr(k,v)
    return buffer.getvalue()

class XLSXTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.project=self.root/"demo";self.project.mkdir()
        self.file=self.project/"report.xlsx";self.file.write_bytes(package())
        self.arg='{"file":"report.xlsx","sheet":1}'
    def run_preview(self,**kwargs):return preview_xlsx(self.project,self.arg,**kwargs)
    def test_visible_only_no_formulas_or_cached_values(self):
        result=self.run_preview()
        self.assertIn("Visible sheet 1 of 1: Results",result)
        self.assertIn("Tamil தமிழ்",result);self.assertIn('"B": "24.5"',result)
        self.assertIn("[formula not evaluated]",result)
        self.assertIn("Row 3",result);self.assertNotIn("Row 2:",result)
        for denied in ("Hidden row","Hidden contents","Hidden name","SUM(","49","888"):
            self.assertNotIn(denied,result)
    def test_hidden_sheet_not_selectable(self):
        with self.assertRaises(PolicyError):
            preview_xlsx(self.project,'{"file":"report.xlsx","sheet":2}')
    def test_bad_request_paths_and_duplicates(self):
        for request in ('{"file":"../report.xlsx","sheet":1}','{"file":"C:/report.xlsx","sheet":1}',
                        '{"file":"report.xlsm","sheet":1}','{"file":"report.xlsx","sheet":true}',
                        '{"file":"report.xlsx","sheet":1,"sheet":2}','{"file":"report.xlsx","sheet":1,"extra":true}'):
            with self.subTest(request=request),self.assertRaises(PolicyError):
                preview_xlsx(self.project,request)
    def test_sensitive_and_hidden_path(self):
        self.file.rename(self.project/"passwords.xlsx")
        with self.assertRaises(PolicyError):preview_xlsx(self.project,'{"file":"passwords.xlsx","sheet":1}')
        self.file.write_bytes(package(**{"xl/sharedStrings.xml":f'<sst xmlns="{S}"><si><t>password=abcdefghijklmnop</t></si></sst>'}))
        with self.assertRaises(PolicyError):self.run_preview()
    def test_link_or_hardlink_refused(self):
        import os
        other=self.root/"other.xlsx";other.write_bytes(package());self.file.unlink()
        try:os.link(other,self.file)
        except OSError:self.skipTest("Hardlinks unavailable")
        with self.assertRaises(PolicyError):self.run_preview()
    def test_unsupported_active_and_external_content(self):
        for additions in ({"xl/vbaProject.bin":b"fixture"},
                          {"xl/_rels/fake.rels":f'<Relationships xmlns="{R}"><Relationship Id="r" Type="{O}/hyperlink" TargetMode="External" Target="https://example.invalid"/></Relationships>'},
                          {"../escape.xml":"no"}, {"xl/embeddings/file.dat":"no"},
                          {"xl/other.xml":"x"*1_000_001},
                          {"xl/workbook.xml":f'<!DOCTYPE workbook [<!ENTITY a "fixture">]><workbook xmlns="{S}">&a;</workbook>'}):
            self.file.write_bytes(package(**additions))
            with self.subTest(additions=list(additions)),self.assertRaises(PolicyError):self.run_preview()
    def test_compressed_bomb_or_large_file(self):
        self.file.write_bytes(package(**{"xl/huge.xml":"x"*500_000}))
        with self.assertRaises(PolicyError):self.run_preview()
        self.file.write_bytes(b"x"*(MAX_ZIP+1))
        with self.assertRaises(PolicyError):self.run_preview()
    def test_wrong_cell_ref_and_bad_shared_index(self):
        for row in ('<row r="1"><c r="A2"><v>1</v></c></row>','<row r="1"><c r="A1" t="s"><v>999</v></c></row>',
                    '<row r="1"><c r="A1"><v>1</v></c><c r="A1"><v>2</v></c></row>'):
            self.file.write_bytes(package(**{"xl/worksheets/sheet1.xml":f'<worksheet xmlns="{S}"><sheetData>{row}</sheetData></worksheet>'}))
            with self.assertRaises(PolicyError):self.run_preview()
    def test_bounded_preview_and_stop(self):
        rows="".join(f'<row r="{i}"><c r="A{i}"><v>{i}</v></c><c r="M{i}"><v>123456789</v></c></row>' for i in range(1,21))
        self.file.write_bytes(package(**{"xl/worksheets/sheet1.xml":f'<worksheet xmlns="{S}"><sheetData>{rows}</sheetData></worksheet>'}))
        result=self.run_preview()
        self.assertEqual(sum(l.startswith("Row ") for l in result.splitlines()),10);self.assertNotIn("123456789",result)
        with self.assertRaises(PolicyError):self.run_preview(should_continue=lambda:False)
    def test_real_loopback_command_and_plugin_no_remote(self):
        app=LocalFirst(self.root,FakeModels())
        with LocalServer(0,app) as server:
            t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            def call(prompt):
                data=json.dumps({"project":"demo","prompt":prompt,"mode":"gateway","allow_remote":True}).encode()
                headers={"X-LocalFirst-Token":server.token,"Origin":server.origin,"Content-Type":"application/json"}
                with urlopen(Request(server.origin+"/api/chat",data=data,headers=headers),timeout=5) as r:return json.loads(r.read())
            try:
                result=call("/xlsx "+self.arg)
                self.assertTrue(result["ok"]);self.assertEqual(result["route"],"local workbook preview")
                self.assertIn("24.5",result["text"]);self.assertFalse(app.models.calls)
                self.assertTrue(app.plugin_preferences("xlsx-preview",False,0)["ok"])
                with patch("localfirst_core.preview_xlsx") as read:
                    self.assertFalse(call("/xlsx "+self.arg)["ok"]);read.assert_not_called()
                self.assertFalse(app.models.calls)
            finally:server.shutdown();t.join(2)
    def test_independent_real_openpyxl_fixture_if_available(self):
        try:import openpyxl
        except ImportError:self.skipTest("Optional independent workbook generator unavailable")
        w=openpyxl.Workbook();s=w.active;s.title="Measured";s.append(["Voltage",12.3]);s.append(["Power","=B1*2"])
        hidden=w.create_sheet("Hidden");hidden.sheet_state="hidden";hidden["A1"]="private hidden"
        w.save(self.file)
        got=self.run_preview()
        self.assertIn('"A": "Voltage", "B": "12.3"',got);self.assertIn("[formula not evaluated]",got)
        self.assertNotIn("private hidden",got)
        # Independent generator/readback; no optional dependency used by app.
        read=openpyxl.load_workbook(self.file,read_only=True,data_only=False)
        try:self.assertEqual(read["Measured"]["B1"].value,12.3)
        finally:read.close()

if __name__=="__main__":unittest.main()
