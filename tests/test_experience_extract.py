"""Offline contract checks for the ascend-experience-extract uplink skill."""
import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT/'skills/ascend-experience-extract/scripts/experience_extract.py'
CASE_BANK = ROOT/'skills/ascend-case-bank/scripts/case_bank.py'
SPEC = importlib.util.spec_from_file_location('case_bank', CASE_BANK)
BANK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BANK)

RELEVANT_SUCCESS = {
    "intent": "优化 triton ascend matmul 算子的 tile 布局",
    "actions": ["调整 tile 为 128x128 并沿 K 轴双缓冲"],
    "outcome": "测试通过，收益 12%",
    "learned": ["流水断流是因为 K 轴搬运阻塞导致"],
    "message_summary_time": "2026-12-22 15:33:20",
    "message_id": "6b29f30ff47a3fc2840ddc10",
}
RELEVANT_FAILURE = {
    "intent": "排查 npu-ir 编译报错",
    "actions": ["重装 triton wheel 0.2.3"],
    "outcome": "失败",
    "learned": ["npubin 缓存不匹配是根因"],
    "message_summary_time": "2026-12-22 16:10:00",
    "message_id": "6b29f3cdf47a3fc2840ddc59",
}
IRRELEVANT = {
    "intent": "推送分支到远程仓库",
    "actions": ["git push origin main"],
    "outcome": "完成",
    "learned": ["SSH 凭据可用"],
    "message_summary_time": "2026-12-22 17:00:00",
    "message_id": "6b29f56df47a3fc2840ddc88",
}
SENSITIVE = {
    "intent": "修复 triton 环境配置问题",
    "actions": ["更新 C:\\Users\\tester\\Desktop\\repo 下的配置"],
    "outcome": "配置完成，测试通过",
    "learned": ["旧配置 api_key: abc123def456 导致 401"],
    "message_summary_time": "2026-12-22 18:00:00",
    "message_id": "6b29f77ef47a3fc2840ddc99",
}


def make_memory_root(base):
    root = Path(base)
    project = root/'projects'/'proj-a'/'20261222'
    project.mkdir(parents=True)
    for name, entries in (
            ('session_memory_a.jsonl',
             [RELEVANT_SUCCESS, RELEVANT_FAILURE]),
            ('session_memory_b.jsonl', [IRRELEVANT, SENSITIVE])):
        with open(project/name, 'w', encoding='utf-8') as handle:
            for entry in entries:
                handle.write(json.dumps(entry, ensure_ascii=False) + '\n')
    lessons = root/'projects'/'proj-a'/'project_memory.md'
    lessons.write_text(
        '# Notes\n\nbody\n\n## Lessons Learned\n\n- keep it real\n',
        encoding='utf-8')
    return root


class MemoryFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.memory_root = make_memory_root(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_extract(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT)] + list(map(str, args)),
            capture_output=True, text=True, encoding='utf-8')


class TestScanExtract(MemoryFixture):
    def test_scan_counts(self):
        proc = self.run_extract('scan', '--memory-root', self.memory_root)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('entries: 4', proc.stdout)

    def test_extract_filters_and_transforms(self):
        out = self.root/'candidates.jsonl'
        report = self.root/'report.json'
        proc = self.run_extract('extract', '--memory-root', self.memory_root,
                                '--out', out, '--report', report)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        cases = [json.loads(line) for line in
                 open(out, encoding='utf-8') if line.strip()]
        self.assertEqual(len(cases), 3)
        ids = {case['case_id'] for case in cases}
        self.assertIn('agentmem-6b29f30ff47a3fc2840ddc10', ids)
        self.assertNotIn('agentmem-6b29f56df47a3fc2840ddc88', ids)
        for case in cases:
            self.assertEqual(case['source'], 'agent_memory')
            self.assertIn(case['confidence'], ('low', 'medium'))
            self.assertTrue(case['attempts'])
            for attempt in case['attempts']:
                self.assertIn(attempt['outcome'], ('failed', 'effective'))
            self.assertTrue(case['context']['operator'])
        data = json.load(open(report, encoding='utf-8'))
        decisions = {item.get('message_id'): item['decision']
                     for item in data['per_entry']}
        self.assertEqual(
            decisions.get('6b29f56df47a3fc2840ddc88'), 'skipped')
        alias = 'project-' + hashlib.sha256(
            b'proj-a').hexdigest()[:8]
        self.assertEqual(data['project_memory_candidates'],
                         [{'project': alias, 'bullet': 'keep it real'}])

    def test_redaction_and_review_queue(self):
        out = self.root/'candidates.jsonl'
        report = self.root/'report.json'
        proc = self.run_extract('extract', '--memory-root', self.memory_root,
                                 '--out', out, '--report', report)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = out.read_text(encoding='utf-8')
        self.assertNotIn('tester', text)
        self.assertNotIn('abc123def456', text)
        self.assertIn('<user>', text)
        self.assertIn('<redacted>', text)
        data = json.load(open(report, encoding='utf-8'))
        flagged = [item for item in data['per_entry']
                   if item.get('review_required')]
        self.assertEqual(len(flagged), 1)
        self.assertEqual(flagged[0]['message_id'],
                         '6b29f77ef47a3fc2840ddc99')


class TestPackage(MemoryFixture):
    def test_package_and_validate(self):
        out = self.root/'candidates.jsonl'
        report = self.root/'report.json'
        self.assertEqual(self.run_extract(
            'extract', '--memory-root', self.memory_root,
            '--out', out, '--report', report).returncode, 0)
        pkg = self.root/'pkg'
        proc = self.run_extract('package', '--candidates', out,
                                '--out', pkg, '--report', report)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for name in ('package.json', 'cases.jsonl', 'extract_report.json',
                     'README.md'):
            self.assertTrue((pkg/name).is_file(), name)
        manifest = json.load(open(pkg/'package.json', encoding='utf-8'))
        self.assertEqual(manifest['source'], 'agent_memory')
        wiki = list((pkg/'wiki_md').glob('*.md'))
        self.assertEqual(len(wiki), 3)
        proc = self.run_extract('validate-package', '--package', pkg)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_dup_detection_against_bank(self):
        out = self.root/'candidates.jsonl'
        self.assertEqual(self.run_extract(
            'extract', '--memory-root', self.memory_root,
            '--out', out).returncode, 0)
        bank = self.root/'bank'
        subprocess.run([sys.executable, str(CASE_BANK), 'init',
                        '--bank', str(bank)], check=True,
                       capture_output=True)
        subprocess.run([sys.executable, str(CASE_BANK), 'import',
                        '--bank', str(bank), '--file', str(out)],
                      check=True, capture_output=True)
        pkg = self.root/'pkg2'
        proc = self.run_extract('package', '--candidates', out,
                                '--out', pkg, '--bank', bank)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        manifest = json.load(open(pkg/'package.json', encoding='utf-8'))
        self.assertEqual(len(manifest['dup_of']), 3)
        skip = self.root/'pkg3'
        proc = self.run_extract('package', '--candidates', out,
                                '--out', skip, '--bank', bank,
                                '--skip-dups')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        count = sum(1 for line in open(skip/'cases.jsonl', encoding='utf-8')
                    if line.strip())
        self.assertEqual(count, 0)

    def test_package_sanitizes_leaky_report(self):
        out = self.root/'candidates.jsonl'
        report = self.root/'dirty_report.json'
        self.assertEqual(self.run_extract(
            'extract', '--memory-root', self.memory_root,
            '--out', out).returncode, 0)
        report.write_text(json.dumps({
            'entries': 1, 'project_memory_candidates': [
                {'project': '-c-Users-tester-Documents-x',
                 'bullet': 'leaks local slug'}]}), encoding='utf-8')
        pkg = self.root/'pkg4'
        proc = self.run_extract('package', '--candidates', out,
                                '--out', pkg, '--report', report)
        # Sanitized by dropping the lessons section, packaging proceeds.
        self.assertEqual(proc.returncode, 0, proc.stderr)
        packaged = json.load(open(pkg/'extract_report.json',
                                  encoding='utf-8'))
        self.assertNotIn('project_memory_candidates', packaged)


class TestCaseBankIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.bank = self.root/'bank'
        result = subprocess.run(
            [sys.executable, str(CASE_BANK), 'init', '--bank', str(self.bank),
             '--name', 'test'], capture_output=True, text=True,
            encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.case = {
            'case_id': 'agentmem-x1', 'symptom': '编译报错',
            'context': {'operator': 'matmul', 'shape': '', 'dtype': '',
                        'version': ''},
            'attempts': [{'approach': '重装 wheel', 'outcome': 'failed',
                          'why': 'npubin 缓存不匹配'}],
            'source': 'agent_memory', 'confidence': 'medium',
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_agent_memory_source_accepted(self):
        error = BANK.validate_case(self.case)
        self.assertIsNone(error)

    def test_agent_memory_high_confidence_rejected(self):
        bad = dict(self.case, confidence='high')
        error = BANK.validate_case(bad)
        self.assertIn('confidence <= medium', error)

    def test_wiki_high_still_rejected(self):
        bad = dict(self.case, source='wiki', confidence='high')
        error = BANK.validate_case(bad)
        self.assertIn('confidence <= medium', error)

    def test_merge_keeps_higher_source_rank(self):
        existing = {
            'case_id': 'agentmem-x1', 'symptom': '编译报错',
            'context': {'operator': 'matmul', 'shape': '', 'dtype': '',
                        'version': ''},
            'attempts': [{'approach': '重装 wheel', 'outcome': 'failed',
                          'why': ''}],
            'source': 'expert', 'confidence': 'low',
        }
        merged = BANK.merge_cases(existing, self.case)
        self.assertEqual(merged['source'], 'expert')
        self.assertEqual(merged['confidence'], 'medium')


if __name__ == '__main__':
    unittest.main()
