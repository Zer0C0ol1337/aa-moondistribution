"""Regression test: Alliance Auth already wraps {% block extra_script %} in <script>…</script>.

A template that adds its own <script> tag inside that block produces a nested script, and the browser
stops with "Unexpected token '<'". This test fails if any moondistribution template does that again.
"""

import re
from pathlib import Path

from django.test import SimpleTestCase

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates" / "moondistribution"
BLOCK_RE = re.compile(r"{% block extra_script %}(.*?){% endblock(?: extra_script)? %}", re.S)


class ExtraScriptBlockTests(SimpleTestCase):
    def test_no_script_tags_inside_extra_script_blocks(self):
        """No template may put <script> or </script> inside an extra_script block."""
        checked = 0
        for path in TEMPLATE_DIR.rglob("*.html"):
            for block in BLOCK_RE.findall(path.read_text(encoding="utf-8")):
                checked += 1
                self.assertNotIn("<script", block, f"nested <script> in {path.name}")
                self.assertNotIn("</script>", block, f"nested </script> in {path.name}")
        self.assertGreater(checked, 0)
