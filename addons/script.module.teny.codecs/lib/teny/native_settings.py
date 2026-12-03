# -*- coding: utf-8 -*-
"""Native settings callbacks belong to the user-facing addon ID (Kodi 17+)."""
from __future__ import absolute_import, unicode_literals
from .settings_schema import ACCESS, BY_KEY, PREFIX, changes, projection


class SettingsProjection(object):
    def __init__(self, addon, client, home, addon_factory=None):
        self.addon, self.client, self.home = addon, client, home
        self.addon_factory = addon_factory
        self.previous = {}

    def reload(self):
        # Kodi can retain another Addon instance for the browser/dialog. A
        # long-running service must read a fresh instance after native OK.
        if self.addon_factory:self.addon = self.addon_factory()

    def read(self):
        self.reload()
        return dict((key, self.addon.getSetting(PREFIX + key)) for key in BY_KEY)

    def refresh(self):
        self.reload()
        data = self.client.sync('settings.get')
        current = dict(data['values'])
        if 'online' in data:current['online'] = data['online']
        values = projection(current)
        self.previous = values
        for key, value in values.items():
            if self.addon.getSetting(PREFIX + key) != value:self.addon.setSetting(PREFIX + key, value)
        accessible = self.client.sync('settings.access')
        self.home.setProperty(ACCESS, 'true' if accessible else '')

    def apply(self):
        pending = changes(self.previous, self.read())
        if not pending:return
        # All writes retain the existing PIN, quota and text/audio validation.
        try:
            for key, value in pending:self.client.sync('settings.set', {'key': key, 'value': value})
        finally:self.refresh()

    def close(self):
        self.client.sync('settings.close')
        self.refresh()


def run():
    import xbmc
    import xbmcaddon
    import xbmcgui
    from .client import Client
    from .compat import translate_path
    from .compat import monotonic
    from .app import App
    from .catalog_ui import ArtworkRefresh
    artwork_refresh=ArtworkRefresh()

    class Monitor(xbmc.Monitor):
        dirty = False
        def onSettingsChanged(self):self.dirty = True
        def onNotification(self,sender,method,data):artwork_refresh.notify(sender,method)

    addon = xbmcaddon.Addon('script.teny.svet')
    monitor = Monitor()
    client = Client(translate_path(addon.getAddonInfo('profile')))
    mirror = SettingsProjection(addon, client, xbmcgui.Window(10000),
                                lambda: xbmcaddon.Addon('script.teny.svet'))
    ready = False
    was_open = False
    refreshed = 0
    last_failure = None
    xbmc.log('Teny: native settings monitor started', xbmc.LOGINFO)
    try:
        while not monitor.abortRequested():
            try:
                opened = xbmc.getCondVisibility('Window.IsVisible(addonsettings)')
                if not ready:
                    mirror.refresh();monitor.dirty = False;ready = True
                # The native dialog owns its pending edits until OK/Cancel.
                # Flush saved values before closing the one PIN session, even
                # if the settings notification arrives after the dialog closes.
                if not opened and (monitor.dirty or was_open):
                    monitor.dirty = False
                    try:mirror.apply()
                    except Exception as error:
                        mirror.refresh()
                        app = App(client, addon, monitor);app.prepare();app.error(error)
                if was_open and not opened:mirror.close()
                if not opened and monotonic() - refreshed >= 5:
                    mirror.refresh();refreshed = monotonic()
                was_open = opened
                artwork_refresh.apply(xbmc)
                last_failure = None
            except Exception as error:
                # Domain service may still be starting or restarting. No UI
                # values become authoritative and no profile is recreated.
                ready = False
                failure = (type(error).__name__, getattr(error, 'code', ''))
                if failure != last_failure:
                    xbmc.log('Teny: native settings monitor failed: ' + ': '.join(failure), xbmc.LOGERROR)
                    last_failure = failure
            monitor.waitForAbort(.5 if ready else 1)
    finally:
        try:
            if ready:mirror.apply()
            client.sync('settings.close')
        except Exception:pass
        xbmcgui.Window(10000).setProperty(ACCESS, '')
        client.close()
