from __future__ import absolute_import,division,unicode_literals
import os
import json
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,os.path.join(ROOT,'addons/script.module.teny.codecs/lib'))
from teny.service import Actor
from teny.image import Image
from teny.gateway import save_private

class ActorContract(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.mkdtemp(prefix='teny-actor-');module=os.path.join(self.folder,'module');profile=os.path.join(self.folder,'profile')
        os.makedirs(os.path.join(module,'resources'));os.makedirs(profile)
        shutil.copy2(os.path.join(ROOT,'docs/spec/contracts/profile-schema.sql'),os.path.join(module,'resources/profile-schema.sql'))
        save_private(os.path.join(profile,'network.json'),{'online':False})
        self.image=os.path.join(self.folder,'source.png');Image.solid(2,2).save(self.image)
        self.actor=Actor(module,profile).start();self.assertTrue(self.actor.ready.wait(2));self.actor.call('health')
    def tearDown(self):
        self.actor.call('shutdown');self.actor.thread.join(3);self.assertFalse(self.actor.thread.is_alive());shutil.rmtree(self.folder)
    def prepared(self,timeout=2):
        deadline=time.time()+timeout
        while time.time()<deadline:
            value=self.actor.call('snapshot')
            if value.get('frame') and self.actor.prepared and self.actor.session.resources_ready:return value
            time.sleep(0.01)
        self.fail('Preparation did not complete: '+repr(value))
    def test_local_import_frame_barrier_history_and_offline_reopen(self):
        self.actor.call('open',{'item':{'path':self.image,'kind':'film','title':'Source'},'resume':False})
        value=self.prepared();self.assertEqual(value['phase'],'preparing');self.assertNotEqual(value['frame'],self.image)
        self.actor.call('frame_published',{'generation':value['generation'],'sequence':value['sequence']})
        value=self.actor.call('command',{'command':'pause'});self.assertEqual(value['phase'],'paused')
        self.actor.call('command',{'command':'close'})
        history=self.actor.call('history');self.assertEqual(len(history),1)
        self.actor.call('open',{'content_key':history[0]['content_key'],'resume':True})
        value=self.prepared();self.assertTrue(value['explicit_pause']);self.assertFalse(value['resume_required'])
    def test_command_from_previous_session_does_not_control_new_session(self):
        first=self.actor.call('open',{'item':{'path':self.image,'kind':'film'}})
        second=self.actor.call('open',{'item':{'path':self.image,'kind':'film'}})
        state=self.actor.call('command',{'session_id':first['session_id'],'command':'close'})
        self.assertEqual(state['session_id'],second['session_id']);self.assertNotEqual(state['phase'],'closed')
    def test_bad_command_does_not_terminate_state_owner(self):
        with self.assertRaises(Exception):self.actor.call('unknown.command')
        self.assertEqual(self.actor.call('health')['profile_schema'],1)
    def test_topic_rpc_is_read_only_and_remains_available_with_closed_pin_session(self):
        self.actor.call('catalog.configure',{'kind':'film','patch':{'policy':{'kids_topics':['history','adults']}}})
        self.actor.call('catalog.configure',{'kind':'slides','patch':{'policy':{'kids_topics':['nature']}}})
        self.actor.call('pin.set',{'pin':'1234'});self.actor.call('settings.close')
        self.assertEqual(self.actor.call('catalog.topics',{'kind':'film','collection':'kids'}),{'topics':['history']})
        self.assertEqual(self.actor.call('catalog.topics',{'kind':'slides','collection':'kids'}),{'topics':['nature']})
        union=self.actor.call('catalog.topics',{'collection':'kids'})['topics']
        self.assertIn('nature',union);self.assertIn('history',union);self.assertNotIn('adults',union)
        self.assertFalse(self.actor.call('settings.access'))
    def test_entry_rpc_preserves_independent_choices_for_all_four_sections(self):
        cases=[('film',{'mode':'kids','topic':'fairy-tales'},{'collection':'kids','topic':'fairy-tales'}),
               ('slides',{'mode':'topic','topic':'nature'},{'topic':'nature'}),
               ('theatre',{'mode':'all'},{}),('hands',{'mode':'kids','topic':'poetry'},{'collection':'kids','topic':'poetry'})]
        for kind,entry,query in cases:self.actor.call('catalog.configure',{'kind':kind,'patch':{'entry':entry}})
        for kind,entry,query in cases:self.assertEqual(self.actor.call('catalog.enter',{'kind':kind})['entry_query'],query)
        for kind in ['figure','lesson']:self.assertEqual(self.actor.call('catalog.enter',{'kind':kind})['entry_query'],cases[-1][2])
        before=self.actor.call('catalog.settings',{'kind':'slides'})
        self.actor.call('catalog.configure',{'kind':'film','patch':{'policy':{'mode':'only','shown':[]}}})
        self.assertEqual(self.actor.call('catalog.settings',{'kind':'slides'}),before)
    def test_native_item_reference_is_resolved_against_exact_copy_and_policy(self):
        self.actor.call('open',{'item':{'path':self.image,'kind':'film'},'resume':False});state=self.prepared()
        self.actor.call('command',{'command':'close'})
        item=self.actor.call('catalog.item',{'item':{'content_key':state['content_key'],'revision_key':state['revision_key'],'catalogued':True,'path':'/forged'}})
        self.assertNotEqual(item.get('path'),'/forged');self.assertEqual(item['revision_key'],state['revision_key'])
        self.actor.call('catalog.configure',{'kind':'film','patch':{'policy':{'mode':'only','shown':[]}}})
        with self.assertRaises(Exception):self.actor.call('catalog.item',{'item':{'content_key':state['content_key'],'catalogued':True}})
    def test_native_favourites_shelf_is_offline_and_policy_does_not_delete_saved_choice(self):
        self.actor.call('open',{'item':{'path':self.image,'kind':'film'},'resume':False});state=self.prepared();self.actor.call('command',{'command':'close'})
        self.actor.call('favorites.toggle',{'content_key':state['content_key']})
        self.assertEqual(self.actor.call('catalog.query',{'view':'favorites'})['total'],1)
        self.assertEqual(self.actor.call('catalog.query',{'view':'downloaded'})['total'],0)
        self.actor.call('catalog.configure',{'kind':'film','patch':{'policy':{'mode':'only','shown':[]}}})
        self.assertEqual(self.actor.call('catalog.query',{'view':'favorites'})['total'],0)
        self.actor.call('catalog.configure',{'kind':'film','patch':{'policy':{'mode':'hide'}}})
        self.assertEqual(self.actor.call('catalog.query',{'view':'favorites'})['items'][0]['content_key'],state['content_key'])
    def test_artwork_uses_registered_offline_copy_and_separate_protected_cleanup(self):
        profile=os.path.join(self.folder,'profile')
        save_private(os.path.join(profile,'domain.json'),{'port':19231,'token':'test-capability'})
        self.actor.call('open',{'item':{'path':self.image,'kind':'film'},'resume':False});state=self.prepared()
        self.actor.call('command',{'command':'close'})
        rows=self.actor.call('catalog.query',{'kind':'film','artwork':True})['items']
        self.assertEqual(len(rows),1);key=rows[0]['artwork']['key']
        cached=self.actor.artwork.obtain(key)[0];self.assertTrue(os.path.isfile(cached))
        history=self.actor.call('history',{'artwork':True});self.assertEqual(history[0]['artwork']['key'],key)
        self.actor.call('storage.clear_temp');self.assertTrue(os.path.isfile(cached));self.assertTrue(os.path.isfile(self.image))
        self.assertEqual(self.actor.call('catalog.query',{'kind':'film','artwork':True})['items'][0]['artwork']['local_path'],cached)
        self.actor.call('pin.set',{'pin':'1234'});self.actor.call('settings.close')
        import types
        from unittest.mock import patch
        events=[]
        with patch.object(self.actor.media,'xbmc',types.SimpleNamespace(executebuiltin=events.append),create=True):
            with self.assertRaises(Exception):self.actor.call('storage.clear_covers')
            self.assertFalse(events);self.assertTrue(os.path.isfile(cached));self.actor.call('pin.verify',{'pin':'1234'})
            self.actor.call('storage.clear_covers');self.assertEqual(events,['NotifyAll(script.teny.svet,catalog_policy)'])
        self.assertFalse(os.path.exists(cached));self.assertTrue(os.path.isfile(self.image))
        self.assertTrue(os.path.isfile(self.actor.artwork.obtain(key)[0]))
    def test_missing_optional_repository_does_not_prevent_offline_service_startup(self):
        import types
        from unittest.mock import patch
        self.actor.call('shutdown');self.actor.thread.join(3)
        module=os.path.join(self.folder,'module')
        config={'line':'modern','info_url':'https://example.test/addons.xml','datadir':'https://example.test/'}
        with open(os.path.join(module,'resources/release-config.json'),'w') as stream:json.dump(config,stream)
        api=types.ModuleType('xbmcaddon')
        def addon(ident):
            if ident in ('repository.teny.svet','script.module.teny.openmpt'):raise RuntimeError('Unknown addon')
            return types.SimpleNamespace(getAddonInfo=lambda key:'1.0.0')
        api.Addon=addon
        with patch.dict(sys.modules,{'xbmcaddon':api}):
            self.actor=Actor(module,os.path.join(self.folder,'profile')).start();self.assertTrue(self.actor.ready.wait(2))
            self.assertEqual(self.actor.call('health')['profile_schema'],1)
    def test_enabling_pin_keeps_current_settings_session_until_explicit_close(self):
        self.assertTrue(self.actor.call('settings.access'));self.actor.call('pin.set',{'pin':'1234'})
        self.assertTrue(self.actor.call('settings.access'));self.actor.call('settings.set',{'key':'frame_seconds','value':9})
        self.actor.call('settings.close');self.assertFalse(self.actor.call('settings.access'))
        with self.assertRaises(Exception):self.actor.call('settings.set',{'key':'frame_seconds','value':10})
        self.assertEqual(self.actor.call('settings.get')['values']['frame_seconds'],9)
    def test_caption_preference_is_per_work_and_does_not_prepare_audio_again(self):
        self.actor.call('open',{'item':{'path':self.image},'resume':False});state=self.prepared()
        before=self.actor.call('snapshot');changed=self.actor.call('command',{'command':'text_enabled','enabled':False})
        self.assertEqual(changed['generation'],before['generation']);self.assertEqual(changed['frame'],before['frame']);self.assertFalse(changed['text_enabled'])
        self.assertTrue(self.actor.call('settings.get')['values']['text_enabled'])
        self.actor.call('command',{'command':'close'});self.actor.call('open',{'content_key':state['content_key'],'resume':True})
        self.prepared();self.assertFalse(self.actor.call('snapshot')['text_enabled'])
        self.actor.call('settings.set',{'key':'text_enabled','value':True});self.assertFalse(self.actor.call('snapshot')['text_enabled'])
        changed=self.actor.call('command',{'command':'text_reset'});self.assertTrue(changed['text_enabled'])
        generation=changed['generation'];self.actor.call('settings.set',{'key':'text_enabled','value':False})
        changed=self.actor.call('snapshot');self.assertFalse(changed['text_enabled']);self.assertEqual(changed['generation'],generation)
    def test_full_text_uses_primary_language_and_keeps_all_original_paragraphs(self):
        path=self.package('text-language',text='text.json',language='ru')
        with zipfile.ZipFile(path,'a') as archive:archive.writestr('text.json',json.dumps({'locales':{'ru':{'paragraphs':[{'text':'Russian'}]},'en':{'paragraphs':[{'text':'First entire paragraph'},{'text':'Second entire paragraph'}]}}}))
        self.actor.call('settings.set',{'key':'text_language','value':'en-GB'})
        self.actor.call('open',{'item':{'path':path},'resume':False});self.prepared()
        self.assertEqual(self.actor.call('full_text'),'First entire paragraph\n\nSecond entire paragraph')
    def test_snapshot_serial_increases_across_commands_and_polling(self):
        self.actor.call('open',{'item':{'path':self.image},'resume':False});self.prepared()
        a=self.actor.call('snapshot');b=self.actor.call('command',{'command':'open_control'});c=self.actor.call('snapshot')
        self.assertLess(a['snapshot_serial'],b['snapshot_serial']);self.assertLess(b['snapshot_serial'],c['snapshot_serial'])
    def test_native_caption_page_and_pause_restore_after_exact_offline_reopen(self):
        from pathlib import Path
        sys.path.insert(0,os.path.join(ROOT,'tools'))
        from probe_kodi_viewer import fixture
        fixture(Path(self.folder));path=os.path.join(self.folder,'viewer-fixture.teny')
        self.actor.call('open',{'item':{'path':path},'resume':False});state=self.prepared(timeout=30)
        self.actor.call('command',{'command':'pause'})
        changed=self.actor.call('command',{'command':'caption_turn','generation':state['generation'],'cue_index':0,'direction':1,'page':0,'page_count':3})
        self.assertTrue(changed['caption_manual']);self.assertEqual(changed['caption_visual_page'],1)
        self.assertEqual(changed['frame'],state['frame']);self.assertEqual(changed['generation'],state['generation'])
        self.actor.call('command',{'command':'close'});self.actor.call('open',{'content_key':state['content_key'],'resume':True})
        restored=self.prepared(timeout=30);self.assertTrue(restored['caption_manual']);self.assertEqual(restored['caption_visual_page'],1);self.assertTrue(restored['explicit_pause'])
    def package(self,name='copy',**metadata):
        path=os.path.join(self.folder,name+'.cbz')
        manifest=dict(format='teny-film-1',id='same-work',title=name,frames=['frame.png']);manifest.update(metadata)
        with zipfile.ZipFile(path,'w') as archive:
            archive.writestr('film.json',json.dumps(manifest));archive.write(self.image,'frame.png')
        return path
    def wait_for(self,predicate):
        deadline=time.time()+2
        while time.time()<deadline:
            state=self.actor.call('snapshot')
            if predicate(state):return state
            time.sleep(0.01)
        self.fail('Expected actor state, got '+repr(state))
    def test_exact_selected_copy_uses_its_release_metadata_and_bytes(self):
        for name,title in [('one','Old title'),('two','New title')]:
            path=self.package(name,title=title,revision=name)
            self.actor.call('open',{'item':{'path':path},'resume':False});state=self.prepared()
            self.actor.call('command',{'command':'close'})
        copies=self.actor.call('copies',{'content_key':state['content_key']})
        self.assertEqual(len(copies),2);self.assertEqual({i['title'] for i in copies},{'Old title','New title'})
        selected=next(i for i in copies if i['title']=='Old title')
        # A stale card path must not override the chosen registered copy.
        selected['path']='/stale-or-forged';self.actor.call('open',{'item':selected,'resume':False});state=self.prepared()
        self.assertEqual(state['revision_key'],selected['revision_key']);self.assertEqual(state['current']['title'],'Old title')
        self.assertEqual(self.actor.prepared.path,os.path.join(self.folder,'one.cbz'))
    def test_resume_cancel_keeps_saved_position_and_does_not_start_preparation(self):
        self.actor.call('open',{'item':{'path':self.image},'resume':False});state=self.prepared()
        self.actor.call('command',{'command':'pause'});self.actor.call('command',{'command':'close'})
        previous=self.actor.call('history')[0]['position_json']
        self.actor.call('open',{'content_key':state['content_key']})
        state=self.wait_for(lambda s:s.get('resume_required'));self.assertIn('title',state['resume'])
        state=self.actor.call('resume.choose',{'choice':'cancel','session_id':state['session_id']})
        self.assertEqual(state['phase'],'closed');self.assertFalse(state['resume_required'])
        self.assertFalse(self.actor.session.units);self.assertEqual(self.actor.call('history')[0]['position_json'],previous)
    def test_direct_file_open_rechecks_policy_against_real_package_metadata(self):
        path=self.package('adult',adults=True)
        self.actor.call('open',{'item':{'path':path,'adults':False,'title':'Disguised'}})
        state=self.wait_for(lambda s:s.get('phase')=='error')
        self.assertEqual(state['error']['code'],'policy.denied');self.assertIsNone(self.actor.prepared)
        self.assertFalse(self.actor.call('history'));self.assertFalse(self.actor.call('catalog.query',{'kind':'film'})['items'])
    def test_resume_and_frame_ack_from_old_session_are_ignored(self):
        first=self.actor.call('open',{'item':{'path':self.image},'resume':False});self.prepared()
        second=self.actor.call('open',{'item':{'path':self.image},'resume':False});state=self.prepared()
        result=self.actor.call('resume.choose',{'choice':'cancel','session_id':first['session_id']})
        self.assertEqual(result['session_id'],second['session_id']);self.assertNotEqual(result['phase'],'closed')
        result=self.actor.call('frame_published',{'generation':state['frame_generation'],'sequence':state['sequence'],'session_id':first['session_id']})
        self.assertFalse(self.actor.session.published)

if __name__=='__main__':unittest.main()
