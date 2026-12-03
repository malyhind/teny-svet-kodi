# -*- coding: utf-8 -*-
from __future__ import absolute_import, division, unicode_literals
from teny.vendor._text_compat import text_type as str, unicode_chr as chr, VariableScalar, _assign
from teny.unicode_data import codepoint as ord, scalar_chars
from collections import OrderedDict
from teny.vendor._enum34 import IntEnum
import re
from teny.unicode_data import ucd_data
script_config = {'Invalid': dict(old_spec=False, virama=0, base_pos='last', reph_pos='before_post', reph_mode='implicit', blwf_mode='pre_and_post'), 'Devanagari': dict(old_spec=True, virama=2381, base_pos='last', reph_pos='before_post', reph_mode='implicit', blwf_mode='pre_and_post'), 'Bengali': dict(old_spec=True, virama=2509, base_pos='last', reph_pos='after_sub', reph_mode='implicit', blwf_mode='pre_and_post'), 'Gurmukhi': dict(old_spec=True, virama=2637, base_pos='last', reph_pos='before_sub', reph_mode='implicit', blwf_mode='pre_and_post'), 'Gujarati': dict(old_spec=True, virama=2765, base_pos='last', reph_pos='before_post', reph_mode='implicit', blwf_mode='pre_and_post'), 'Oriya': dict(old_spec=True, virama=2893, base_pos='last', reph_pos='after_main', reph_mode='implicit', blwf_mode='pre_and_post'), 'Tamil': dict(old_spec=True, virama=3021, base_pos='last', reph_pos='after_post', reph_mode='implicit', blwf_mode='pre_and_post'), 'Telugu': dict(old_spec=True, virama=3149, base_pos='last', reph_pos='after_post', reph_mode='explicit', blwf_mode='post_only'), 'Kannada': dict(old_spec=True, virama=3277, base_pos='last', reph_pos='after_post', reph_mode='implicit', blwf_mode='post_only'), 'Malayalam': dict(old_spec=True, virama=3405, base_pos='last', reph_pos='after_main', reph_mode='log_repha', blwf_mode='pre_and_post'), 'Sinhala': dict(old_spec=False, virama=3530, base_pos='last_sinhala', reph_pos='after_post', reph_mode='explicit', blwf_mode='pre_and_post')}
syllabic_category_map = {'Other': 'X', 'Avagraha': 'Symbol', 'Bindu': 'SM', 'Brahmi_Joining_Number': 'PLACEHOLDER', 'Cantillation_Mark': 'A', 'Consonant': 'C', 'Consonant_Dead': 'C', 'Consonant_Final': 'CM', 'Consonant_Head_Letter': 'C', 'Consonant_Killer': 'M', 'Consonant_Medial': 'CM', 'Consonant_Placeholder': 'PLACEHOLDER', 'Consonant_Preceding_Repha': 'Repha', 'Consonant_Prefixed': 'X', 'Consonant_Subjoined': 'CM', 'Consonant_Succeeding_Repha': 'CM', 'Consonant_With_Stacker': 'CS', 'Gemination_Mark': 'SM', 'Invisible_Stacker': 'Coeng', 'Joiner': 'ZWJ', 'Modifying_Letter': 'X', 'Non_Joiner': 'ZWNJ', 'Nukta': 'N', 'Number': 'PLACEHOLDER', 'Number_Joiner': 'PLACEHOLDER', 'Pure_Killer': 'M', 'Register_Shifter': 'RS', 'Syllable_Modifier': 'SM', 'Tone_Letter': 'X', 'Tone_Mark': 'N', 'Virama': 'H', 'Visarga': 'SM', 'Vowel': 'V', 'Vowel_Dependent': 'M', 'Vowel_Independent': 'V', 'Symbol': 'Symbol', 'Ra': 'Ra', 'Dotted_Circle': 'DOTTEDCIRCLE'}
states = OrderedDict(c='C|Ra', n='(ZWNJ?RS)?(N N?)?', z='ZWJ|ZWNJ', reph='Ra H|Repha', cn='c ZWJ?n?', forced_rakar='ZWJ H ZWJ Ra', symbol='Symbol N?', matra_group='z*M N?(H|forced_rakar)?', syllable_tail='(z?SM SM?ZWNJ?)?A*', halant_group='z?H(ZWJ N?)?', final_halant_group='halant_group|H ZWNJ', medial_group='CM?', halant_or_matra_group='final_halant_group|matra_group*', complex_syllable_tail='(halant_group cn)*medial_group halant_or_matra_group syllable_tail', consonant_syllable='((Repha|CS)?cn complex_syllable_tail)', vowel_syllable='(reph?V n?(complex_syllable_tail|ZWJ))', standalone_cluster='((Repha|CS)?PLACEHOLDER|reph?DOTTEDCIRCLE)n? complex_syllable_tail', symbol_cluster='symbol syllable_tail', broken_cluster='reph? n? complex_syllable_tail')

def make_syllable_machine(states, additional_categories=[]):
    categories = set(syllabic_category_map.values()) | set(additional_categories)
    syllable_machine = {}
    tail = '\\([^\\)]+\\)=\\d+'
    for value in categories:
        syllable_machine[value] = '<{0}>'.format(value) + tail
    syllable_machine['other'] = '<[^\\>]+>' + tail
    for category, definition in states.items():
        states = '\\b(' + '|'.join(sorted(syllable_machine.keys(), key=len, reverse=True)) + ')\\b'
        definition = re.sub(states, lambda match: '(' + syllable_machine[match[1]] + ')', definition)
        definition = definition.replace(' ', '')
        syllable_machine[category] = definition
    return syllable_machine
syllable_machine_indic = make_syllable_machine(states)

class IndicPosition(IntEnum):
    START = 0
    RA_TO_BECOME_REPH = 1
    PRE_M = 2
    PRE_C = 3
    BASE_C = 4
    AFTER_MAIN = 5
    ABOVE_C = 6
    BEFORE_SUB = 7
    BELOW_C = 8
    AFTER_SUB = 9
    BEFORE_POST = 10
    POST_C = 11
    AFTER_POST = 12
    FINAL_C = 13
    SMVD = 14
    END = 15

def is_ra(u):
    return u in [2352, 2480, 2544, 2608, 2736, 2864, 2992, 3120, 3248, 3376, 3515, 6042]

def IndicPositionalCategory2IndicPosition(ipc):
    if ipc == 'Left':
        return IndicPosition.PRE_C
    if ipc == 'Top':
        return IndicPosition.ABOVE_C
    if ipc == 'Bottom':
        return IndicPosition.BELOW_C
    if ipc == 'Right':
        return IndicPosition.POST_C
    if ipc == 'Bottom_And_Right':
        return IndicPosition.POST_C
    if ipc == 'Left_And_Right':
        return IndicPosition.POST_C
    if ipc == 'Top_And_Bottom_And_Left':
        return IndicPosition.POST_C
    if ipc == 'Top_And_Bottom':
        return IndicPosition.BELOW_C
    if ipc == 'Top_And_Bottom_And_Left':
        return IndicPosition.BELOW_C
    if ipc == 'Top_And_Bottom_And_Right':
        return IndicPosition.POST_C
    if ipc == 'Top_And_Left':
        return IndicPosition.ABOVE_C
    if ipc == 'Top_And_Left_And_Right':
        return IndicPosition.POST_C
    if ipc == 'Top_And_Right':
        return IndicPosition.POST_C
    if ipc == 'Overstruck':
        return IndicPosition.AFTER_MAIN
    if ipc == 'Visual_Order_Left':
        return IndicPosition.PRE_M
    return IndicPosition.END
matra_pos_left = {'Default': IndicPosition.PRE_M}
matra_pos_right = {'Devanagari': IndicPosition.AFTER_SUB, 'Bengali': IndicPosition.AFTER_POST, 'Gurmukhi': IndicPosition.AFTER_POST, 'Gujarati': IndicPosition.AFTER_POST, 'Oriya': IndicPosition.AFTER_POST, 'Tamil': IndicPosition.AFTER_POST, 'Malayalam': IndicPosition.AFTER_POST, 'Default': IndicPosition.AFTER_SUB}
matra_pos_top = {'Devanagari': IndicPosition.AFTER_SUB, 'Gurmukhi': IndicPosition.AFTER_POST, 'Gujarati': IndicPosition.AFTER_SUB, 'Oriya': IndicPosition.AFTER_MAIN, 'Tamil': IndicPosition.AFTER_SUB, 'Telugu': IndicPosition.BEFORE_SUB, 'Kannada': IndicPosition.BEFORE_SUB, 'Sinhala': IndicPosition.AFTER_SUB, 'Default': IndicPosition.AFTER_SUB}
matra_pos_bottom = {'Devanagari': IndicPosition.AFTER_SUB, 'Bengali': IndicPosition.AFTER_SUB, 'Gurmukhi': IndicPosition.AFTER_POST, 'Gujarati': IndicPosition.AFTER_POST, 'Oriya': IndicPosition.AFTER_SUB, 'Tamil': IndicPosition.AFTER_POST, 'Telugu': IndicPosition.BEFORE_SUB, 'Malayalam': IndicPosition.AFTER_POST, 'Sinhala': IndicPosition.AFTER_SUB, 'Default': IndicPosition.AFTER_SUB}

def set_matra_position(item):
    script = ucd_data(item.codepoint)['Script']
    u = item.codepoint
    if item.syllabic_position == IndicPosition.PRE_C:
        selector = matra_pos_left
    elif item.syllabic_position == IndicPosition.POST_C:
        selector = matra_pos_right
        if script == 'Telugu':
            if u <= 3138:
                item.syllabic_position = IndicPosition.BEFORE_SUB
            else:
                item.syllabic_position = IndicPosition.AFTER_SUB
            return
        if script == 'Kannada':
            if u < 3267 or u > 3286:
                item.syllabic_position = IndicPosition.BEFORE_SUB
            else:
                item.syllabic_position = IndicPosition.AFTER_SUB
            return
    elif item.syllabic_position == IndicPosition.ABOVE_C:
        selector = matra_pos_top
    elif item.syllabic_position == IndicPosition.BELOW_C:
        selector = matra_pos_bottom
    else:
        return
    item.syllabic_position = selector.get(script, selector['Default'])

def reassign_category_and_position_indic(item):
    cp = item.codepoint
    if 2387 <= cp <= 2388:
        item.syllabic_category = 'SM'
    elif 2674 <= cp <= 2675 or 7413 <= cp <= 7414:
        item.syllabic_category = 'C'
    elif 7394 <= cp <= 7400 or cp == 7405:
        item.syllabic_category = 'A'
    elif 43250 <= cp <= 43255 or 7401 <= cp <= 7404 or 7406 <= cp <= 7409:
        item.syllabic_category = 'Symbol'
    elif cp == 2641:
        item.syllabic_category = 'M'
        item.syllabic_position = IndicPosition.BELOW_C
    elif cp == 70401 or cp == 70403:
        item.syllabic_category = 'SM'
    elif cp == 70459 or cp == 70460:
        item.syllabic_category = 'N'
    elif cp == 2811:
        item.syllabic_category = 'N'
    elif cp == 2432 or cp == 2556 or cp == 3200 or (cp == 8208) or (cp == 8209):
        item.syllabic_category = 'PLACEHOLDER'
    elif cp == 9676:
        item.syllabic_category = 'DOTTEDCIRCLE'
    isc = item.syllabic_category
    is_medial = isc == 'CM'
    is_consonant = isc in ['C', 'CS', 'Ra', 'V', 'PLACEHOLDER', 'DOTTEDCIRCLE'] or is_medial
    if is_consonant:
        item.syllabic_position = IndicPosition.BASE_C
        if is_ra(cp):
            item.syllabic_category = 'Ra'
    elif isc == 'M':
        set_matra_position(item)
    elif isc in ['SM', 'A', 'Symbol']:
        item.syllabic_position = IndicPosition.SMVD
    if cp == 2817:
        item.syllabic_position = IndicPosition.BEFORE_SUB
