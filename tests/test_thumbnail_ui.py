"""Thumbnail library uses native settings, choices, Back and confirmation."""
import unittest
from unittest.mock import patch
import test_ui as ui

class ThumbnailSettings(unittest.TestCase):
    setUp=ui.UserInterfaceContract.setUp
    def respond(self,result=None):
        def sync(method,params=None):
            self.client.sync_calls.append((method,params or {}))
            if method=='thumbnails.state':return {'collection':'all','done':1,'total':2,'stored':1,'stored_bytes':1024,'path':'/profile/catalog-thumbnails'}
            return result or {}
        self.client.sync=sync
    def test_back_does_not_start_or_mutate_library(self):
        self.respond();ui.Dialog.answers=[-1];self.app.thumbnail_settings()
        self.assertEqual([m for m,p in self.client.sync_calls],['thumbnails.state'])
        self.assertTrue(ui.Dialog.options[-1]['useDetails'])
    def test_kids_and_default_folder_are_native_explicit_choices(self):
        self.respond();ui.Dialog.answers=[0,1,1,1,-1];self.app.thumbnail_settings()
        changes=[p for m,p in self.client.sync_calls if m=='thumbnails.configure']
        self.assertEqual(changes,[{'collection':'kids'},{'folder':''}])
    def test_offline_or_running_job_is_reported_without_false_ready_message(self):
        for result,label in [({'offline':True},'thumbnail_offline'),({'scheduled':False,'job_id':'active'},'loading')]:
            self.respond(result);ui.Dialog.answers=[2];self.app.thumbnail_settings()
            self.assertEqual(ui.Dialog.messages[-1],(self.app.tr('thumbnails'),self.app.tr(label)))
    def test_clear_requires_native_confirmation_and_pause_is_explicit(self):
        for confirmed in (False,True):
            self.client.sync_calls=[];self.respond();ui.Dialog.answers=[3,4,-1]
            with patch.object(ui.Dialog,'yesno',return_value=confirmed,create=True):self.app.thumbnail_settings()
            methods=[m for m,p in self.client.sync_calls];self.assertIn('thumbnails.pause',methods)
            self.assertEqual('thumbnails.clear' in methods,confirmed)

if __name__=='__main__':unittest.main()
