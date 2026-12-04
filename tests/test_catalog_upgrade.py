from __future__ import absolute_import, division, unicode_literals
import json
import os
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace

ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,os.path.join(ROOT,'addons/script.module.teny.codecs/lib'))
from teny.catalog import CatalogRefresh
from teny.database import Database
from teny.errors import TenyError
from teny.offers import Offers,DATASETS

class Fetcher(object):
    def __init__(self):self.calls=[];self.fail=set();self.conditional=False
    def json(self,url,cancel=None,headers=None):
        name=next(k for k,v in DATASETS.items() if url.endswith(v[0]))
        self.calls.append((name,headers))
        if name in self.fail:raise TenyError('transport.http')
        if self.conditional and headers and headers.get('If-None-Match'):
            return {'status':304,'headers':{},'value':None}
        row={'id':'story','version':'1.0.0','kind':'show','title':'Story',
             'titles':{'en':'Story','ru':'Story'},'package_url':'/story.teny-hands'}
        return {'status':200,'headers':{'etag':'"'+name+'"'},
                'value':{'schema':DATASETS[name][1][0],'items':[row] if name=='hands' else []}}

class CatalogUpgradeContract(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.mkdtemp(prefix='teny-catalog-upgrade-');self.now=[100000]
        self.fetch=Fetcher();self.store=Offers(self.temp,'public',self.fetch,'https://site.test',clock=lambda:self.now[0])
        self.db=Database(os.path.join(self.temp,'profile.sqlite'),os.path.join(ROOT,'docs/spec/contracts/profile-schema.sql'))
        self.catalog=SimpleNamespace(profile=self.temp,scope='public',archive=lambda:None)
        self.refresh=CatalogRefresh(self.catalog,self.db,None,'https://site.test',clock=lambda:self.now[0])
    def tearDown(self):self.db.close();shutil.rmtree(self.temp)
    def receive(self,request):
        self.store.finish(self.store.fetch(request));self.store.enter()
    def prime(self):
        self.receive(self.store.begin(client_version='1.0.18'))
        self.refresh.finish(self.refresh.begin(client_version='1.0.18'))
        self.now[0]+=60;self.fetch.calls=[]
    def test_new_release_bypasses_interval_once_and_restart_keeps_conditional_cache(self):
        self.prime();original=self.store.items();self.fetch.conditional=True
        request=self.store.begin(client_version='1.0.19');self.assertEqual(set(request['datasets']),set(DATASETS))
        self.receive(request)
        self.assertTrue(all(headers and headers.get('If-None-Match') for name,headers in self.fetch.calls))
        self.assertEqual(self.store.items(),original)
        self.refresh.finish(self.refresh.begin(client_version='1.0.19'))
        again=Offers(self.temp,'public',self.fetch,'https://site.test',clock=lambda:self.now[0])
        again_catalog=CatalogRefresh(self.catalog,self.db,None,'https://site.test',clock=lambda:self.now[0])
        self.assertIsNone(again.begin(client_version='1.0.19'))
        self.assertIsNone(again_catalog.begin(client_version='1.0.19'))
        self.assertEqual(again.items(),original)
        self.assertIsNotNone(again.begin(client_version='1.0.20'))
        self.assertIsNotNone(again_catalog.begin(client_version='1.0.20'))
    def test_offline_and_busy_do_not_consume_new_release_check(self):
        self.prime()
        for owner in (self.store,self.refresh):
            self.assertIsNone(owner.begin(online=False,client_version='1.0.19'))
            owner.busy=True;self.assertIsNone(owner.begin(client_version='1.0.19'));owner.busy=False
            request=owner.begin(client_version='1.0.19');self.assertIsNotNone(request)
            if owner is self.store:self.receive(request)
            else:owner.finish(request)
    def test_manual_voice_check_does_not_consume_other_dataset_upgrade_checks(self):
        self.prime()
        self.receive(self.store.begin(manual=True,datasets=['film-voices'],client_version='1.0.19'))
        request=self.store.begin(client_version='1.0.19')
        self.assertEqual(set(request['datasets']),set(DATASETS)-{'film-voices'})
        self.receive(request);self.assertIsNone(self.store.begin(client_version='1.0.19'))
    def test_failed_upgrade_check_keeps_old_data_and_does_not_poll_repeatedly(self):
        self.prime();previous=self.store.items();self.fetch.fail.add('hands')
        self.receive(self.store.begin(client_version='1.0.19'));self.assertEqual(self.store.items(),previous)
        self.assertIsNone(self.store.begin(client_version='1.0.19'))
        self.refresh.finish(error={'code':'transport.http'}) if self.refresh.begin(client_version='1.0.19') else self.fail('No catalogue check')
        self.assertIsNone(self.refresh.begin(client_version='1.0.19'))
        saved=self.db.preference('catalog-network','public',{})
        self.assertEqual(saved['status'],'error');self.assertEqual(saved['error']['code'],'transport.http')
        self.assertIsNotNone(self.store.begin(manual=True,datasets=['hands'],client_version='1.0.19'))
        self.store.finish(error={'code':'transport.http'})
        self.now[0]+=86400
        self.assertIsNotNone(self.store.begin(client_version='1.0.19'))
        self.assertIsNotNone(self.refresh.begin(client_version='1.0.19'))
    def test_scopes_and_profiles_have_independent_release_markers(self):
        self.prime();self.receive(self.store.begin(client_version='1.0.19'))
        self.refresh.finish(self.refresh.begin(client_version='1.0.19'))
        home=Offers(self.temp,'home:test',self.fetch,'http://home.test',clock=lambda:self.now[0])
        self.assertEqual(set(home.begin(client_version='1.0.19')['datasets']),set(DATASETS))
        other=SimpleNamespace(profile=self.temp,scope='home:test',archive=lambda:None)
        home_catalog=CatalogRefresh(other,self.db,None,'http://home.test',clock=lambda:self.now[0])
        self.assertIsNotNone(home_catalog.begin(client_version='1.0.19'))
        separate=os.path.join(self.temp,'second-profile');os.makedirs(separate)
        new_profile=Offers(separate,'public',self.fetch,'https://site.test',clock=lambda:self.now[0])
        self.assertIsNotNone(new_profile.begin(client_version='1.0.19'))
        self.assertIsNone(self.store.begin(client_version='1.0.19'))
        self.assertIsNone(self.refresh.begin(client_version='1.0.19'))

if __name__=='__main__':unittest.main()
