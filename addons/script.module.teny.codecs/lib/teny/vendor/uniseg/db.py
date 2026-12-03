# -*- coding: utf-8 -*-
from __future__ import absolute_import, division, unicode_literals
from teny.vendor._text_compat import text_type as str, unicode_chr as chr, VariableScalar, _assign
from teny.unicode_data import codepoint as ord, scalar_chars
"""uniseg database lookup interface. """
from teny.vendor.uniseg.db_lookups import columns, index1, index2, shift, values

def get_handle(table_name):
    return columns.index(table_name)

def get_value(h_table, key):
    index = index1[key >> shift]
    ivalue = index2[(index << shift) + (key & (1 << shift) - 1)]
    return values[ivalue][h_table]
