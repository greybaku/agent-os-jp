"""記憶 (memory) に中身を抱え込ませないフック (Agent OS 段階 4 の後。2026-12-09)。

Claude Code の PostToolUse (Edit・Write・MultiEdit) で、記憶のファイル (~/.claude/projects/<名前>/memory/*.md。目次 MEMORY.md は除く)
を書いた後に中身を見て、次のどちらかなら止めて書き直させる (共通ルール「記憶 (memory) の使い方」)。
  - 置き場所を指していない: ファイル名 (.md など)・Windows のパス・`…/…` のパス・「共通ルール」のどれも書いていない
  - 長すぎる: frontmatter を除いた本文が MAX_CHARS 文字を超える (案内にしては長く、中身を抱え込んでいる合図)
記憶はほかのエンジン (Codex・Antigravity) から見えないので、中身は作業フォルダのファイルか共通ルールに置き、記憶は案内にする。
Codex・Antigravity の記憶はアプリの中のデータベースなので、このフックでは見られない (ルールだけで守る)。
  python -X utf8 memory_guard.py --scan   … 今の記憶を全部見て、基準に外れる物を一覧にする (止めない)
"""
import json
import re
import sys
from pathlib import Path

MAX_CHARS = 800
PROJECTS = Path.home() / '.claude' / 'projects'
POINTER = re.compile(r'[\w\-.]+\.(?:md|txt|py|json|ini|ps1|kts?|gradle|tsv|bat)\b'
                     r'|[A-Za-z]:\\'
                     r'|`[^`\n]*[\\/][^`\n]*`'
                     r'|共通ルール')


def body_of(text):
    return re.sub(r'^---\r?\n.*?\r?\n---\r?\n', '', text, flags=re.S).strip()


def is_memory_file(p):
    try:
        rp = Path(p).resolve()
        rel = rp.relative_to(PROJECTS.resolve())
    except (ValueError, OSError):
        return False
    return len(rel.parts) == 3 and rel.parts[1] == 'memory' and rp.suffix == '.md' and rp.name != 'MEMORY.md'


def problems(text):
    body = body_of(text)
    out = []
    if not POINTER.search(re.sub(r'\[\[[^\]]*\]\]', '', body)):   # [[ほかの記憶]] は置き場所に数えない
        out.append('置き場所 (作業フォルダのファイル名・パス・「共通ルール」) を指していない')
    if len(body) > MAX_CHARS:
        out.append('本文が %d 文字で、案内にしては長い (%d 文字まで)' % (len(body), MAX_CHARS))
    return out


def scan():
    bad = 0
    for f in sorted(PROJECTS.glob('*/memory/*.md')):
        if f.name == 'MEMORY.md':
            continue
        ps = problems(f.read_text(encoding='utf-8', errors='replace'))
        if ps:
            bad += 1
            print('%s: %s' % (f, ' / '.join(ps)))
    print('基準に外れる記憶 %d 件' % bad)
    return 0


def main():
    if '--scan' in sys.argv:
        return scan()
    try:
        data = json.loads(sys.stdin.buffer.read().decode('utf-8', 'replace'))
    except ValueError:
        return 0
    path = (data.get('tool_input') or {}).get('file_path')
    if not isinstance(path, str) or not is_memory_file(path):
        return 0
    try:
        text = Path(path).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return 0
    ps = problems(text)
    if not ps:
        return 0
    reason = ('記憶 (memory) に中身を抱え込んでいます: %s。共通ルール「記憶 (memory) の使い方」により、'
              '覚えておく事実・ルール・好みは作業フォルダのファイル (入口・棚) か共通ルールの候補に書き、'
              '記憶にはその置き場所の案内と経緯だけを書きます (記憶は Codex・Antigravity から見えないため)。'
              '中身をファイルへ移してから、この記憶 (%s) を案内だけに書き直してください。' % ('・'.join(ps), path))
    print(json.dumps({'decision': 'block', 'reason': reason}, ensure_ascii=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
