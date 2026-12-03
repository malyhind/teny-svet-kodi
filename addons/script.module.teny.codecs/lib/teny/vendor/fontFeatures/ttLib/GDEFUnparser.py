# -*- coding: utf-8 -*-
from __future__ import absolute_import, division, unicode_literals
from teny.vendor._text_compat import text_type as str, unicode_chr as chr, VariableScalar, _assign
from teny.unicode_data import codepoint as ord, scalar_chars
"""GDEF Unparser: Extract fontFeatures information from GDEF table."""

class GDEFUnparser(object):
    """Extract GDEF information into a fontFeatures object.

    Args:
        table: a GDEF table (e.g. ``font["GDEF"]``)
        ff: a fontFeatures object.
    """

    def __init__(self, table, fontfeatures):
        self.table = table.table
        self.ff = fontfeatures

    def unparse(self):
        """Extracts glyph class definitions and stores them in the fontFeatures
        object.

        In theory other information can be retrieved, but currently there is no
        place to store it in the fontFeatures object.
        """
        if self.table.GlyphClassDef is not None:
            self.unparseGlyphClassDefinitions()

    def unparseGlyphClassDefinitions(self):
        """Fills the fontFeatures ``glyphclasses`` dictionary from the
        ``GlyphClassDef`` subtable."""
        classDefs = self.table.GlyphClassDef.classDefs
        classNames = {1: 'base', 2: 'ligature', 3: 'mark', 4: 'component'}
        for key, val in classDefs.items():
            self.ff.glyphclasses[key] = classNames[val]
