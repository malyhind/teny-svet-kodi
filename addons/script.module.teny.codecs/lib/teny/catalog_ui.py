"""One event refresh for an already open Kodi catalogue, never a new timer."""
from __future__ import absolute_import,unicode_literals

class ArtworkRefresh(object):
    def __init__(self):self.pending=False;self.policy_pending=False
    def notify(self,sender,method):
        if sender=='script.teny.svet' and method.rsplit('.',1)[-1]=='catalog_art':self.pending=True
        if sender=='script.teny.svet' and method.rsplit('.',1)[-1]=='catalog_policy':self.policy_pending=True
    def apply(self,host):
        if not self.pending and not self.policy_pending:return False
        if host.getInfoLabel('Container.PluginName')!='script.teny.svet':return False
        artwork=self.pending and host.getInfoLabel('Container.Property(teny.catalog_art)')=='true'
        policy=self.policy_pending and host.getInfoLabel('Container.Property(teny.catalog_policy)')=='true'
        if not artwork and not policy:return False
        if not host.getCondVisibility('Window.IsActive(videos)') or host.getCondVisibility('System.HasModalDialog'):return False
        # Kodi's Refresh updates the same directory and restores selection by
        # its unchanged item URL. View type, history and sorting remain owned
        # by that native container; do not activate or replace its window.
        self.pending=False;self.policy_pending=False;host.executebuiltin('Container.Refresh');return True
