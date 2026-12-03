# -*- coding: utf-8 -*-
from __future__ import absolute_import, unicode_literals
from .compat import text
from . import kodi_po

# Authoritative strings live only in standard Kodi PO resources.
_ADDON, _RESOURCES = kodi_po.context()
STRING_IDS = kodi_po.string_ids(_RESOURCES)
_EN = kodi_po.catalogue(_RESOURCES, 'en')


def automatic(system, locales):
    tag = kodi_po.locale_tag(system or 'en');base = tag.split('-')[0]
    if base in ('ru', 'kk', 'uk'):return 'ru'
    if base == 'en':return 'en'
    available = sorted(set(kodi_po.locale_tag(v) for v in locales))
    if tag in available:return tag
    if base in available:return base
    matching = [v for v in available if v.split('-')[0] == base]
    return matching[0] if matching else 'en'


class Localizer(object):
    def __init__(self, language='ru', system='en', native=None, resources=None):
        self.system = kodi_po.locale_tag(system)
        self.resources = resources or _RESOURCES
        self.language = automatic(system, kodi_po.locales(self.resources)) if language == 'auto' else language
        self.native = _ADDON if native is None else native
        self.catalogue = kodi_po.catalogue(self.resources, self.language)
        if not self.catalogue:self.language = 'en';self.catalogue = _EN
        available=kodi_po.locales(self.resources);tag=kodi_po.locale_tag(self.language)
        candidates=[tag]+sorted(v for v in available if v.split('-')[0]==tag.split('-')[0])
        self.resource_locale=next((v for v in candidates if v in available),None)

    def __call__(self, name):
        ident = STRING_IDS.get(name)
        if ident is None:return name
        # Kodi's API follows its global locale. Use it when that locale is the
        # selected one; an explicit different UI locale reads the same PO data.
        system=self.system.rstrip('-')
        row = self.catalogue.get(ident, {})
        if self.native and row.get('msgstr') and self.resource_locale and system in (self.resource_locale,self.resource_locale.split('-')[0]):
            value = text(self.native.getLocalizedString(ident))
            if value:return value
        return row.get('msgstr') or _EN[ident].get('msgstr') or _EN[ident]['msgid']

    def languages(self):
        output = []
        for tag in kodi_po.locales(self.resources):
            rows = kodi_po.catalogue(self.resources, tag)
            if not rows:continue
            code = {'ru-ru':'ru','en-gb':'en'}.get(tag, tag)
            name = rows.get(STRING_IDS['language_name'], {}).get('msgstr') or tag
            output.append({'value':code, 'name':name})
        return sorted(output, key=lambda row:({'ru':0,'en':1}.get(row['value'],2), row['value']))

    def selection(self, value):
        tag = kodi_po.locale_tag(value)
        rows = self.languages();values = [row['value'] for row in rows]
        if tag in values:return tag
        if tag in ('ru-ru','en-gb'):return {'ru-ru':'ru','en-gb':'en'}[tag]
        matching = [row['value'] for row in rows if row['value'].split('-')[0] == tag.split('-')[0]]
        return matching[0] if matching else 'en'

    def language_name(self, value):
        chosen = self.selection(value)
        return next((row['name'] for row in self.languages() if row['value'] == chosen), 'English')


def theme(setting):
    if setting in ('light', 'dark'):return setting
    from .kodi_appearance import system_theme
    return system_theme()['theme']
