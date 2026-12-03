# -*- coding: utf-8 -*-
from __future__ import absolute_import, division, unicode_literals
from teny.vendor._text_compat import text_type as str, unicode_chr as chr, VariableScalar, _assign
from teny.unicode_data import codepoint as ord, scalar_chars
"""ttLib.Chaining: Converting Chaining rules to TrueType."""

def lookup_type(self):
    """Mixin to determine the GSUB/GPOS lookup type of a fontFeatures.Chaining object

    Returns: integer GSUB/GPOS lookup type."""
    if self.stage == 'pos':
        return 8
    else:
        return 6
