"""Only the newly excluded OS tags and the agreed own-music list."""
import hashlib,importlib.util,os,sys,tempfile,unittest
from pathlib import Path
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,os.path.join(ROOT,'addons/script.module.teny.codecs/lib'))
spec=importlib.util.spec_from_file_location('teny_build_scope',os.path.join(ROOT,'tools/build.py'))
build=importlib.util.module_from_spec(spec);spec.loader.exec_module(build)
from teny.music import EXTENSIONS

class ReleaseScope(unittest.TestCase):
    def test_scoped_update_does_not_claim_or_accept_unchecked_work(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work);(root/'changed.py').write_bytes(b'checked source')
            row={'functional_version':'1.0.7','source_acceptance_complete':False,'changed_source_contracts_accepted':True,
                 'checked_update':{'kind':'changed-path-acceptance','pending_requirements':['TV-06','FV-06'],
                                  'source_hashes':{'changed.py':hashlib.sha256(b'checked source').hexdigest()},'removed_sources':['old.py']}}
            self.assertTrue(build.checked_update_accepted(row,'1.0.7',['FV-06','TV-06'],root))
            self.assertFalse(build.checked_update_accepted(row,'1.0.8',['FV-06','TV-06'],root))
            self.assertFalse(build.checked_update_accepted(row,'1.0.7',['FV-06','TV-06','NEW'],root))
            (root/'changed.py').write_bytes(b'unchecked source')
            self.assertFalse(build.checked_update_accepted(row,'1.0.7',['FV-06','TV-06'],root))
            (root/'changed.py').write_bytes(b'checked source');(root/'old.py').write_bytes(b'old')
            self.assertFalse(build.checked_update_accepted(row,'1.0.7',['FV-06','TV-06'],root))

    def test_both_python_lines_and_one_repository_exclude_uwp_retain_desktop_windows(self):
        for api in ('2.25.0','3.0.0'):
            items=build.line_manifests('0.1.27',api,'https://tenireel.ru/kodi/repository',None)
            self.assertEqual(len([v for v in items if v.get('id')=='repository.teny.svet']),1)
            for item in items:
                tags=item.find('./extension[@point="xbmc.addon.metadata"]/platform').text.split()
                self.assertNotIn('all',tags);self.assertNotIn('windowsstore',tags)
                if item.get('id') in ('script.teny.svet','service.teny.svet','service.teny.gateway','repository.teny.svet'):self.assertIn('windows',tags)
            core=[v for v in items if v.get('id')=='script.module.teny.codecs']
            self.assertEqual(len(core),2);self.assertTrue(any('windows' in v.find('./extension[@point="xbmc.addon.metadata"]/platform').text.split() for v in core))
    def test_own_music_picker_and_folder_share_exact_five_format_list(self):
        self.assertEqual(set(EXTENSIONS),{'.mp3','.wav','.m4a','.aac','.flac'})
        with open(os.path.join(ROOT,'addons/script.module.teny.codecs/lib/teny/app.py')) as f:source=f.read()
        self.assertIn('from .music import EXTENSIONS',source);self.assertIn("'|'.join(EXTENSIONS)",source)

if __name__=='__main__':unittest.main()
