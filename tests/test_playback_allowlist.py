"""Tie both runtimes to the immutable reviewed catalogue, without media/network."""
import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
class PlaybackAllowlistTests(unittest.TestCase):
    def test_version_manifest_counts_and_film_boundaries(self):
        data=json.loads((ROOT/'media-worker/catalogue.json').read_text())
        version=data.pop('version')
        self.assertEqual(version,hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest())
        manifest_bytes = (ROOT / 'NetFilmx_Storage.PostgreSql/Catalogue/retained-media.json').read_bytes()
        self.assertEqual(data['manifestSha256'], hashlib.sha256(manifest_bytes).hexdigest())
        videos = {video['slug']: video for video in json.loads(manifest_bytes)['videos']}
        self.assertEqual(set(data['films']), set(videos))
        protected = {key: obj for key, obj in data['objects'].items() if obj['film'] is not None}
        expected_additions = {'spring': (238, 237893642), 'coffee-run': (97, 96123876)}
        previous_objects = [obj for obj in protected.values() if obj['film'] not in expected_additions]
        self.assertEqual(len(previous_objects), 1398)
        self.assertEqual(sum(obj['size'] for obj in previous_objects), 1083549423)
        for slug, (count, size) in expected_additions.items():
            objects = [obj for obj in protected.values() if obj['film'] == slug]
            self.assertEqual((len(objects), sum(obj['size'] for obj in objects)), (count, size))
        expected_artwork = {video[field] for video in videos.values()
                            for field in ('posterObjectKey', 'backdropObjectKey') if video.get(field)}
        self.assertEqual({key for key, obj in data['objects'].items() if obj['film'] is None}, expected_artwork)
        self.assertEqual(sum(len(f['subtitles']) for f in data['films'].values()),10)
        for slug,film in data['films'].items():
            self.assertEqual(film['master'], videos[slug]['playbackObjectKey'])
            self.assertEqual(film['subtitles'], videos[slug].get('subtitles', []))
            self.assertEqual(protected[film['master']]['film'],slug)
            self.assertEqual(protected[film['master']]['mime'],'application/vnd.apple.mpegurl')
            for track in film['subtitles']:
                self.assertEqual(protected[track['objectKey']]['film'],slug)
        for key,obj in protected.items():
            self.assertTrue(key.startswith('videos/hls/'+obj['film']+'/') or key.startswith('subtitles/'+obj['film']+'/'))
            self.assertRegex(obj['sha256'],r'^[a-f0-9]{64}$')
            self.assertNotIn('..',key)
