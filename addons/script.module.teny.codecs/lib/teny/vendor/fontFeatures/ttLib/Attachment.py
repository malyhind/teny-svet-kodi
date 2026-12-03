# -*- coding: utf-8 -*-
from __future__ import absolute_import, division, unicode_literals
from teny.vendor._text_compat import text_type as str, unicode_chr as chr, VariableScalar, _assign
from teny.unicode_data import codepoint as ord, scalar_chars
"""ttLib.Attachment: Converting Attachment rules to TrueType."""
from teny.vendor.fontFeatures.utils import categorize_glyph

def lookup_type(self):
    """Mixin to determine the GPOS lookup type of a fontFeatures.Attachment object

    Returns: integer GPOS lookup type."""
    if self.is_cursive:
        return 3
    firstbase = list(self.bases.keys())[0]
    if hasattr(self, 'fontfeatures') and self.fontfeatures.glyphclasses.get(firstbase) == 'mark':
        return 6
    if self.font and categorize_glyph(self.font, firstbase)[0] == 'mark':
        return 6
    return 4
