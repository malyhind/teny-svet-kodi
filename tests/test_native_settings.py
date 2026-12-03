"""Native form values retain the domain authority, PIN and cancel semantics."""
import sys,unittest,importlib.util,xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'addons/script.module.teny.codecs/lib'))
from teny.database import DEFAULTS
from teny.settings_schema import BY_KEY,PREFIX,ACCESS,projection,changes
from teny.native_settings import SettingsProjection
from teny.errors import TenyError
from teny.service import Actor

class Addon:
    def __init__(self):self.values={}
    def getSetting(self,key):return self.values.get(key,'')
    def setSetting(self,key,value):self.values[key]=value
class Home:
    def __init__(self):self.values={}
    def setProperty(self,key,value):self.values[key]=value
class Client:
    def __init__(self):self.values=dict(DEFAULTS);self.access=True;self.writes=[]
    def sync(self,method,params=None):
        if method=='settings.get':return {'values':dict(self.values)}
        if method=='settings.access':return self.access
        if method=='settings.close':self.access=False;return True
        if method=='settings.set':
            if not self.access:raise TenyError('access.pin_required')
            self.writes.append(params);self.values[params['key']]=params['value'];return True
        raise AssertionError(method)

class NativeSettingsContract(unittest.TestCase):
    def setUp(self):
        self.addon,self.client,self.home=Addon(),Client(),Home()
        self.mirror=SettingsProjection(self.addon,self.client,self.home);self.mirror.refresh()
    def test_form_roundtrip_retains_profile_types_language_and_quota_units(self):
        values=dict(DEFAULTS,ui_language='es-es',theme='light',frame_seconds=20,text_size=40)
        expected=projection(values);patch=dict(changes(projection(DEFAULTS),expected))
        for key in ('ui_language','theme','frame_seconds','text_size'):self.assertEqual(patch[key],values[key])
        self.addon.values[PREFIX+'temp_budget']='777'
        self.mirror.apply();self.assertEqual(self.client.values['temp_budget'],777*1024*1024)
    def test_cancel_and_projection_callbacks_do_not_write_domain_values(self):
        self.mirror.apply();self.mirror.refresh();self.mirror.apply()
        self.assertEqual(self.client.writes,[])
    def test_native_save_is_read_from_a_fresh_addon_instance(self):
        persisted={}
        class CachedAddon(Addon):
            def __init__(self):self.values=dict(persisted)
            def setSetting(self,key,value):
                super().setSetting(key,value);persisted[key]=value
        mirror=SettingsProjection(CachedAddon(),self.client,self.home,CachedAddon)
        mirror.refresh()
        persisted[PREFIX+'frame_seconds']='2'
        self.assertNotEqual(mirror.addon.getSetting(PREFIX+'frame_seconds'),'2')
        mirror.apply()
        self.assertEqual(self.client.values['frame_seconds'],10)
        self.assertEqual([x['key'] for x in self.client.writes],['frame_seconds'])
    def test_online_projection_uses_the_actual_network_state(self):
        original=self.client.sync
        def sync(method,params=None):
            result=original(method,params)
            if method=='settings.get':result['online']=False
            return result
        self.client.sync=sync;self.mirror.refresh()
        self.assertEqual(self.addon.values[PREFIX+'online'],'false')
    def test_native_online_write_retains_network_configuration_and_pin(self):
        calls=[]
        class Policy:
            allowed=True
            def require_settings(self):
                if not self.allowed:raise TenyError('access.pin_required')
        actor=Actor.__new__(Actor);actor.policy=Policy()
        actor.network_config={'online':True,'network_mode':'socks5','host':'proxy.test','port':1080}
        actor.dispatch=lambda method,params:calls.append((method,params)) or {'job_id':'configure'}
        result=Actor.dispatch(actor,'settings.set',{'key':'online','value':False})
        self.assertEqual(result,{'job_id':'configure'})
        self.assertEqual(calls,[('network.configure',dict(actor.network_config,online=False))])
        self.assertTrue(actor.network_config['online'])
        actor.policy.allowed=False
        with self.assertRaises(TenyError):Actor.dispatch(actor,'settings.set',{'key':'online','value':True})
        self.assertEqual(len(calls),1)
        actor.policy.allowed=True
        for invalid in ({'key':'online','value':'false'},{'key':'online','value':False,'content_key':'work'}):
            with self.assertRaises(TenyError):Actor.dispatch(actor,'settings.set',invalid)
        self.assertEqual(len(calls),1)
    def test_pin_denial_reverts_native_values_and_never_mutates_profile(self):
        self.client.access=False;self.addon.values[PREFIX+'adult_access']='true'
        with self.assertRaises(TenyError):self.mirror.apply()
        self.assertFalse(self.client.values['adult_access']);self.assertEqual(self.client.writes,[])
        self.assertEqual(self.addon.values[PREFIX+'adult_access'],'false');self.assertEqual(self.home.values[ACCESS],'')
    def test_form_validates_all_values_before_any_write(self):
        current=projection(DEFAULTS);current['adult_access']='true';current['mode']='999'
        with self.assertRaises(TenyError):changes(projection(DEFAULTS),current)
    def test_legacy_native_resource_has_real_controls_and_no_settings_wrapper(self):
        spec=importlib.util.spec_from_file_location('native_xml',ROOT/'tools/native_settings_xml.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        resource=ROOT/'addons/script.teny.svet/resources/settings.xml'
        self.assertEqual(resource.read_bytes(),module.resource())
        tree=ET.fromstring(resource.read_bytes())
        fields={row.get('id'):row for row in tree.findall('.//setting') if row.get('id')}
        self.assertEqual(set(fields),{PREFIX+key for key in BY_KEY})
        self.assertTrue(all(row.get('type') in ('enum','bool','number') for row in fields.values()))
        self.assertFalse(any('RunScript(script.teny.svet,settings)'==row.get('action') for row in tree.findall('.//setting')))
        self.assertGreater(len(tree.findall('category')),1)

if __name__=='__main__':unittest.main()
