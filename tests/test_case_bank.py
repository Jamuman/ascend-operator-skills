"""Offline contract checks for the ascend-case-bank L2/L3 knowledge pipeline."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT/'skills/ascend-case-bank/scripts/case_bank.py'
SEED = ROOT/'skills/ascend-case-bank/assets/examples/sample_cases.jsonl'
SPEC = importlib.util.spec_from_file_location('case_bank', SCRIPT)
BANK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BANK)


def make_case(case_id='case-a', **overrides):
    case = {
        'case_id': case_id,
        'symptom': 'Cube 空闲率高，流水断流',
        'context': {'operator': 'matmul', 'shape': '128x128x128',
                    'dtype': 'float16', 'version': '1.2'},
        'root_cause': 'K 轴迭代过短导致搬运等待',
        'attempts': [
            {'approach': '增大 tile 到 256', 'outcome': 'failed',
             'why': '共享内存溢出回退'},
            {'approach': '沿 K 轴切分并双缓冲', 'outcome': 'effective',
             'why': '掩盖搬运延迟'},
        ],
        'solution': {'ir_change': 'K 维拆两段并双缓冲',
                     'commit': 'ref: k-split'},
        'validation': {'gain': '+18%', 'accuracy': 'pass'},
        'applicability': 'M,N<=256 的 fp16 矩阵乘',
        'source': 'expert',
        'confidence': 'high',
        'timestamp': '2026-12-01T00:00:00Z',
    }
    case.update(overrides)
    return case


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')


class CaseBankCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.bank = self.root/'bank'

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *map(str, args)],
            capture_output=True, text=True, encoding='utf-8')

    def init_bank(self):
        result = self.run_cli('init', '--bank', self.bank, '--name', 'test')
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def add_case(self, case, *extra):
        path = self.root/(case['case_id'] + '.json')
        write_json(path, case)
        return self.run_cli('add', '--bank', self.bank, '--file', path, *extra)

    def query_json(self, *args):
        result = self.run_cli('query', '--bank', self.bank, '--json', *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_init_layout_and_idempotence(self):
        self.init_bank()
        meta = json.loads((self.bank/'bank.json').read_text(encoding='utf-8'))
        self.assertEqual(meta['schema_version'], 1)
        self.assertEqual(meta['name'], 'test')
        index = json.loads((self.bank/'index.json').read_text(
            encoding='utf-8'))
        self.assertEqual(index['count'], 0)
        self.assertEqual(index['stats']['failed_attempts'], 0)
        anti = json.loads((self.bank/'anti_patterns.json').read_text(
            encoding='utf-8'))
        self.assertEqual(anti['count'], 0)
        self.assertEqual(self.run_cli('init', '--bank', self.bank).returncode,
                         0)

    def test_add_validation_index_and_anti_patterns(self):
        self.init_bank()
        case = make_case()
        result = self.add_case(case)
        self.assertEqual(result.returncode, 0, result.stderr)
        stored = json.loads((self.bank/'cases/case-a.json').read_text(
            encoding='utf-8'))
        self.assertEqual(stored['case_id'], 'case-a')
        index = json.loads((self.bank/'index.json').read_text(
            encoding='utf-8'))
        self.assertEqual(index['count'], 1)
        self.assertEqual(index['stats']['by_source']['expert'], 1)
        self.assertEqual(index['stats']['failed_attempts'], 1)
        anti = json.loads((self.bank/'anti_patterns.json').read_text(
            encoding='utf-8'))
        self.assertEqual(anti['count'], 1)
        self.assertEqual(anti['entries'][0]['approach'], '增大 tile 到 256')
        duplicate = self.add_case(case)
        self.assertEqual(duplicate.returncode, 2)
        dry = self.add_case(make_case('case-b'), '--dry-run')
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertFalse((self.bank/'cases/case-b.json').exists())

    def test_invalid_cases_never_enter_bank(self):
        self.init_bank()
        bad_cases = [
            make_case('bad-source', source='rumor'),
            make_case('bad-wiki-high', source='wiki', confidence='high'),
            make_case('bad-outcome', attempts=[
                {'approach': 'x', 'outcome': 'maybe', 'why': ''}]),
            make_case('bad-operator', context={'operator': '', 'shape': '',
                                               'dtype': '', 'version': ''}),
            make_case('bad-time', timestamp='yesterday'),
            make_case('bad id!'),
            make_case('bad-attempts', attempts='none'),
        ]
        for case in bad_cases:
            result = self.add_case(case)
            self.assertEqual(result.returncode, 2, case['case_id'])
            self.assertFalse(
                (self.bank/'cases'/(case['case_id'] + '.json')).exists())
        bad_json = self.run_cli('add', '--bank', self.bank, '--file',
                                self.root/'missing.json', '--json')
        self.assertEqual(bad_json.returncode, 2)
        envelope = json.loads(bad_json.stdout)
        self.assertEqual(envelope['status'], 'error')
        self.assertIn('error', envelope)

    def test_query_chinese_symptom_is_tokenized_and_ranked(self):
        self.init_bank()
        self.add_case(make_case('cube-case'))
        self.add_case(make_case(
            'vector-case', symptom='Vector 流水断流，同步等待占比高',
            root_cause='同步点在内层循环',
            context={'operator': 'add', 'shape': '1x1024',
                     'dtype': 'float16', 'version': '1.2'},
            attempts=[
                {'approach': '合并搬运', 'outcome': 'effective',
                 'why': '减少同步'}]))
        envelope = self.query_json('--text', 'Cube 空闲 流水断流')
        self.assertEqual(envelope['schema_version'], 1)
        self.assertEqual(envelope['command'], 'query')
        self.assertEqual(envelope['status'], 'ok')
        self.assertEqual(envelope['results'][0]['case_id'], 'cube-case')
        self.assertGreater(envelope['results'][0]['score'], 0)
        self.assertIn('anti_pattern_hits', envelope)
        self.assertEqual(envelope['evidence_kind'],
                         'local_case_bank_not_local_execution')
        none = self.query_json('--text', 'zzzznohit')
        self.assertEqual(none['status'], 'no_match')
        text_none = self.run_cli('query', '--bank', self.bank, '--text',
                                 'zzzznohit')
        self.assertIn('no matching cases', text_none.stdout)

    def test_query_filters_and_intents(self):
        self.init_bank()
        self.add_case(make_case('with-fix'))
        self.add_case(make_case(
            'failed-only', source='wiki', confidence='medium',
            attempts=[
                {'approach': '增大 tile 到 512', 'outcome': 'failed',
                 'why': '共享内存溢出'}],
            solution={'ir_change': '', 'commit': ''},
            root_cause='同步等待高', symptom='Cube 空闲 同步等待',
            context={'operator': 'softmax', 'shape': '64x64',
                     'dtype': 'float32', 'version': '1.3'}))
        self.assertEqual(len(self.query_json(
            '--text', 'Cube 空闲', '--operator', 'SoftMax')['results']), 1)
        self.assertEqual(len(self.query_json(
            '--text', 'Cube 空闲', '--version', '1.3',
            '--operator', 'matmul')['results']), 0)
        self.assertEqual(len(self.query_json(
            '--text', 'Cube 空闲', '--dtype', 'float32')['results']), 1)
        self.assertEqual(len(self.query_json(
            '--text', 'Cube 空闲', '--source', 'expert',
            '--confidence', 'high')['results']), 1)
        verify = self.query_json('--text', 'Cube 空闲', '--intent', 'verify')
        self.assertEqual([item['case_id'] for item in verify['results']],
                         ['with-fix'])
        develop = self.query_json('--text', 'Cube 空闲', '--intent',
                                  'develop')
        self.assertEqual([item['case_id'] for item in develop['results']],
                         ['with-fix'])
        premerge = self.query_json('--text', '增大 tile 512', '--intent',
                                   'premerge')
        self.assertEqual(premerge['status'], 'ok')
        self.assertEqual(premerge['results'][0]['case_id'], 'failed-only')
        clean = self.query_json('--text', '不存在的手法', '--intent',
                                'premerge')
        self.assertEqual(clean['status'], 'no_match')

    def test_confidence_and_recency_weights(self):
        self.init_bank()
        self.add_case(make_case('old-low', confidence='low',
                                timestamp='2025-01-01T00:00:00Z'))
        self.add_case(make_case('fresh-high', confidence='high',
                                timestamp='2026-12-01T00:00:00Z'))
        envelope = self.query_json('--text', 'Cube 空闲 流水断流', '--now',
                                   '2026-12-22T00:00:00Z', '--explain')
        results = {item['case_id']: item for item in envelope['results']}
        self.assertEqual(results['old-low']['confidence_weight'], 0.65)
        self.assertEqual(results['old-low']['recency_weight'], 0.9)
        self.assertEqual(results['fresh-high']['recency_weight'], 1.0)
        self.assertIn('explain', results['fresh-high'])
        self.assertGreater(results['fresh-high']['score'],
                           results['old-low']['score'])

    def test_merge_accumulates_attempts_and_governance(self):
        self.init_bank()
        first = make_case('case-merge', source='wiki', confidence='low')
        first['attempts'] = [first['attempts'][1]]
        self.add_case(first)
        incoming = make_case('case-merge-2', source='expert',
                             confidence='high',
                             applicability='M,N<=256 的 fp16 矩阵乘; 新边界')
        incoming['attempts'] = [
            {'approach': '沿 K 轴切分并双缓冲', 'outcome': 'effective',
             'why': ''},
            {'approach': '增大 tile 到 256', 'outcome': 'failed',
             'why': '共享内存溢出回退'},
        ]
        incoming['unknowns'] = ['applicability']
        path = self.root/'merge.json'
        write_json(path, incoming)
        result = self.run_cli('merge', '--bank', self.bank, '--file', path,
                              '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload['action'], 'merged')
        self.assertEqual(payload['case_id'], 'case-merge')
        merged = json.loads((self.bank/'cases/case-merge.json').read_text(
            encoding='utf-8'))
        self.assertEqual(merged['source'], 'expert')
        self.assertEqual(merged['confidence'], 'high')
        self.assertEqual(len(merged['attempts']), 2)
        self.assertEqual(merged['attempts'][0]['why'], '掩盖搬运延迟')
        self.assertFalse((self.bank/'cases/case-merge-2.json').exists())
        dry = self.run_cli('merge', '--bank', self.bank, '--file', path,
                           '--dry-run')
        self.assertEqual(dry.returncode, 0, dry.stderr)

    def test_import_export_roundtrip_and_errors(self):
        self.init_bank()
        imported = self.run_cli('import', '--bank', self.bank, '--file',
                                SEED, '--json')
        self.assertEqual(imported.returncode, 0, imported.stderr)
        payload = json.loads(imported.stdout)
        self.assertEqual(payload['imported'], 4)
        self.assertEqual(payload['failed'], 0)
        out = self.root/'export.jsonl'
        exported = self.run_cli('export', '--bank', self.bank, '--out', out)
        self.assertEqual(exported.returncode, 0, exported.stderr)
        lines = [json.loads(line) for line in out.read_text(
            encoding='utf-8').splitlines() if line.strip()]
        self.assertEqual(len(lines), 4)
        self.assertTrue(self.query_json(
            '--text', 'Cube 空闲 流水断流')['results'])
        again = self.run_cli('import', '--bank', self.bank, '--file', SEED,
                             '--json')
        self.assertEqual(again.returncode, 2)
        self.assertEqual(json.loads(again.stdout)['failed'], 4)

    def round_dir(self, verdict_value='PASS', accuracy=None, with_verdict=True,
                  name='round_k'):
        round_dir = self.root/name
        if with_verdict:
            verdict = {
                'generated_at': '2026-12-20T00:00:00Z',
                'verdict': verdict_value,
                'threshold_pct': 5,
                'summary': {'compared': 1, 'pass': 1, 'fail': 0,
                            'no_baseline': 0},
                'cases': [{'case': 'matmul_128', 'baseline_us': 100,
                           'current_us': 90, 'improvement_pct': 10,
                           'threshold_pct': 5, 'status': verdict_value}],
            }
            if accuracy is not None:
                verdict['accuracy'] = accuracy
            write_json(round_dir/'verdict.json', verdict)
        write_json(round_dir/'proposal.json', {
            'approach': 'K 轴双缓冲', 'outcome': 'effective',
            'why': '掩盖搬运延迟',
            'attempts': [{'approach': 'K 轴双缓冲', 'outcome': 'effective',
                          'why': '掩盖搬运延迟'}],
            'ir_change': 'K 维拆两段并双缓冲'})
        write_json(round_dir/'manifest.json', {
            'case': 'matmul-128', 'operator': 'matmul',
            'version': '1.2', 'commit': 'abc123def'})
        (round_dir/'localization.md').write_text(
            '# 定位报告\n\n根因：K 轴迭代过短\n', encoding='utf-8')
        return round_dir

    def test_backfill_requires_verdict_and_records_provenance(self):
        self.init_bank()
        missing = self.run_cli('backfill', '--bank', self.bank, '--round-dir',
                               self.round_dir(with_verdict=False))
        self.assertEqual(missing.returncode, 2)
        round_dir = self.round_dir(accuracy=[])
        done = self.run_cli('backfill', '--bank', self.bank, '--round-dir',
                            round_dir, '--json')
        self.assertEqual(done.returncode, 0, done.stderr)
        payload = json.loads(done.stdout)
        self.assertEqual(payload['confidence'], 'high')
        case = json.loads((self.bank/'cases'/(payload['case_id'] + '.json'))
                          .read_text(encoding='utf-8'))
        self.assertEqual(case['source'], 'loop_archive')
        self.assertEqual(case['root_cause'], '定位报告')
        self.assertEqual(case['validation']['accuracy'], 'pass')
        self.assertIn('pass 1/1', case['validation']['gain'])
        self.assertIn('mean improvement 10.00%', case['validation']['gain'])
        self.assertIn('applicability', case['unknowns'])
        artifacts = case['provenance']['artifacts']
        expected = hashlib.sha256(
            (round_dir/'verdict.json').read_bytes()).hexdigest()
        self.assertEqual(artifacts['verdict.json'], expected)
        self.assertIn('proposal.json', artifacts)
        failed = self.run_cli('backfill', '--bank', self.bank, '--round-dir',
                              self.round_dir(verdict_value='FAIL',
                                             accuracy=[{'case': 'x'}],
                                             name='round_fail'),
                              '--json')
        self.assertEqual(failed.returncode, 0, failed.stderr)
        self.assertEqual(json.loads(failed.stdout)['confidence'], 'medium')
        checked = self.run_cli('validate', '--bank', self.bank, '--json')
        self.assertEqual(checked.returncode, 0, checked.stdout)

    def test_validate_and_reindex(self):
        self.init_bank()
        self.add_case(make_case('case-a'))
        (self.bank/'cases/broken.json').write_text('{not json',
                                                   encoding='utf-8')
        result = self.run_cli('validate', '--bank', self.bank, '--json')
        self.assertEqual(result.returncode, 2)
        payload = json.loads(result.stdout)
        self.assertEqual(payload['status'], 'error')
        self.assertEqual(payload['cases'], 2)
        (self.bank/'cases/broken.json').unlink()
        stale = json.loads((self.bank/'index.json').read_text(
            encoding='utf-8'))
        stale['count'] = 99
        stale['cases'] = []
        write_json(self.bank/'index.json', stale)
        check = self.run_cli('validate', '--bank', self.bank, '--json')
        self.assertEqual(check.returncode, 0, check.stderr)
        self.assertEqual(len(json.loads(check.stdout)['warnings']) >= 1,
                         True)
        fixed = self.run_cli('validate', '--bank', self.bank, '--fix',
                             '--json')
        self.assertEqual(fixed.returncode, 0, fixed.stderr)
        self.assertEqual(json.loads((self.bank/'index.json').read_text(
            encoding='utf-8'))['count'], 1)
        reindexed = self.run_cli('reindex', '--bank', self.bank, '--json')
        self.assertEqual(reindexed.returncode, 0, reindexed.stderr)
        self.assertEqual(json.loads(reindexed.stdout)['anti_patterns'], 1)

    def test_list_show_and_edge_errors(self):
        self.init_bank()
        self.add_case(make_case('case-a'))
        listing = self.run_cli('list', '--bank', self.bank, '--json')
        self.assertEqual(listing.returncode, 0, listing.stderr)
        self.assertEqual(json.loads(listing.stdout)['count'], 1)
        shown = self.run_cli('show', '--bank', self.bank, '--case-id',
                             'case-a')
        self.assertEqual(json.loads(shown.stdout)['case_id'], 'case-a')
        missing = self.run_cli('query', '--bank', self.root/'nope',
                               '--text', 'Cube')
        self.assertEqual(missing.returncode, 2)
        punctuation = self.run_cli('query', '--bank', self.bank, '--text',
                                   '!!!')
        self.assertEqual(punctuation.returncode, 2)

    def test_show_rejects_path_traversal(self):
        self.init_bank()
        write_json(self.root/'secret.json', {'case_id': 'secret'})
        result = self.run_cli('show', '--bank', self.bank, '--case-id',
                              '../secret')
        self.assertEqual(result.returncode, 2)
        self.assertNotIn('secret', result.stdout)

    def test_premerge_version_filter_and_export_filter(self):
        self.init_bank()
        self.add_case(make_case('v12'))
        self.add_case(make_case(
            'v13', context={'operator': 'matmul', 'shape': '128x128x128',
                            'dtype': 'float16', 'version': '1.3'}))
        hits = self.query_json('--text', '增大 tile 256', '--intent',
                               'premerge', '--version', '1.2')
        self.assertEqual([item['case_id'] for item in hits['results']],
                         ['v12'])
        self.add_case(make_case(
            'add-op', context={'operator': 'add', 'shape': '1x64',
                               'dtype': 'float16', 'version': '1.2'}))
        out = self.root/'add.jsonl'
        exported = self.run_cli('export', '--bank', self.bank, '--operator',
                                'add', '--out', out)
        self.assertEqual(exported.returncode, 0, exported.stderr)
        lines = [line for line in out.read_text(
            encoding='utf-8').splitlines() if line.strip()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0])['case_id'], 'add-op')
        listing = self.run_cli('list', '--bank', self.bank, '--json')
        self.assertIn('stats', json.loads(listing.stdout))

    def test_tokenizer_and_version_helpers(self):
        tokens = BANK.tokenize('Cube 空闲率>60%，流水断流 K-split v1')
        self.assertIn('cube', tokens)
        self.assertIn('空闲', tokens)
        self.assertIn('断流', tokens)
        self.assertIn('k', tokens)
        self.assertTrue(BANK.version_matches('1.2.3', '1.2'))
        self.assertFalse(BANK.version_matches('1.3.0', '1.2'))
        self.assertTrue(BANK.version_matches('', '1.2'))


if __name__ == '__main__':
    unittest.main()
