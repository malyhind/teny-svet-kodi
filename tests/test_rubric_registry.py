"""Registry identity owns memberships, access, children and offline artwork."""
import copy,json,shutil,sqlite3,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'addons/script.module.teny.codecs/lib'))
from teny.catalog import ArchiveIndex,matches
from teny.catalog_art import CatalogArt,validate_webp
from teny.catalog_settings import CatalogSettings
from teny.database import Database,Preferences
from teny.policy import AccessPolicy
from teny.rubrics import INITIAL,topic_id,topic_title,item_topics

NEW={'geography-travel','technology-production','health-safety','society-politics'}
class RubricRegistryContract(unittest.TestCase):
    def setUp(self):
        self.temp=Path(tempfile.mkdtemp(prefix='teny-rubric-registry-'));self.db=Database(str(self.temp/'profile.sqlite'),str(ROOT/'docs/spec/contracts/profile-schema.sql'))
        self.prefs=Preferences(self.db);self.access=AccessPolicy(self.prefs);self.art=CatalogArt(str(ROOT/'addons/script.module.teny.codecs'),str(self.temp))
        self.access.resources=self.art;self.settings=CatalogSettings(self.prefs,self.access,self.art)
    def tearDown(self):self.db.close();shutil.rmtree(self.temp)
    def test_all_thirteen_topics_use_permanent_ids_and_both_archive_sections(self):
        for kind in ('film','slides'):
            self.assertEqual(len(self.settings.topics(kind)),13);self.assertTrue(NEW.issubset(self.settings.topics(kind)))
        for kind in ('theatre','hands'):self.assertFalse(NEW.intersection(self.settings.topics(kind)))
        self.assertIn('fables',self.settings.topics('theatre'));self.assertIn('figury',self.settings.topics('hands'))
    def test_every_new_rubric_has_a_distinct_offline_image_without_network(self):
        paths=[]
        for ident in NEW:
            for kind in ('film','slides'):
                path=self.art.rubric_image(kind,ident);self.assertTrue(path);validate_webp(path);paths.append(Path(path).read_bytes())
        self.assertEqual(len(set(paths)),8)
        self.assertEqual(sum(len(row['images']) for row in self.art.rubrics['items']),45)
    def test_kids_selection_saves_new_id_and_remains_independent_of_general_hiding(self):
        self.settings.configure('film',{'policy':{'kids_topics':['География и путешествия'],'hidden':['geography-travel']}})
        item={'kind':'film','edition_id':'e','topics':['География и путешествия','Учебные и познавательные']}
        self.assertFalse(self.access.allowed(item));self.assertTrue(self.access.allowed(item,'kids'))
        self.assertEqual(self.settings.get('film')['kids_topics'],['geography-travel'])
        self.settings.configure('film',{'entry':{'mode':'kids','topic':'geography-travel'}})
        self.assertEqual(self.settings.query('film'),{'collection':'kids','topic':'geography-travel'})
        self.assertTrue(matches(item,{'topic':'geography-travel'},self.art));self.assertFalse(self.access.allowed(dict(item,adults=True),'kids'))
        self.assertEqual(self.settings.get('slides')['kids_topics'],self.access.defaults['topics'])
    def test_received_registry_extends_sql_and_in_memory_filters_without_a_code_table(self):
        row={'id':'future-topic','sections':['film'],'titles':{'ru':'Новая тема','en':'Future topic'},'images':{}}
        self.art.rubrics=copy.deepcopy(self.art.rubrics);self.art.rubrics['items'].append(row)
        self.assertEqual(topic_title('future-topic',self.art),'Новая тема');self.assertEqual(topic_id('Новая тема',self.art),'future-topic')
        self.assertEqual(item_topics({'topics':['Новая тема']},self.art),{'future-topic'})
        path=self.temp/'catalog.sqlite';con=sqlite3.connect(str(path));con.execute('CREATE TABLE films(key,edition_id,copy_key,title,kind,rubric,year,normalized,initial)');con.execute('CREATE TABLE topics(key,topic)')
        con.execute('INSERT INTO films VALUES(?,?,?,?,?,?,?,?,?)',('e','e','c','Example','film','Новая тема','','example','E'));con.execute('INSERT INTO topics VALUES(?,?)',('e','Новая тема'));con.commit();con.close()
        index=ArchiveIndex(str(path),resources=self.art);result=index.query({'kind':'film','topic':'future-topic'},self.access)
        self.assertEqual(result['total'],1);self.assertEqual(result['items'][0]['topics'],['future-topic'])
        self.art.save();again=CatalogArt(str(ROOT/'addons/script.module.teny.codecs'),str(self.temp));self.assertEqual(topic_id('Новая тема',again),'future-topic')
    def test_old_saved_registry_is_upgraded_from_the_new_offline_bundle(self):
        old=copy.deepcopy(self.art.rubrics);old['revision']-=1;old['items']=[row for row in old['items'] if row['id'] not in NEW]
        (Path(self.art.root)/'state.json').write_text(json.dumps({'rubrics':old,'collections':{'hands:kept':{'id':'kept','titles':{'ru':'Сохранено'}}}}))
        again=CatalogArt(str(ROOT/'addons/script.module.teny.codecs'),str(self.temp))
        self.assertEqual(again.rubrics['revision'],self.art.rubrics['revision']);self.assertEqual(len(again.rubrics['items']),27)
        self.assertEqual(again.collection('hands','kept')['titles']['ru'],'Сохранено')
        for ident in NEW:self.assertTrue(again.rubric_image('film',ident));self.assertTrue(again.rubric_image('slides',ident))

if __name__=='__main__':unittest.main()
