import json,shutil,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'addons/script.module.teny.codecs/lib'))
from teny.database import Database,Preferences
from teny.policy import AccessPolicy
from teny.catalog_settings import CatalogSettings
from teny.errors import TenyError
class CatalogueSettings(unittest.TestCase):
    def setUp(self):
        self.tmp=Path(tempfile.mkdtemp(prefix='teny-catalog-settings-'));self.path=self.tmp/'profile.sqlite'
        self.db=Database(str(self.path),str(ROOT/'docs/spec/contracts/profile-schema.sql'));self.prefs=Preferences(self.db)
        self.defaults={'editions':{'film':['child-film'],'slides':['child-slide']},'topics':['fairy-tales']}
        self.access=AccessPolicy(self.prefs,defaults=self.defaults);self.settings=CatalogSettings(self.prefs,self.access)
    def tearDown(self):self.db.close();shutil.rmtree(self.tmp)
    def test_entry_persists_per_kind_and_hands_tabs_share_only_their_own_setting(self):
        self.settings.configure('film',{'entry':{'mode':'kids','topic':'fairy-tales'}})
        self.settings.configure('hands',{'entry':{'mode':'topic','topic':'nature'}})
        self.assertEqual(self.settings.query('film'),{'collection':'kids','topic':'fairy-tales'})
        self.assertEqual(self.settings.query('slides'),{});self.assertEqual(self.settings.query('theatre'),{})
        for kind in ['hands','lesson','figure']:self.assertEqual(self.settings.query(kind),{'topic':'nature'})
        self.db.close();self.db=Database(str(self.path),str(ROOT/'docs/spec/contracts/profile-schema.sql'))
        again=CatalogSettings(Preferences(self.db),AccessPolicy(Preferences(self.db),defaults=self.defaults))
        self.assertEqual(again.query('film'),{'collection':'kids','topic':'fairy-tales'})
    def test_kids_selection_is_independent_of_general_hide_and_only(self):
        child={'kind':'film','edition_id':'child-film','topics':['fairy-tales']}
        self.settings.configure('film',{'entry':{'mode':'kids'}})
        self.settings.configure('film',{'policy':{'mode':'only','shown':[]}})
        self.assertFalse(self.access.allowed(child));self.assertTrue(self.access.allowed(child,'kids'))
        self.settings.configure('film',{'policy':{'shown':['fairy-tales'],'hidden':['fairy-tales']}})
        self.assertTrue(self.access.allowed(child,'kids'))
        self.settings.configure('film',{'policy':{'mode':'hide'}})
        self.assertFalse(self.access.allowed(child));self.assertTrue(self.access.allowed(child,'kids'))
        self.assertEqual(self.settings.query('film'),{'collection':'kids'})
    def test_pin_and_invalid_change_preserve_previous_configuration(self):
        self.settings.configure('slides',{'entry':{'mode':'topic','topic':'nature'}});self.access.set_pin('1234')
        with self.assertRaises(TenyError):self.settings.configure('slides',{'entry':{'mode':'all'}})
        self.assertEqual(self.settings.query('slides'),{'topic':'nature'});self.access.verify('1234')
        with self.assertRaises(TenyError):self.settings.configure('slides',{'policy':{'mode':'invalid','hidden':['nature']}})
        self.assertEqual(self.settings.get('slides')['policy']['mode'],'hide');self.assertEqual(self.settings.query('slides'),{'topic':'nature'})
    def test_kids_uses_full_rubrics_and_respects_adult_exclusion(self):
        self.settings.configure('film',{'entry':{'mode':'kids'}})
        child={'kind':'film','edition_id':'child-film','topics':['fairy-tales']}
        self.assertTrue(self.access.allowed(child,'kids'));self.assertTrue(self.access.allowed(dict(child,edition_id='same-title-other-edition'),'kids'))
        self.prefs.set('adult_access',True);self.assertFalse(self.access.allowed(dict(child,topics=['adults']),'kids'))
    def test_kids_topic_lists_are_independent_and_global_search_uses_the_union(self):
        self.settings.configure('film',{'policy':{'kids_topics':['history','adults','for-adults']}})
        self.settings.configure('slides',{'policy':{'kids_topics':['poetry']}})
        self.settings.configure('hands',{'policy':{'kids_topics':['nature']}})
        self.prefs.set('adult_access',True)
        self.assertEqual(self.settings.topics('film','kids'),['history'])
        self.assertEqual(self.settings.topics('slides','kids'),['poetry'])
        self.assertEqual(self.settings.topics('figure','kids'),['nature'])
        self.assertEqual(self.settings.topics(None,'kids'),['fairy-tales','history','nature','poetry'])
    def test_general_topic_lists_respect_only_hide_while_kids_topics_are_independent(self):
        self.settings.configure('film',{'policy':{'mode':'only','shown':[]}})
        self.assertEqual(self.settings.topics('film'),[])
        self.assertEqual(self.settings.topics('film','kids'),['fairy-tales'])
        self.settings.configure('film',{'policy':{'mode':'only','shown':['fairy-tales'],'hidden':['fairy-tales']}})
        before=self.settings.get('film')
        self.assertEqual(self.settings.topics('film','kids'),['fairy-tales'])
        self.assertEqual(self.settings.get('film'),before)
        self.settings.configure('film',{'policy':{'mode':'hide'}})
        self.assertNotIn('fairy-tales',self.settings.topics('film'))
        self.assertEqual(self.settings.topics('film','kids'),['fairy-tales'])
        self.assertNotIn('adults',self.settings.topics('slides'))
    def test_manual_addition_overrides_general_hide_and_uses_exact_edition(self):
        item={'kind':'film','edition_id':'history-film','content_key':'one-copy','topics':['history']}
        self.settings.configure('film',{'policy':{'hidden':['history'],'kids_topics':[]}})
        self.assertTrue(self.settings.include_kids(item,True)['included'])
        for copy_key in ('one-copy','other-copy'):
            copy=dict(item,content_key=copy_key)
            self.assertTrue(self.access.allowed(copy,'kids'));self.assertFalse(self.access.allowed(copy))
        self.assertFalse(self.access.allowed(dict(item,edition_id='same-title-other-edition'),'kids'))
        self.settings.include_kids(item,False);self.assertFalse(self.access.allowed(item,'kids'))
        self.settings.include_kids(item,True);self.assertTrue(self.access.allowed(item,'kids'))
        self.assertEqual(self.access.rule('film')['hidden'],['history'])
        self.assertNotIn('kids_added',self.access.rule('slides'))
    def test_own_package_identity_persists_without_title_matching_and_pin_protects_mutation(self):
        item={'kind':'slides','content_key':'own-slide-package','title':'Same title','topics':['history']}
        self.settings.configure('slides',{'policy':{'kids_topics':[],'mode':'only','shown':[]}})
        self.settings.include_kids(item,True);self.access.set_pin('1234')
        with self.assertRaises(TenyError):self.settings.include_kids(item,False)
        self.db.close();self.db=Database(str(self.path),str(ROOT/'docs/spec/contracts/profile-schema.sql'))
        again=AccessPolicy(Preferences(self.db),defaults=self.defaults)
        self.assertTrue(again.allowed(item,'kids'));self.assertFalse(again.allowed(item))
        self.assertFalse(again.allowed(dict(item,content_key='different-package'),'kids'))
        self.prefs=Preferences(self.db);self.access=again;self.settings=CatalogSettings(self.prefs,again)
        again.verify('1234');self.settings.include_kids(item,False);self.assertFalse(again.allowed(item,'kids'))
if __name__=='__main__':unittest.main()
