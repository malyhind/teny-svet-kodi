# -*- coding: utf-8 -*-
from __future__ import absolute_import, division, unicode_literals
from teny.vendor._text_compat import text_type as str, unicode_chr as chr, VariableScalar, _assign
from teny.unicode_data import codepoint as ord, scalar_chars
from .IndicShaperData import IndicPosition, make_syllable_machine
from .SyllabicShaper import SyllabicShaper
from collections import OrderedDict
myanmar_category_reassignments = {45: 'GB', 160: 'GB', 215: 'GB', 4100: 'Ra', 4123: 'Ra', 4146: 'A', 4150: 'A', 4152: 'SM', 4153: 'H', 4154: 'As', 4155: 'MY', 4156: 'MR', 4157: 'MW', 4158: 'MH', 4160: 'D', 4170: 'P', 4171: 'P', 4174: 'C', 4186: 'Ra', 4190: 'MY', 4191: 'MY', 4192: 'MH', 4226: 'MW', 4250: 'SM', 4251: 'SM', 4252: 'SM', 8210: 'GB', 8211: 'GB', 8212: 'GB', 8213: 'GB', 8226: 'GB', 9676: 'GB', 9723: 'GB', 9724: 'GB', 9725: 'GB', 9726: 'GB', 43636: 'C', 43637: 'C', 43638: 'C'}
for cp in range(4161, 4169 + 1):
    myanmar_category_reassignments[cp] = 'D'
for cp in range(4240, 4249 + 1):
    myanmar_category_reassignments[cp] = 'D'
for cp in range(62208, 65039 + 1):
    myanmar_category_reassignments[cp] = 'VS'
for cp in range(4231, 4239 + 1):
    myanmar_category_reassignments[cp] = 'SM'
for cp in [4195, 4196, 4201, 4202, 4203, 4204, 4205, 43643]:
    myanmar_category_reassignments[cp] = 'PT'
states = OrderedDict(j='ZWJ|ZWNJ', k='(Ra As H)', c='C|Ra', medial_group='MY? As? MR? ((MW MH? | MH) As?)?', main_vowel_group='(VPre VS?)* VAbv* VBlw* A* (DB As?)?', post_vowel_group='VPst MH? As* VAbv* A* (DB As?)?', pwo_tone_group='PT A* DB? As?', complex_syllable_tail='As* medial_group main_vowel_group post_vowel_group* pwo_tone_group* V* j?', syllable_tail='(H (c|IV) VS?)* (H | complex_syllable_tail)', consonant_syllable='(k|CS)? (c|IV|D|GB) VS? syllable_tail', punctuation_cluster='P V', broken_cluster='k? VS? syllable_tail')

class MyanmarShaper(SyllabicShaper):
    basic_features = ['rphf', 'pref', 'blwf', 'pstf']
    other_features = ['pres', 'abvs', 'blws', 'psts']
    repha = None
    syllable_machine = make_syllable_machine(states, additional_categories=['VS', 'MW', 'P', 'As', 'PT', 'MY', 'MH', 'D', 'GB', 'MR', 'VPre', 'VAbv', 'VBlw', 'VPst'])
    syllable_types = ['consonant_syllable', 'punctuation_cluster', 'broken_cluster', 'other']

    def reassign_category(self, item):
        cp = item.codepoint
        if cp in myanmar_category_reassignments:
            item.syllabic_category = myanmar_category_reassignments[cp]
        if item.syllabic_category == 'M':
            if item.syllabic_position == IndicPosition.PRE_C:
                item.syllabic_category = 'VPre'
                item.syllabic_position = IndicPosition.PRE_M
            elif item.syllabic_position == IndicPosition.ABOVE_C:
                item.syllabic_category = 'VAbv'
            elif item.syllabic_position == IndicPosition.BELOW_C:
                item.syllabic_category = 'VBlw'
            elif item.syllabic_position == IndicPosition.POST_C:
                item.syllabic_category = 'VPst'

    def initial_reordering_consonant_syllable(self, start, end):

        def cat(i):
            return self.buffer.items[i].syllabic_category

        def get_pos(i):
            return self.buffer.items[i].syllabic_position

        def set_pos(i, pos):
            self.buffer.items[i].syllabic_position = pos

        def is_consonant(n):
            isc = cat(n)
            is_medial = isc == 'CM'
            return isc in ['C', 'CS', 'Ra', 'V', 'PLACEHOLDER', 'DOTTEDCIRCLE'] or is_medial
        base = end
        has_reph = False
        limit = start
        if start + 3 <= end and cat(start) == 'Ra' and (cat(start + 1) == 'As') and (cat(start + 2) == 'H'):
            limit += 3
            base = start
            has_reph = True
        if not has_reph:
            base = limit
        for i in range(limit, end):
            if is_consonant(i):
                base = i
                break
        i = start
        while i < start + (3 if has_reph else 0):
            set_pos(i, IndicPosition.AFTER_MAIN)
            i += 1
        while i < base:
            set_pos(i, IndicPosition.PRE_C)
            i += 1
        if i < end:
            set_pos(i, IndicPosition.BASE_C)
            i += 1
        pos = IndicPosition.AFTER_MAIN
        while i < end:
            if cat(i) == 'MR':
                set_pos(i, IndicPosition.PRE_C)
            elif get_pos(i) < IndicPosition.BASE_C:
                pass
            elif cat(i) == 'VS':
                set_pos(i, get_pos(i - 1))
            elif pos == IndicPosition.AFTER_MAIN and cat(i) == 'VBlw':
                pos = IndicPosition.BELOW_C
                set_pos(i, pos)
            elif pos == IndicPosition.BELOW_C and cat(i) == 'A':
                set_pos(i, IndicPosition.BEFORE_SUB)
            elif pos == IndicPosition.BELOW_C and cat(i) == 'VBlw':
                set_pos(i, pos)
            elif pos == IndicPosition.BELOW_C and cat(i) != 'A':
                pos = IndicPosition.AFTER_SUB
                set_pos(i, pos)
            else:
                set_pos(i, pos)
            i = i + 1
            continue
        self.buffer.items[start:end] = sorted(self.buffer.items[start:end], key=lambda x: x.syllabic_position)
    initial_reordering_syllable = {'broken_cluster': initial_reordering_consonant_syllable, 'consonant_syllable': initial_reordering_consonant_syllable}
