# -*- coding: utf-8 -*-
from __future__ import absolute_import, division, unicode_literals
from teny.vendor._text_compat import text_type as str, unicode_chr as chr, VariableScalar, _assign
from teny.unicode_data import codepoint as ord, scalar_chars
def shaper_inputs(self):
    return self.glyphs

def _do_apply(self, buf, ix, namedclasses={}):
    coverage = buf[ix:ix + len(self.glyphs)]
    for glyph, vr in zip(coverage, self.valuerecords):
        glyph.add_position(vr)
    if not self.valuerecords[-1]:
        return
    return len(self.glyphs) - 1
