"""Static constraints for the lightweight, original glass layer.

These checks validate specified colors, bounded transparency and CSS contracts;
they do not measure browser rendering, GPU performance or Windows accessibility.
"""
import re
import unittest
from pathlib import Path

CSS = Path(__file__).with_name("style.css").read_text(encoding="utf-8")
GLASS = CSS.split("/* Hover — restrained glass control layer.", 1)[1]


def rgb(value):
    return tuple(int(value[i:i+2], 16) for i in (1, 3, 5))


def luminance(color):
    vals = [v / 255 for v in color]
    return sum(w * (v / 12.92 if v <= .04045 else ((v+.055)/1.055)**2.4)
               for w, v in zip((.2126,.7152,.0722), vals))


def contrast(a,b):
    l1,l2 = sorted((luminance(a),luminance(b)),reverse=True)
    return (l1+.05)/(l2+.05)


def var_hex(name):
    return rgb(re.search(r"--"+name+r":(#[0-9a-f]{6});", GLASS).group(1))


class GlassContract(unittest.TestCase):
    def test_opaque_fallback_before_feature_detection(self):
        before=GLASS.split("@supports",1)[0]
        self.assertRegex(before,r"#composer,\.tools-menu,\.seyvi-pill,\.seyvi-details\s*\{[^}]*background:var\(--glass-base\)")
        self.assertNotIn("backdrop-filter:",before)

    def test_blur_scoped_to_four_compact_controls(self):
        rule=GLASS.split("@supports",1)[1].split("@media",1)[0]
        self.assertIn("#composer,.tools-menu,.seyvi-pill,.seyvi-details",rule)
        self.assertEqual(rule.count("backdrop-filter:blur(12px);"),2)
        self.assertNotIn(".message",rule)
        self.assertNotIn(".sidebar",rule)

    def test_glass_text_contrast_for_worst_case_white_background(self):
        colors=re.findall(r"rgba\((\d+),(\d+),(\d+),(\.\d+)\)",GLASS)
        self.assertEqual(len(colors),2)
        for r,g,b,alpha in colors:
            a=float(alpha)
            self.assertGreaterEqual(a,.88)
            worst=tuple(a*int(c)+(1-a)*255 for c in (r,g,b))
            for name in ("glass-ink","glass-muted"):
                self.assertGreaterEqual(contrast(var_hex(name),worst),4.5,name)
        for name in ("glass-ink","glass-muted"):
            self.assertGreaterEqual(contrast(var_hex(name),var_hex("glass-base")),4.5)

    def test_stop_and_sharing_controls_stay_legible(self):
        for fg,bg in (("#ffe0e3","#512a32"),("#ffe2e4","#6a3440"),
                      ("#ffe2aa","#44331c"),("#1c1510","#e1bd93")):
            self.assertGreaterEqual(contrast(rgb(fg),rgb(bg)),4.5)

    def test_accessibility_fallbacks(self):
        self.assertIn("@media(prefers-reduced-transparency:reduce),(prefers-contrast:more)",GLASS)
        reduced=GLASS.split("@media(prefers-reduced-transparency",1)[1].split("@media",1)[0]
        self.assertIn("background:#25262d",reduced)
        self.assertIn("backdrop-filter:none",reduced)
        self.assertIn("@media(prefers-reduced-motion:reduce)",GLASS)
        self.assertIn("transition:none",GLASS.split("@media(prefers-reduced-motion:reduce)",1)[1])
        self.assertIn("@media(forced-colors:active)",GLASS)
        self.assertIn("outline:2px solid Highlight",GLASS)
        self.assertIn("#composer:focus-within",GLASS)

    def test_no_network_assets_or_animation_or_fullscreen_blur(self):
        self.assertNotIn("url(",GLASS)
        self.assertNotIn("@import",GLASS)
        self.assertNotIn("animation:",GLASS)
        self.assertNotIn("filter:blur(40",GLASS)

    def test_reading_surfaces_opaque(self):
        self.assertIn(".message.assistant{background:#101014}",GLASS)
        self.assertIn(".message.user{background:#262329}",GLASS)
        self.assertIn("aside,.panel{background:#17171c",GLASS)
        self.assertIn(".seyvi-details .seyvi-reply{color:var(--glass-ink);background:#292a32}",GLASS)


if __name__=="__main__":
    unittest.main()
