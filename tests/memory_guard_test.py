"""core/hooks/memory_guard.py の試験。仮の記憶フォルダで、止める・通すを確かめる (本物の記憶には触らない)。
  python -X utf8 tests/memory_guard_test.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUARD = ROOT / 'core' / 'hooks' / 'memory_guard.py'
FM = '---\nname: x\ndescription: x\nmetadata:\n  type: feedback\n---\n\n'


def run(path, home):
    env = dict(os.environ, PYTHONUTF8='1', USERPROFILE=str(home), HOME=str(home))
    r = subprocess.run([sys.executable, str(GUARD)], input=json.dumps({'tool_input': {'file_path': str(path)}}).encode('utf-8'),
                       capture_output=True, env=env, timeout=30)
    out = r.stdout.decode('utf-8', 'replace').strip()
    return json.loads(out) if out else {}


def main():
    home = Path(tempfile.mkdtemp(prefix='agentos_memguard_'))
    mem = home / '.claude' / 'projects' / 'C--proj' / 'memory'
    mem.mkdir(parents=True)
    cases = []
    try:
        def case(name, fname, body, want_block, where=None):
            p = (where or mem) / fname
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(FM + body, encoding='utf-8')
            out = run(p, home)
            cases.append((name, (out.get('decision') == 'block') == want_block, str(out)[:160]))

        case('通す: 入口のファイルを指す短い案内', 'a.md', '続きは作業フォルダの `HANDOFF.md` を最初に読む。', False)
        case('通す: 共通ルールを指す案内', 'b.md', '日本語で返す決まりは共通ルールの Language Rules にある。', False)
        case('通す: Windows の道のりを指す案内', 'c.md', '本文は C:\\Users\\x\\proj\\資料\\手引き にある。', False)
        case('止める: 置き場所を指さず中身を書いている', 'd.md', '大量のログ確認は Haiku に任せる。UI の確認は自分で見る。', True)
        case('止める: [[ほかの記憶]] だけでは置き場所に数えない', 'e.md', '詳しくは [[other-memory]] を見る。', True)
        case('止める: 置き場所を指していても長すぎる', 'f.md', '`HANDOFF.md` を読む。' + 'あ' * 900, True)
        case('対象外: 目次 MEMORY.md は見ない', 'MEMORY.md', '- [x](x.md) — 何か', False)
        case('対象外: 記憶でない Markdown は見ない', 'g.md', '置き場所なしの中身だけ。', False, where=home / 'other')
    finally:
        shutil.rmtree(home, ignore_errors=True)
    bad = 0
    for name, ok, detail in cases:
        print('[%s] %s' % ('通った' if ok else '失敗', name))
        if not ok:
            bad += 1
            print('    ', detail)
    print('結果: 失敗 %d 件' % bad)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
