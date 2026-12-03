# -*- coding: utf-8 -*-
from teny.vendor._text_compat import _frombytes, _tobytes
DEFAULT_SCRIPT = 'DFLT'
SCRIPT_EXCEPTIONS = {'Hira': 'kana', 'Hrkt': 'kana', 'Laoo': 'lao ', 'Yiii': 'yi  ', 'Nkoo': 'nko ', 'Vaii': 'vai ', 'Zinh': DEFAULT_SCRIPT, 'Zyyy': DEFAULT_SCRIPT, 'Zzzz': DEFAULT_SCRIPT}
NEW_SCRIPT_TAGS = {'Beng': ('bng2',), 'Deva': ('dev2',), 'Gujr': ('gjr2',), 'Guru': ('gur2',), 'Knda': ('knd2',), 'Mlym': ('mlm2',), 'Orya': ('ory2',), 'Taml': ('tml2',), 'Telu': ('tel2',), 'Mymr': ('mym2',)}
NEW_SCRIPT_TAGS_REVERSED = {value: key for key, values in NEW_SCRIPT_TAGS.items() for value in values}
