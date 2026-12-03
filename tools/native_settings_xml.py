#!/usr/bin/env python3
"""Generate the standard Kodi 17-compatible settings resource from one schema."""
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'addons/script.module.teny.codecs/lib'))
from teny import kodi_po
from teny.settings_schema import ACCESS, BY_KEY, CATEGORIES, PREFIX, encode, label
from teny.database import DEFAULTS


def resource():
    resources = ROOT / 'addons/script.module.teny.codecs/resources'
    ids = kodi_po.string_ids(str(resources))
    result = ET.Element('settings')
    enabled = 'String.IsEqual(Window(Home).Property(' + ACCESS + '),true)'
    for category, rows in CATEGORIES:
        group = ET.SubElement(result, 'category', label=str(ids[category]))
        for row in rows:
            if isinstance(row, tuple):
                kind, key = row
                if kind == 'heading':ET.SubElement(group, 'setting', type='lsep', label=str(ids[key]));continue
                attributes = dict(type='action', label=str(ids[label(key)]),
                                  action='RunScript(script.teny.svet,setting,' + key + ')')
                if key == 'unlock_settings':attributes['visible'] = '!' + enabled
                elif key not in ('info', 'project_site', 'application_site', 'project_channel', 'sources', 'licenses', 'news', 'jobs'):attributes['enable'] = enabled
            else:
                field = BY_KEY[row];key, kind, choices, names, unit = field
                attributes = dict(id=PREFIX + key, type=kind, label=str(ids[label(key)]),
                                  default=encode(field, DEFAULTS[key]), enable=enabled)
                if kind == 'enum':
                    attributes['lvalues' if names else 'values'] = '|'.join(str(ids[n]) for n in names) if names else '|'.join(str(v) for v in choices)
            ET.SubElement(group, 'setting', **attributes)
    ET.indent(result, space='  ')
    return ET.tostring(result, encoding='utf-8', xml_declaration=True) + b'\n'


if __name__ == '__main__':
    path = ROOT / 'addons/script.teny.svet/resources/settings.xml'
    path.write_bytes(resource())
    print(path)
