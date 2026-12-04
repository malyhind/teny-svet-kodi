"""Run the delivered builtin lifecycle using code and data extracted from ZIP."""
import json,os,shutil,sys,tempfile,time,unittest
from pathlib import Path
MODULE=Path(os.environ['TENY_BUILTIN_MODULE']) if os.environ.get('TENY_BUILTIN_MODULE') else None
OLD_MODULE=Path(os.environ['TENY_OLD_BUILTIN_MODULE']) if os.environ.get('TENY_OLD_BUILTIN_MODULE') else None
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str((MODULE or ROOT/'addons/script.module.teny.codecs')/'lib'))
from teny.service import Actor
from teny.gateway import save_private
from teny.content_language import metadata_text
from teny.errors import TenyError

class Offline(object):
    scope='public'
    def __init__(self):self.calls=[]
    def download(self,url,*args,**kwargs):self.calls.append(url);raise TenyError('transport.offline')
    bytes=download
    json=download

@unittest.skipUnless(MODULE,'Set TENY_BUILTIN_MODULE to an extracted final module ZIP')
class FinalBuiltinClient(unittest.TestCase):
    def setUp(self):
        self.temp=Path(tempfile.mkdtemp(prefix='teny-final-builtins-'));self.profile=self.temp/'profile';self.profile.mkdir()
        save_private(str(self.profile/'network.json'),{'online':False,'public_base':'https://site.test'})
        self.fetch=Offline();self.actor=None;self.start(MODULE)
        self.actor.call('settings.set',{'key':'ui_language','value':'en'})
        # This isolated data/state test has no Kodi decoder host. Native
        # playback is exercised separately in the installed Kodi client.
        for key in ('voice_mode_theatre','voice_mode_hands'):
            self.actor.call('settings.set',{'key':key,'value':'off'})
        self.actor.call('music.configure',{'selection':{'mode':'off'}})
    def start(self,module):
        self.actor=Actor(str(module),str(self.profile),fetcher_factory=lambda scope:self.fetch).start()
        self.assertTrue(self.actor.ready.wait(3));self.actor.call('health')
    def stop(self):
        if self.actor:
            self.actor.call('shutdown');self.actor.thread.join(5);self.assertFalse(self.actor.thread.is_alive());self.actor=None
    def tearDown(self):self.stop();shutil.rmtree(self.temp)
    def wait(self,predicate):
        end=time.monotonic()+30
        while time.monotonic()<end:
            state=self.actor.call('snapshot')
            if state.get('error'):self.fail(str(state['error']))
            if predicate(state):return state
            time.sleep(.02)
        self.fail('Changed builtin path did not settle')
    def prepared(self):
        state=self.wait(lambda s:s.get('frame') and self.actor.prepared and self.actor.session.resources_ready)
        self.actor.call('frame_published',{'generation':state['generation'],'sequence':state['sequence']})
        return self.wait(lambda s:not s.get('text_preparing') and (not s.get('caption') or bool(s.get('caption_layout'))))
    def item(self,ident):return next(row for row in self.actor.catalog.bundled if row['id']==ident)
    def open(self,item,resume=False):self.actor.call('open',{'item':item,'resume':resume});return self.prepared()
    def close(self):self.actor.call('command',{'command':'close'})
    def jump(self,index):
        self.actor.call('command',{'command':'pause'});self.actor.call('command',{'command':'jump','index':index})
        return self.prepared()
    def job(self,ident):
        state=self.wait(lambda s:any(j['id']==ident and j['state'] in ('ready','failed','cancelled') for j in s['jobs']))
        job=next(j for j in state['jobs'] if j['id']==ident);self.assertEqual(job['state'],'ready',job);return job

    @unittest.skipUnless(OLD_MODULE,'Set TENY_OLD_BUILTIN_MODULE for upgrade acceptance')
    def test_old_bundled_progress_rebinds_by_stable_ids_and_restarts_offline(self):
        self.stop();self.start(OLD_MODULE);self.actor.call('settings.set',{'key':'ui_language','value':'en'})
        saved={}
        for ident in ('repka','catalog-zveri','giraffe'):
            item=self.item(ident);self.open(item);state=self.jump(1)
            saved[ident]=(item['content_key'],state['caption_state']['unit_id'])
            self.close()
        self.stop();self.start(MODULE)
        for restart in range(2):
            history=self.actor.call('history',{'artwork':True})
            for ident,(key,unit_id) in saved.items():
                current=self.item(ident);row=next(h for h in history if h['content_key']==key)
                meta=json.loads(row['metadata_json'])
                self.assertEqual(metadata_text(meta,'en')['title'],current['titles']['en'])
                self.assertEqual((row['revision_key'],row['copy_id']),(current['revision_key'],current['copy_id']))
                ref=dict(content_key=key,revision_key=row['revision_key'],copy_id=row['copy_id'])
                state=self.open(ref,True)
                self.assertEqual(state['index'],1);self.assertEqual(state['caption_state']['unit_id'],unit_id)
                self.assertTrue(state['explicit_pause']);self.close()
            if not restart:self.stop();self.start(MODULE)
        self.assertEqual(self.fetch.calls,[])

    def test_figure_auto_manual_and_page_resume_keep_pose_and_media(self):
        current=self.item('giraffe');self.open(current);state=self.jump(1)
        self.assertEqual(self.actor.call('text.languages')['selected'],'en')
        self.assertEqual(self.actor.prepared.units[1]['title'],current['poses'][1]['titles']['en'])
        self.assertIn('Bring the forearms',state['caption'])
        layout=state['caption_layout'];self.assertGreater(layout['page_count'],1)
        turned=self.actor.call('command',dict(command='caption_turn',generation=state['generation'],cue_index=0,
            direction=1,page=layout['page'],page_count=layout['page_count']))
        self.assertEqual(turned['caption_layout']['page'],1)
        self.close();self.stop();self.start(MODULE);state=self.open(self.item('giraffe'),True)
        self.assertEqual(state['index'],1);self.assertEqual(state['caption_layout']['page'],1)
        before=self.actor.call('snapshot');plan=self.actor.plan
        self.actor.call('command',{'command':'text_preference','key':'text_language','value':'de-DE'})
        changed=self.wait(lambda s:not s.get('text_preparing') and self.actor.prepared.language=='de')
        for key in ('index','generation','session_id','time_ms','transport_intent','explicit_pause'):self.assertEqual(changed[key],before[key])
        self.assertIs(self.actor.plan,plan);self.assertEqual(self.actor.prepared.units[1]['title'],current['poses'][1]['titles']['de'])
        self.actor.call('settings.set',{'key':'ui_language','value':'fr'})
        self.assertEqual(self.actor.call('text.languages')['selected'],'de')
        self.close();self.stop();self.start(MODULE);state=self.open(self.item('giraffe'),True)
        self.assertEqual(self.actor.call('text.languages')['preference'],'de-DE');self.assertEqual(state['index'],1)
        self.actor.call('command',{'command':'text_preference','key':'text_language','value':'auto'})
        self.wait(lambda s:not s.get('text_preparing') and self.actor.prepared.language=='fr')
        self.assertEqual(self.actor.prepared.units[1]['title'],current['poses'][1]['titles']['fr'])
        self.assertEqual(self.fetch.calls,[])

    def test_lesson_selected_storage_offline_cleanup_delete_retains_builtin_and_progress(self):
        selected=self.temp/'selected';selected.mkdir();self.actor.call('settings.set',{'key':'save_folder','value':str(selected)})
        item=self.item('catalog-zveri');original=Path(item['path']);original_bytes=original.read_bytes()
        job=self.job(self.actor.call('download',{'item':dict(item,general_card=True)})['job_id'])
        copy=next(c for c in self.actor.call('copies',{'content_key':item['content_key']}) if c.get('copy_id')==job['copy_id'])
        self.assertTrue(copy['managed_uri'].startswith(str(selected)));self.open(copy);self.jump(1)
        self.actor.call('command',{'command':'text_preference','key':'text_language','value':'es'})
        self.wait(lambda s:not s.get('text_preparing'));self.close();self.stop();self.start(MODULE)
        self.actor.call('storage.clear_temp');self.open(copy,True)
        self.assertEqual(self.actor.session.index,1);self.assertEqual(self.actor.prepared.language,'es');self.close()
        self.job(self.actor.call('storage.delete',{'content_key':item['content_key'],'copy_id':job['copy_id']})['job_id'])
        state=self.open(self.item('catalog-zveri'),True)
        self.assertEqual(state['index'],1);self.assertEqual(self.actor.call('text.languages')['preference'],'es')
        self.assertEqual(original.read_bytes(),original_bytes);self.assertEqual(self.fetch.calls,[])

if __name__=='__main__':unittest.main()
