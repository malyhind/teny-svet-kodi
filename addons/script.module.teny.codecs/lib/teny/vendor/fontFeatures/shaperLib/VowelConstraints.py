# -*- coding: utf-8 -*-
from __future__ import absolute_import, division, unicode_literals
from teny.vendor._text_compat import text_type as str, unicode_chr as chr, VariableScalar, _assign
from teny.unicode_data import codepoint as ord, scalar_chars
from teny.vendor.fontFeatures.shaperLib.Buffer import BufferItem
DOTTED_CIRCLE = 9676

def _insert_dotted_circle(buf, index):
    dotted_circle = BufferItem.new_unicode(DOTTED_CIRCLE)
    buf.items.insert(index, dotted_circle)

def preprocess_text_vowel_constraints(buffer):
    if buffer.script == 'Devanagari':
        i = 0
        while i < len(buffer.items) - 1:
            matched = False
            if buffer.items[i].codepoint == 2309:
                if buffer.items[i + 1].codepoint in [2362, 2363, 2366, 2373, 2374, 2377, 2378, 2379, 2380, 2383, 2390, 2391]:
                    matched = True
            if buffer.items[i].codepoint == 2310:
                if buffer.items[i + 1].codepoint in [2362, 2373, 2374, 2375, 2376]:
                    matched = True
            if buffer.items[i].codepoint == 2313:
                matched = 2369 == buffer.items[i + 1].codepoint
            if buffer.items[i].codepoint == 2319:
                if buffer.items[i + 1].codepoint in [2373, 2374, 2375]:
                    matched = True
            if buffer.items[i].codepoint == 2352:
                if 2381 == buffer.items[i + 1].codepoint and i + 2 < len(buffer.items) and (2311 == buffer.items[i + 2].codepoint):
                    i = i + 1
                    matched = True
            i = i + 1
            if matched:
                _insert_dotted_circle(buffer, i)
    if buffer.script == 'Bengali':
        i = 0
        while i < len(buffer.items) - 1:
            matched = False
            if buffer.items[i].codepoint == 2437:
                matched = 2494 == buffer.items[i + 1].codepoint
            if buffer.items[i].codepoint == 2443:
                matched = 2499 == buffer.items[i + 1].codepoint
            if buffer.items[i].codepoint == 2444:
                matched = 2530 == buffer.items[i + 1].codepoint
            i = i + 1
            if matched:
                _insert_dotted_circle(buffer, i)
    if buffer.script == 'Gurmukhi':
        i = 0
        while i < len(buffer.items) - 1:
            matched = False
            if buffer.items[i].codepoint == 2565:
                if buffer.items[i + 1].codepoint in [2622, 2632, 2636]:
                    matched = True
            if buffer.items[i].codepoint == 2674:
                if buffer.items[i + 1].codepoint in [2623, 2624, 2631]:
                    matched = True
            if buffer.items[i].codepoint == 2675:
                if buffer.items[i + 1].codepoint in [2625, 2626, 2635]:
                    matched = True
            i = i + 1
            if matched:
                _insert_dotted_circle(buffer, i)
    if buffer.script == 'Gujarati':
        i = 0
        while i < len(buffer.items) - 1:
            matched = False
            if buffer.items[i].codepoint == 2693:
                if buffer.items[i + 1].codepoint in [2750, 2757, 2759, 2760, 2761, 2763, 2764]:
                    matched = True
            if buffer.items[i].codepoint == 2757:
                matched = 2750 == buffer.items[i + 1].codepoint
            i = i + 1
            if matched:
                _insert_dotted_circle(buffer, i)
    if buffer.script == 'Oriya':
        i = 0
        while i < len(buffer.items) - 1:
            matched = False
            if buffer.items[i].codepoint == 2821:
                matched = 2878 == buffer.items[i + 1].codepoint
            if buffer.items[i].codepoint in [2831, 2835]:
                matched = 2903 == buffer.items[i + 1].codepoint
            i = i + 1
            if matched:
                _insert_dotted_circle(buffer, i)
    if buffer.script == 'Tamil':
        i = 0
        while i < len(buffer.items) - 1:
            matched = False
            if 2949 == buffer.items[i].codepoint and 3010 == buffer.items[i + 1].codepoint:
                matched = True
            i = i + 1
            if matched:
                _insert_dotted_circle(buffer, i)
    if buffer.script == 'Telugu':
        i = 0
        while i < len(buffer.items) - 1:
            matched = False
            if buffer.items[i].codepoint == 3090:
                if buffer.items[i + 1].codepoint in [3148, 3157]:
                    matched = True
            if buffer.items[i].codepoint in [3135, 3142, 3146]:
                matched = 3157 == buffer.items[i + 1].codepoint
            i = i + 1
            if matched:
                _insert_dotted_circle(buffer, i)
    if buffer.script == 'Kannada':
        i = 0
        while i < len(buffer.items) - 1:
            matched = False
            if buffer.items[i].codepoint in [3209, 3211]:
                matched = 3262 == buffer.items[i + 1].codepoint
            if buffer.items[i].codepoint == 3218:
                matched = 3276 == buffer.items[i + 1].codepoint
            i = i + 1
            if matched:
                _insert_dotted_circle(buffer, i)
    if buffer.script == 'Malayalam':
        i = 0
        while i < len(buffer.items) - 1:
            matched = False
            if buffer.items[i].codepoint in [3335, 3337]:
                matched = 3415 == buffer.items[i + 1].codepoint
            if buffer.items[i].codepoint == 3342:
                matched = 3398 == buffer.items[i + 1].codepoint
            if buffer.items[i].codepoint == 3346:
                if buffer.items[i + 1].codepoint in [3390, 3415]:
                    matched = True
            i = i + 1
            if matched:
                _insert_dotted_circle(buffer, i)
    if buffer.script == 'Sinhala':
        i = 0
        while i < len(buffer.items) - 1:
            matched = False
            if buffer.items[i].codepoint == 3461:
                if buffer.items[i + 1].codepoint in [3535, 3536, 3537]:
                    matched = True
            if buffer.items[i].codepoint in [3467, 3471, 3476]:
                matched = 3551 == buffer.items[i + 1].codepoint
            if buffer.items[i].codepoint == 3469:
                matched = 3544 == buffer.items[i + 1].codepoint
            if buffer.items[i].codepoint == 3473:
                if buffer.items[i + 1].codepoint in [3530, 3545, 3546, 3548, 3549, 3550]:
                    matched = True
            i = i + 1
            if matched:
                _insert_dotted_circle(buffer, i)
    if buffer.script == 'Brahmi':
        i = 0
        while i < len(buffer.items) - 1:
            matched = False
            if buffer.items[i].codepoint == 69637:
                matched = 69688 == buffer.items[i + 1].codepoint
            if buffer.items[i].codepoint == 69643:
                matched = 69694 == buffer.items[i + 1].codepoint
            if buffer.items[i].codepoint == 69647:
                matched = 69698 == buffer.items[i + 1].codepoint
            i = i + 1
            if matched:
                _insert_dotted_circle(buffer, i)
    if buffer.script == 'Khudawadi':
        i = 0
        while i < len(buffer.items) - 1:
            matched = False
            if buffer.items[i].codepoint == 70320:
                if buffer.items[i + 1].codepoint in [70368, 70373, 70374, 70375, 70376]:
                    matched = True
            i = i + 1
            if matched:
                _insert_dotted_circle(buffer, i)
    if buffer.script == 'Tirhuta':
        i = 0
        while i < len(buffer.items) - 1:
            matched = False
            if buffer.items[i].codepoint == 70785:
                matched = 70832 == buffer.items[i + 1].codepoint
            if buffer.items[i].codepoint in [70795, 70797]:
                matched = 70842 == buffer.items[i + 1].codepoint
            if buffer.items[i].codepoint == 70826:
                if buffer.items[i + 1].codepoint in [70837, 70838]:
                    matched = True
            i = i + 1
            if matched:
                _insert_dotted_circle(buffer, i)
    if buffer.script == 'Modi':
        i = 0
        while i < len(buffer.items) - 1:
            matched = False
            if buffer.items[i].codepoint in [71168, 71169]:
                if buffer.items[i + 1].codepoint in [71225, 71226]:
                    matched = True
            i = i + 1
            if matched:
                _insert_dotted_circle(buffer, i)
    if buffer.script == 'Takri':
        i = 0
        while i < len(buffer.items) - 1:
            matched = False
            if buffer.items[i].codepoint == 71296:
                if buffer.items[i + 1].codepoint in [71341, 71348, 71349]:
                    matched = True
            if buffer.items[i].codepoint == 71302:
                matched = 71346 == buffer.items[i + 1].codepoint
            i = i + 1
            if matched:
                _insert_dotted_circle(buffer, i)
