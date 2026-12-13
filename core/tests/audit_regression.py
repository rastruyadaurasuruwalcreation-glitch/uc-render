"""Port of the ChatGPT A.1 candidate's tests/audit_regression.py (independent CPU/FFmpeg tests, no network
or browser) to the Hark A.1 tree. Changes from the original, all forced by the frozen-contract upgrades:
- manifests are uc.manifest/1.1 (niche_id + reference_profile against a SYNTHETIC knowledge root);
- audio is {path, policy, ...}; the candidate's policy names (strict / pad_short_reject_long / pad_or_trim)
  are accepted aliases;
- archive recovery restores the verified archive INTO the task dir (output_path is the restored working
  copy, not the archive path); a corrupt archive with a good working copy is quarantined (state 'rendered');
  with the working copy also missing the state is 'corrupt';
- the collector quarantines bad artifacts and returns a report instead of raising.
Run: python tests/audit_regression.py"""
import json, sys, tempfile, shutil, unittest, subprocess
from pathlib import Path
UC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(UC)); sys.path.insert(0, str(UC / "fixtures" / "knowledge"))
from uc import plan, media, finish
from uc.config import Config
from uc.manifest import Manifest, ManifestError
from uc.store import Store
from uc.backends.local import LocalBackend, StorageBudgetExceeded
from uc.backends.github import GitHubBackend
from uc.util import run, read_json, sha256_file
import synthetic as SY

Q = dict(log=lambda *a: None)


class Audit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); self.path = self.root / 'project.json'; self.conf = self.root / 'config.json'
        SY.install(self.root / 'knowledge')
        self.conf.write_text(json.dumps({'data_root': 'data', 'archive_root': 'archive', 'knowledge_root': 'knowledge'}))
        self.m = {'schema': 'uc.manifest/1.1', 'project_id': 'audit', 'niche_id': 'synthetic-test', 'reference_profile': 'synthetic-ref@v1',
                  'output': {'width': 96, 'height': 64, 'fps': 30}, 'engines': {'card': {'adapter': 'ffcard'}},
                  'tiers': {'final': {'scale': 1, 'frame_step': 1}, 'proxy': {'scale': .5, 'frame_step': 2}},
                  'shots': [{'id': 's1', 'engine': 'auto', 'frames': [0, 59], 'requires': ['title_card']}], 'chunking': {'frames': 30}}

    def load(self):
        self.path.write_text(json.dumps(self.m)); c = Config(self.conf); m = Manifest(self.path, c)
        return c, m, Store(c, m.project_id), plan.build(m, c)

    def render(self):
        c, m, s, p = self.load(); r = LocalBackend(c, m, s).submit(p['render'], p['tier'], retries=0, **Q)
        self.assertEqual(r['failed'], 0); finish.assemble_visual(m, s, p, **Q); return c, m, s, p

    def sound(self, d, policy='strict'):
        run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=frequency=440', '-t', str(d), str(self.root / 'a.wav')])
        self.m['audio'] = {'path': 'a.wav', 'policy': policy}

    def test_final_downgrade(self):
        self.m['tiers']['final']['scale'] = .5
        with self.assertRaises(ManifestError): self.load()
        self.m['tiers']['final']['scale'] = 1; self.m['tiers']['final']['frame_step'] = 2
        with self.assertRaises(ManifestError): self.load()

    def test_spoof(self):
        self.m['engines']['card']['provides'] = ['genuine_character_motion']; self.m['shots'][0]['requires'] = ['genuine_character_motion']
        with self.assertRaises(ManifestError): self.load()

    def test_short_audio(self):
        self.sound(.25); c, m, s, p = self.render()
        with self.assertRaisesRegex(ValueError, 'audio shorter'): finish.master(m, s, p, **Q)
        self.m['audio']['policy'] = 'pad_short_reject_long'; c, m, s, p = self.load(); finish.master(m, s, p, **Q)
        self.assertEqual(media.verify(s.output_path(p['master']['task_id']), media.expected(m, p['tier'], 60, True))['frames'], 60)

    def test_long_audio_policy(self):
        self.sound(3); c, m, s, p = self.render()
        with self.assertRaisesRegex(ValueError, 'audio exceeds'): finish.master(m, s, p, **Q)
        self.m['audio']['policy'] = 'pad_or_trim'; c, m, s, p = self.load(); finish.master(m, s, p, **Q)
        media.verify(s.output_path(p['master']['task_id']), media.expected(m, p['tier'], 60, True))

    def test_required_audio(self):
        self.m['audio'] = {'path': 'missing.wav', 'policy': 'strict', 'required': True}
        with self.assertRaises(ManifestError): self.load()

    def test_archive_recovery(self):
        c, m, s, p = self.render(); finish.master(m, s, p, **Q); tid = p['master']['task_id']
        old = s.output_path(tid); sha = read_json(s.tdir(tid) / 'verified.json')['sha256']
        arc = s.archive_task(tid); old.unlink()
        self.assertEqual(s.state(tid, deep=True), 'durable')
        self.assertTrue(s.output_path(tid).exists()); self.assertEqual(sha256_file(s.output_path(tid)), sha)
        self.assertTrue(finish.master(m, s, p, **Q)['cached'])
        arc.write_bytes(b'corrupt')                                   # good working copy, corrupt archive
        self.assertEqual(s.state(tid, deep=True), 'rendered')        # archive quarantined, output kept
        self.assertFalse(arc.exists())
        s.archive_task(tid); arc.write_bytes(b'corrupt'); s.output_path(tid).unlink()   # both bad
        self.assertEqual(s.state(tid, deep=True), 'corrupt')

    def test_collector(self):
        c, m, s, p = self.render(); t = p['render'][0]; tid = t['task_id']
        d = self.root / 'imports' / tid; d.mkdir(parents=True); shutil.copy2(s.output_path(tid), d / 'chunk.mkv')
        v = read_json(s.tdir(tid) / 'verified.json'); r = read_json(s.tdir(tid) / 'attempts' / f"{v['attempt_id']}.json")
        b = GitHubBackend(c, m, s)
        (d / 'record.json').write_text(json.dumps({**r, 'task_id': 'wrong', 'sha256': '0' * 64}))
        rep = b.collect(d.parent, tasks=p['render'], tier=p['tier']); self.assertFalse(rep['imported']); self.assertTrue(rep['rejected'])
        d.mkdir(parents=True); shutil.copy2(s.output_path(tid), d / 'chunk.mkv'); (d / 'record.json').write_text(json.dumps(r))
        rep = b.collect(d.parent, tasks=p['render'], tier=p['tier'])
        self.assertEqual([(x['task_id'], x['outcome']) for x in rep['imported']], [(tid, 'duplicate_identical')])
        (d / 'record.json').write_text(json.dumps({**r, 'sha256': '0' * 64}))
        rep = b.collect(d.parent, tasks=p['render'], tier=p['tier']); self.assertFalse(rep['imported']); self.assertTrue(rep['rejected'])

    def test_unknown_tasks(self):
        self.load()
        r = subprocess.run([sys.executable, '-m', 'uc', '--config', str(self.conf), 'run-tasks', str(self.path), '--task-ids', 'not-real'],
                           capture_output=True, text=True, cwd=str(UC))
        self.assertNotEqual(r.returncode, 0); self.assertIn('unknown or empty', r.stderr)

    def test_wrong_output(self):
        c, m, s, p = self.render(); t = p['render'][0]; f = s.output_path(t['task_id']); spec = media.expected(m, p['tier'], 31)
        with self.assertRaises(ValueError): media.verify(f, spec)

    def test_caption_invalidation(self):
        c, m, s, p = self.render(); (self.root / 'c.srt').write_text('1\n00:00:00,000 --> 00:00:01,000\nhello\n')
        self.m['captions'] = 'c.srt'; c, m, s, p2 = self.load()
        self.assertEqual([t['task_id'] for t in p['render']], [t['task_id'] for t in p2['render']])
        self.assertNotEqual(p['master']['task_id'], p2['master']['task_id'])
        finish.master(m, s, p2, **Q); media.verify(s.output_path(p2['master']['task_id']), media.expected(m, p2['tier'], 60, False, True))

    def test_disk_budget(self):
        self.conf.write_text(json.dumps({'knowledge_root': 'knowledge', 'storage': {'min_free_bytes': 10 ** 15}})); c, m, s, p = self.load()
        with self.assertRaises(StorageBudgetExceeded): LocalBackend(c, m, s).submit(p['render'], p['tier'], **Q)


if __name__ == '__main__':
    unittest.main(verbosity=2)
