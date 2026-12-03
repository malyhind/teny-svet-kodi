# -*- coding: utf-8 -*-
from __future__ import absolute_import, division, unicode_literals
from teny.vendor._text_compat import text_type as str, unicode_chr as chr, VariableScalar, _assign
from teny.unicode_data import codepoint as ord, scalar_chars
from .BaseShaper import BaseShaper
from teny.unicode_data import ucd_data
jts = {'U': 0, 'L': 1, 'R': 2, 'D': 3, 'ALAPH': 4, 'DALATH_RISH': 5}
state_table = [[('none', 'none', 0), ('none', 'isol', 2), ('none', 'isol', 1), ('none', 'isol', 2), ('none', 'isol', 1), ('none', 'isol', 6)], [('none', 'none', 0), ('none', 'isol', 2), ('none', 'isol', 1), ('none', 'isol', 2), ('none', 'fin2', 5), ('none', 'isol', 6)], [('none', 'none', 0), ('none', 'isol', 2), ('init', 'fina', 1), ('init', 'fina', 3), ('init', 'fina', 4), ('init', 'fina', 6)], [('none', 'none', 0), ('none', 'isol', 2), ('medi', 'fina', 1), ('medi', 'fina', 3), ('medi', 'fina', 4), ('medi', 'fina', 6)], [('none', 'none', 0), ('none', 'isol', 2), ('med2', 'isol', 1), ('med2', 'isol', 2), ('med2', 'fin2', 5), ('med2', 'isol', 6)], [('none', 'none', 0), ('none', 'isol', 2), ('isol', 'isol', 1), ('isol', 'isol', 2), ('isol', 'fin2', 5), ('isol', 'isol', 6)], [('none', 'none', 0), ('none', 'isol', 2), ('none', 'isol', 1), ('none', 'isol', 2), ('none', 'fin3', 5), ('none', 'isol', 6)]]
arabic_features = ['isol', 'fina', 'fin2', 'fin3', 'medi', 'med2', 'init']

class ArabicShaper(BaseShaper):

    def collect_features(self, shaper):
        shaper.add_features('ccmp', 'locl')
        shaper.add_pause()
        shaper.add_features(*arabic_features)
        shaper.add_pause()
        shaper.add_features('rlig', 'rclt', 'calt')
        shaper.add_pause()
        shaper.add_features('mset')

    def substitute_default(self):
        super(ArabicShaper, self).substitute_default()
        state = 0
        prev_item = None
        for item in self.buffer.items:
            item.arabic_joining = 'NONE'
            ucd = ucd_data(item.codepoint)
            joining = ucd.get('Joining_Type')
            if not joining:
                if ucd.get('General_Category') in ['Mn', 'Cf', 'Em']:
                    joining = 'T'
                else:
                    joining = 'U'
            if joining == 'T':
                continue
            if joining == 'C':
                joining = 'D'
            if ucd.get('Joining_Group') == 'ALAPH':
                joining = 'ALAPH'
            if ucd.get('Joining_Group') == 'DALATH RISH':
                joining = 'DALATH_RISH'
            prev, this, state = state_table[state][jts[joining]]
            if prev_item is not None and prev != 'none':
                prev_item.arabic_joining = prev
            item.arabic_joining = this
            prev_item = item
        if self.buffer.script == 'Mongolian':
            self.mongolian_variation_selectors()
        self.plan.msg('Assigned Arabic joining', self.buffer, serialize_options=['arabic_joining'])
        for f in arabic_features:
            if f not in self.plan.fontfeatures.features:
                continue
            for item in self.buffer.items:
                item.feature_masks[f] = item.arabic_joining != f

    def mongolian_variation_selectors(self):
        for ix, item in enumerate(self.buffer.items):
            if 6155 <= item.codepoint <= 6157 and ix > 0:
                item.arabic_joining = self.buffer.items[ix - 1].arabic_joining
