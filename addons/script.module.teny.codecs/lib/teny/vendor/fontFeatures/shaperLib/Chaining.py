# -*- coding: utf-8 -*-
from __future__ import absolute_import, division, unicode_literals
from teny.vendor._text_compat import text_type as str, unicode_chr as chr, VariableScalar, _assign
from teny.unicode_data import codepoint as ord, scalar_chars
def shaper_inputs(self):
    return self.input

def __find_masked_ix(buf, ix):
    for i in range(len(buf.items)):
        if buf.mask[i] == ix:
            return i
    return -1

def _do_apply(self, buf, ix, namedclasses={}):
    from teny.font_rules import chain_apply
    return chain_apply(self, buf, ix, namedclasses)
