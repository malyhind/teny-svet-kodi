# -*- coding: utf-8 -*-
"""Read Kodi's standard numeric Gettext PO resources for an explicit UI locale.

The normal host-language path uses Addon.getLocalizedString. Kodi's Python API
has no per-call locale parameter; this data reader preserves the separately
agreed addon-language choice without changing Kodi's global language.
"""
from __future__ import absolute_import, unicode_literals
import ast
import json
import os
import re
from .compat import text

ADDON_ID = 'script.teny.svet'


def locale_tag(value):
    return text(value or '').replace('_', '-').lower()


def read_po(raw):
    """Return numeric contexts; ignore translator comments/fuzzy/obsolete rows.

    literal_eval only decodes quoted string data. No catalogue expression or
    Python statement is evaluated. Multiline Gettext strings retain Unicode.
    """
    output = {}; row = {}; current = None; fuzzy = False
    def finish():
        if not row or fuzzy:return
        context = row.get('msgctxt', '')
        if not re.match(r'^#[0-9]+$', context):return
        ident = int(context[1:])
        if ident in output:raise ValueError('Duplicate Kodi PO context: ' + context)
        if 'msgid' not in row:raise ValueError('Missing PO msgid: ' + context)
        output[ident] = {'msgid':row['msgid'], 'msgstr':row.get('msgstr', '')}
    for line in text(raw).lstrip('\ufeff').splitlines() + ['']:
        line = line.strip()
        if not line:
            finish();row = {};current = None;fuzzy = False;continue
        if line.startswith('#'):
            if line.startswith('#,') and 'fuzzy' in line[2:].replace(' ', '').split(','):fuzzy = True
            continue
        match = re.match(r'^(msgctxt|msgid_plural|msgid|msgstr(?:\[[0-9]+\])?)\s+(".*")$', line)
        if match:
            current, literal = match.groups()
            if current in row:raise ValueError('Repeated PO field: ' + current)
            row[current] = ''
        elif line.startswith('"'):
            if current is None:raise ValueError('PO continuation without field')
            literal = line
        else:raise ValueError('Invalid Gettext PO record')
        decoded = ast.literal_eval('u' + literal)
        if not isinstance(decoded, type('')):raise ValueError('Invalid PO string')
        row[current] += decoded
    return output


def context():
    addon = None
    try:
        import xbmcaddon
        addon = xbmcaddon.Addon(ADDON_ID)
    except (ImportError, AttributeError, RuntimeError):
        pass
    # Keep the fallback data in the same versioned component as this reader.
    # Kodi may update a dependency before the UI addon. Build copies these same
    # PO files into the UI addon for its native getLocalizedString API.
    root = os.path.join(os.path.dirname(__file__), '..', '..', 'resources')
    return addon, os.path.abspath(root)


def string_ids(root):
    with open(os.path.join(root, 'ui-string-ids.json'), 'rb') as stream:
        return json.loads(stream.read().decode('utf-8'))['strings']


def locales(root):
    folder = os.path.join(root, 'language');output = {}
    if not os.path.isdir(folder):return output
    for name in sorted(os.listdir(folder)):
        if not name.startswith('resource.language.'):continue
        path = os.path.join(folder, name, 'strings.po')
        if os.path.isfile(path):output[locale_tag(name[len('resource.language.'):])] = path
    return output


def catalogue(root, language):
    available = locales(root);tag = locale_tag(language);base = tag.split('-')[0]
    candidates = [tag] + sorted(k for k in available if k.split('-')[0] == base)
    for key in candidates:
        if key in available:
            try:
                with open(available[key], 'rb') as stream:return read_po(stream.read())
            except (IOError, OSError, UnicodeError, ValueError, SyntaxError):continue
    return {}
