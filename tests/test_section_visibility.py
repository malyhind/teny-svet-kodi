"""Section switches preserve content while hiding every catalogue projection."""
import hashlib,itertools,unittest
from pathlib import Path
import test_loading as loading
import test_browser as browser
from teny.database import DEFAULTS
from teny.policy import AccessPolicy
from teny.sections import KINDS,SETTINGS,enabled,visible
from teny.errors import TenyError

class Preferences:
    def __init__(self,values):self.values=values
    def get(self,key,content=None,author=None):return self.values.get(key,DEFAULTS.get(key,author))

class SectionPolicy(unittest.TestCase):
    def test_all_switch_combinations_include_aliases_and_explicit_kids_items(self):
        aliases={'film':'film','video':'film','slides':'slides','theatre':'theatre','hands':'hands','figure':'hands','lesson':'hands'}
        self.assertEqual(enabled({}),list(KINDS))
        for flags in itertools.product((False,True),repeat=4):
            values=dict((SETTINGS[kind],value) for kind,value in zip(KINDS,flags))
            for kind in KINDS:values['catalog_policy_'+kind]={'mode':'hide','hidden':[],'kids_added':['chosen']}
            policy=AccessPolicy(Preferences(values))
            for kind,section in aliases.items():
                with self.subTest(flags=flags,kind=kind):
                    item={'kind':kind,'content_key':'chosen','topics':['fairy-tales']}
                    expected=flags[KINDS.index(section)]
                    self.assertEqual(policy.allowed(item),expected)
                    self.assertEqual(policy.allowed(item,'kids'),expected)
                    self.assertEqual(visible(values,kind),expected)

class SectionBrowser(unittest.TestCase):
    setUp=browser.NativeBrowserContract.setUp
    browser=browser.NativeBrowserContract.browser
    def test_search_scope_excludes_hidden_sections_and_handles_old_hidden_selection(self):
        self.ui.settings.update(section_film_enabled=False,section_hands_enabled=False)
        self.ui.nav.enter('search','film',{'kind':'film','q':'needle'})
        browser.fixtures.Dialog.answers=[1,1,0]
        self.ui.collection_filters()
        self.assertEqual(browser.fixtures.Dialog.messages[1][1],[self.ui.tr(k) for k in ('all','slides','theatre')])
        self.assertEqual(self.ui.query['kind'],'slides');self.assertEqual(self.ui.query['q'],'needle')
    def test_hidden_roots_and_all_off_keep_standard_navigation_and_settings(self):
        self.ui.settings.update(dict((key,False) for key in SETTINGS.values()))
        self.browser().run();labels=[row[1].values['label'] for row in self.plugin.rows]
        for kind in KINDS:self.assertNotIn(self.ui.tr(kind),labels)
        for key in ('continue','favorites','downloaded','files','search'):self.assertIn(self.ui.tr(key),labels)
        self.assertEqual(self.plugin.properties['teny.catalog_policy'],'true')
        self.ui.settings[SETTINGS['slides']]=True;self.browser().run()
        labels=[row[1].values['label'] for row in self.plugin.rows]
        self.assertIn(self.ui.tr('slides'),labels);self.assertNotIn(self.ui.tr('film'),labels)

class SectionLifecycle(unittest.TestCase):
    setUp=loading.LoadingContract.setUp
    tearDown=loading.LoadingContract.tearDown
    start=loading.LoadingContract.start
    stop=loading.LoadingContract.stop
    wait=loading.LoadingContract.wait
    job=loading.LoadingContract.job
    film=loading.LoadingContract.film
    package=loading.LoadingContract.package
    offer=loading.LoadingContract.offer
    def test_all_sections_saved_favorites_history_restart_offline_and_restore(self):
        records=[]
        items=[self.film('film'),self.film('slides'),self.package('theatre','play')[0],
               self.package('hands','hands')[0],self.package('figure','bird')[0]]
        for item in items:
            job=self.job(self.actor.call('download',{'item':item})['job_id']);self.assertEqual(job['state'],'ready',job)
            copy=next(c for c in self.actor.call('copies',{'content_key':job['content_key']}) if c.get('copy_id')==job['copy_id'])
            self.actor.call('open',{'item':copy,'resume':False})
            self.wait(lambda s:s.get('frame') and self.actor.prepared and self.actor.session.resources_ready)
            self.actor.call('command',{'command':'pause'});self.actor.call('command',{'command':'close'})
            self.actor.call('favorites.toggle',{'content_key':copy['content_key']});records.append(copy)
        keys={row['content_key'] for row in records}
        before={str(p.relative_to(self.profile)):hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (Path(self.profile)/'storage').rglob('*') if p.is_file()}
        self.assertTrue(before)
        for kind in KINDS:self.actor.call('settings.set',{'key':SETTINGS[kind],'value':False})
        for view in (None,'favorites','downloaded'):
            result=self.actor.call('catalog.query',{'view':view,'limit':1})
            self.assertEqual(result['total'],0);self.assertEqual(result['items'],[])
        self.assertEqual(self.actor.call('history'),[])
        self.stop();self.fetch.online=False;calls=list(self.fetch.calls);self.start()
        for key in SETTINGS.values():self.assertFalse(self.actor.call('settings.get')['values'][key])
        self.assertEqual(self.actor.call('catalog.query',{'view':'downloaded'})['total'],0)
        self.actor.call('pin.set',{'pin':'1234'});self.actor.call('settings.close')
        with self.assertRaises(TenyError):self.actor.call('settings.set',{'key':SETTINGS['film'],'value':True})
        self.actor.call('pin.verify',{'pin':'1234'})
        for key in SETTINGS.values():
            for bad in ('true',1,None):
                with self.assertRaises(TenyError):self.actor.call('settings.set',{'key':key,'value':bad})
            self.actor.call('settings.set',{'key':key,'value':True})
        for view in ('favorites','downloaded'):
            self.assertEqual({row['content_key'] for row in self.actor.call('catalog.query',{'view':view})['items']},keys)
        self.assertEqual({row['content_key'] for row in self.actor.call('history')},keys)
        for copy in records:
            self.actor.call('open',{'item':copy,'resume':True})
            state=self.wait(lambda s:s.get('frame') and self.actor.prepared and self.actor.session.resources_ready)
            self.assertTrue(state['explicit_pause']);self.actor.call('command',{'command':'close'})
        after={str(p.relative_to(self.profile)):hashlib.sha256(p.read_bytes()).hexdigest()
               for p in (Path(self.profile)/'storage').rglob('*') if p.is_file()}
        self.assertEqual(before,after);self.assertEqual(self.fetch.calls,calls)

if __name__=='__main__':unittest.main()
