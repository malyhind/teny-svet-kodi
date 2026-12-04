"""Thumbnail library uses native settings, choices, Back and confirmation."""
import unittest
from unittest.mock import patch
import test_ui as ui

class ThumbnailSettings(unittest.TestCase):
    setUp=ui.UserInterfaceContract.setUp
    def respond(self,result=None,state=None):
        def sync(method,params=None):
            self.client.sync_calls.append((method,params or {}))
            if method=='thumbnails.state':return dict({'enabled':True,'collection':'all','done':1,'total':2,'stored':1,'stored_bytes':1024,'path':'/profile/catalog-thumbnails'},**(state or {}))
            return result or {}
        self.client.sync=sync
    def test_back_does_not_start_or_mutate_library(self):
        self.respond();ui.Dialog.answers=[-1];self.app.thumbnail_settings()
        self.assertEqual([m for m,p in self.client.sync_calls],['thumbnails.state'])
        self.assertTrue(ui.Dialog.options[-1]['useDetails'])
    def test_kids_and_default_folder_are_native_explicit_choices(self):
        self.respond();ui.Dialog.answers=[0,2,1,1,-1];self.app.thumbnail_settings()
        changes=[p for m,p in self.client.sync_calls if m=='thumbnails.configure']
        self.assertEqual(changes,[{'enabled':True,'collection':'kids'},{'folder':''}])
        self.assertNotIn('thumbnails.start',[m for m,p in self.client.sync_calls])
    def test_enabling_all_needs_no_separate_download_action(self):
        self.respond(state={'enabled':False});ui.Dialog.answers=[0,1,-1];self.app.thumbnail_settings()
        self.assertIn(('thumbnails.configure',{'enabled':True,'collection':'all'}),self.client.sync_calls)
        self.assertNotIn('thumbnails.start',[m for m,p in self.client.sync_calls])
        self.assertNotIn(self.app.tr('thumbnail_sync'),ui.Dialog.messages[0][1])
    def test_disabling_is_a_native_choice_and_does_not_clear_saved_files(self):
        self.respond();ui.Dialog.answers=[0,0,-1];self.app.thumbnail_settings()
        self.assertIn(('thumbnails.configure',{'enabled':False}),self.client.sync_calls)
        self.assertNotIn('thumbnails.clear',[m for m,p in self.client.sync_calls])
    def test_enabling_offline_keeps_choice_and_reports_network_state(self):
        self.respond({'offline':True});ui.Dialog.answers=[0,1,-1];self.app.thumbnail_settings()
        self.assertIn((self.app.tr('thumbnails'),self.app.tr('thumbnail_offline')),ui.Dialog.messages)
    def test_resume_or_retry_is_available_only_for_interrupted_work(self):
        for state,result,label in [({'paused':True},{'offline':True},'thumbnail_offline'),({'error':{'code':'transport.network'}},{'scheduled':False,'job_id':'active'},'loading')]:
            self.respond(result,state);ui.Dialog.answers=[2];self.app.thumbnail_settings()
            self.assertEqual(ui.Dialog.messages[-1],(self.app.tr('thumbnails'),self.app.tr(label)))
    def test_error_status_precedes_long_counts_so_native_heading_keeps_it_visible(self):
        self.respond(state={'error':{'code':'transport.network'},'total':6332});ui.Dialog.answers=[-1];self.app.thumbnail_settings()
        self.assertTrue(ui.Dialog.messages[0][0].startswith(self.app.tr('thumbnails')+' · '+self.app.tr('failed')+' · '))
    def test_clear_requires_native_confirmation_and_pause_is_explicit(self):
        for confirmed in (False,True):
            self.client.sync_calls=[];self.respond();ui.Dialog.answers=[2,3,-1]
            with patch.object(ui.Dialog,'yesno',return_value=confirmed,create=True):self.app.thumbnail_settings()
            methods=[m for m,p in self.client.sync_calls];self.assertIn('thumbnails.pause',methods)
            self.assertEqual('thumbnails.clear' in methods,confirmed)

if __name__=='__main__':unittest.main()
