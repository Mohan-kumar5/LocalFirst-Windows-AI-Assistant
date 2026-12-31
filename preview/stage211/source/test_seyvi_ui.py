"""Local HTML contract tests, independent of browser/microphone availability."""
import unittest
from html.parser import HTMLParser
from pathlib import Path

class Page(HTMLParser):
    def __init__(self):
        super().__init__();self.ids={};self.tags=[];self.form=None;self.textareas=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs);self.tags.append((tag,a))
        if tag=='form':self.form=a.get('id')
        if tag=='textarea':self.textareas.append((a.get('id'),self.form))
        if 'id' in a:
            if a['id'] in self.ids:raise AssertionError('Duplicate id')
            self.ids[a['id']]=(tag,a)
    def handle_endtag(self,tag):
        if tag=='form':self.form=None

class SeyviUIContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page=Page();cls.page.feed(Path(__file__).with_name('index.html').read_text(encoding='utf-8'))
    def test_one_chat_and_tasks_in_tools(self):
        p=self.page
        self.assertEqual([ident for ident,form in p.textareas if form=='composer'],['prompt'])
        self.assertEqual([a.get('id') for tag,a in p.tags if tag=='form'],['composer'])
        self.assertNotIn('chatMode',p.ids);self.assertNotIn('taskMode',p.ids)
        self.assertIn('composer',p.ids);self.assertTrue(any(a.get('data-prompt','').startswith('/note ') for _,a in p.tags))
    def test_context_review_is_hidden_and_not_second_composer(self):
        p=self.page
        self.assertEqual(p.textareas,[('contextExcerpt',None),('prompt','composer')])
        self.assertIn('hidden',p.ids['contextReview'][1])
        self.assertIn('hidden',p.ids['cloudWarning'][1])
        self.assertEqual(p.ids['contextExcerpt'][1]['maxlength'],'3200')
        for name in ('reviewContext','appendContext','discardContext'):
            self.assertEqual(p.ids[name][1]['type'],'button')
    def test_seyvi_is_opt_in_and_independent_of_profile(self):
        p=self.page
        self.assertIn('profileButton',p.ids);self.assertIn('showLive',p.ids)
        self.assertEqual(p.ids['showLive'][1]['aria-controls'],'seyviWidget')
        self.assertEqual(p.ids['showLive'][1]['aria-expanded'],'false')
        for name in ('seyviWidget','seyviDetails','seyviWave','seyviStop','seyviIndicator'):
            self.assertIn('hidden',p.ids[name][1])
        self.assertEqual(p.ids['seyviStop'][1]['aria-label'],'Interrupt live session and reply wait')
        self.assertIn('does not undo submitted actions',p.ids['seyviStop'][1]['title'])
    def test_wave_levels_have_no_fake_motion(self):
        for n in range(5):self.assertEqual(self.page.ids[f'seyviBar{n}'][1]['data-level'],'0')
        self.assertNotIn('animation:',Path(__file__).with_name('style.css').read_text(encoding='utf-8').split('/* Seyvi compact in-app overlay.')[1])
    def test_annotation_is_hidden_noninteractive_and_opt_in(self):
        self.assertIn("hidden",self.page.ids["annotationLayer"][1])
        self.assertIn("disabled",self.page.ids["showTarget"][1])
        self.assertIn("disabled",self.page.ids["clearMark"][1])
        css=Path(__file__).with_name("style.css").read_text(encoding="utf-8")
        self.assertIn("pointer-events:none",css.split(".annotation-layer{",1)[1].split("}",1)[0])
    def test_mark_style_controls_and_hidden_shapes(self):
        self.assertEqual(self.page.ids["annotationStyle"][0],"select")
        for shape in ("annotationBox","annotationCircle","annotationUnderline","annotationPointer","annotationCallout"):
            self.assertIn("hidden",self.page.ids[shape][1])
        css=Path(__file__).with_name("style.css").read_text(encoding="utf-8")
        self.assertIn(".annotation-layer[hidden],.annotation-layer [hidden]{display:none!important}",css)
    def test_reference_navigation_and_settings(self):
        p=self.page
        for name in ("profileMenu","agentPanel","agentMoreList","agentSettings","toolSettings","pluginsPanel"):
            self.assertIn("hidden",p.ids[name][1])
        self.assertEqual(p.ids["profileButton"][1]["aria-controls"],"profileMenu")
        self.assertEqual(p.ids["moreAgents"][1]["aria-controls"],"agentMoreList")
        self.assertEqual(p.ids["settingsSearch"][0],"input")
        for name in ("loginAccounts","appPluginList","pinnedChats","chatSearch","voiceChat"):
            self.assertIn(name,p.ids)
        page=Path(__file__).with_name("index.html").read_text(encoding="utf-8")
        self.assertNotIn("brand.png",page)
        self.assertIn('/hover-logo.png',page)
        self.assertNotIn("Black Hole",page)
        self.assertNotIn("Default · Seyvi",page)
        self.assertIn("Default · Hover",page)
    def test_hover_logo_beside_name_and_profile_live_button(self):
        css=Path(__file__).with_name("style.css").read_text(encoding="utf-8")
        page=Path(__file__).with_name("index.html").read_text(encoding="utf-8")
        self.assertIn('--hover-logo:url("/hover-logo.png")',css)
        self.assertIn('.sidebar-expanded #toggleSidebar .sidebar-brand::before',css)
        self.assertIn('background:#151c28 var(--hover-logo)',css)
        self.assertIn('background:#182532 var(--hover-logo)',css)
        self.assertIn('.sidebar-expanded .profile-row #showLive',css)
        self.assertIn('justify-self:end',css)
        profile=page[page.index('<div class="profile-row">'):page.index('id="quickStopShare"')]
        self.assertLess(profile.index('id="profileButton"'),profile.index('id="showLive"'))
        self.assertIn('class="seyvi-face"',profile)
    def test_approval_payload_scrolls_independently_of_actions(self):
        # Structural contract; actual browser geometry is tested separately.
        css=Path(__file__).with_name("style.css").read_text(encoding="utf-8")
        card=css.split("#pending{",1)[1].split("}",1)[0]
        payload=css.split("#pending>p{",1)[1].split("}",1)[0]
        actions=css.split("#pending>.buttons{",1)[1].split("}",1)[0]
        self.assertIn("grid-template-rows:auto minmax(0,1fr) auto",card)
        self.assertIn("overflow:hidden",card)
        self.assertIn("overflow:auto",payload)
        self.assertIn("min-height:0",payload)
        self.assertIn("flex-wrap:wrap",actions)
        self.assertIn("max-height:min(260px,34dvh)",card)
        self.assertIn("hidden",self.page.ids["pending"][1])
if __name__=='__main__':unittest.main()
