"""engines/claude/on_core_edit.py の試験 (段階 2)。core/ に当たるかどうかの見分けだけを確かめる (同期スクリプトは動かさない)。
  python -X utf8 tests/on_core_edit_test.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'engines' / 'claude'))
import on_core_edit as m  # noqa: E402

G = str(ROOT / 'core' / 'rules' / 'global.md')
CASES = [
    ('Edit で core のルール', {'tool_input': {'file_path': G}}, True),
    ('Write で core のルール (/ 区切り)', {'tool_input': {'file_path': G.replace('\\', '/')}}, True),
    ('Edit で Agent OS の HANDOFF (core の外)', {'tool_input': {'file_path': str(ROOT / 'HANDOFF.md')}}, False),
    ('Edit で core の外のファイルに core のパスを書く (2026-12-09 に当たってしまった形)',
     {'tool_input': {'file_path': str(Path.home() / '.claude' / '手順' / 'ルールの自己進化.md'), 'new_string': '元 ' + G + ' を直す'}}, False),
    ('Edit でほかの作業フォルダ', {'tool_input': {'file_path': str(m.PROJECTS_ROOT / 'Sample App' / 'x.md')}}, False),
    ('Codex の apply_patch (Agent OS で相対パス)', {'cwd': str(ROOT), 'tool_input': {'command': '*** Begin Patch\n*** Update File: core/rules/global.md\n@@\n-a\n+b\n*** End Patch'}}, True),
    ('Codex の apply_patch (ほかのフォルダで core/ という名前)', {'cwd': str(m.PROJECTS_ROOT / 'Sample App'), 'tool_input': {'command': '*** Update File: core/x.py'}}, False),
    ('Codex の apply_patch (絶対パス)', {'cwd': 'C:/', 'tool_input': {'command': '*** Update File: ' + G}}, True),
    # 段階 4: 作業フォルダのルール・スキル
    ('Edit で作業フォルダの一番上の CLAUDE.md', {'tool_input': {'file_path': str(m.PROJECTS_ROOT /'Sample App' / 'CLAUDE.md')}}, True),
    ('Edit で作業フォルダの .claude/CLAUDE.md', {'tool_input': {'file_path': str(m.PROJECTS_ROOT /'Sample Project' / '.claude' / 'CLAUDE.md')}}, True),
    ('Edit で作業フォルダのスキル', {'tool_input': {'file_path': str(m.PROJECTS_ROOT /'Sample Project' / '.claude' / 'skills' / 'cheat' / 'SKILL.md')}}, True),
    ('Edit で作業フォルダのほかのファイル (HANDOFF.md)', {'tool_input': {'file_path': str(m.PROJECTS_ROOT /'Sample Project' / 'HANDOFF.md')}}, False),
    ('Edit で作業フォルダの下の階の CLAUDE.md', {'tool_input': {'file_path': str(m.PROJECTS_ROOT /'Sample Project' / 'sub' / 'CLAUDE.md')}}, False),
    ('Edit で Agent OS の一番上の CLAUDE.md という名前 (作業フォルダではない)', {'tool_input': {'file_path': str(ROOT / 'CLAUDE.md')}}, False),
    ('Codex の apply_patch (作業フォルダでスキルを直す)', {'cwd': str(m.PROJECTS_ROOT /'Sample Project'), 'tool_input': {'command': '*** Begin Patch\n*** Update File: .claude/skills/cheat/SKILL.md\n*** End Patch'}}, True),
    ('Codex の apply_patch (作業フォルダでほかのファイルを直す)', {'cwd': str(m.PROJECTS_ROOT /'Sample Project'), 'tool_input': {'command': '*** Update File: 道具/x.py'}}, False),
]


def hint_cases(m, agy_bridge, build):
    """入口のないフォルダで勧める文 (engines/handoff_hint.py) が、3 つの変換スクリプトの会話の始めから届くか。勧めの見分けそのものは handoff_hint_test"""
    import contextlib
    import io
    import json
    import handoff_hint
    cb = agy_bridge.cb
    keep = (handoff_hint.hint, cb.read_stdin, cb.sync, sys.argv, dict(handoff_hint.ON), handoff_hint.target)
    out = []
    try:
        build.sync_auto = lambda **kw: []
        import tempfile
        cwd = tempfile.mkdtemp(prefix='agentos_hintwire_')   # 入口のないフォルダ
        handoff_hint.target = lambda c, *a, **kw: Path(c)      # 場所の除外 (AppData の下) を外し、入り切りだけを見る
        def both():
            r = m.start({'cwd': cwd})
            a = agy_bridge.session_start({'hookEventName': 'SessionStart', 'cwd': cwd})
            return r, a
        handoff_hint.ON.update({k: False for k in handoff_hint.ON})
        r, a = both()
        out.append(('切ってあれば会話の始めに何も足さない', r is None and a == {}))
        handoff_hint.ON.update({k: True for k in handoff_hint.ON})
        r, a = both()
        out.append(('入れてあれば、本物の見分けで入口のないフォルダに勧めの文を渡す', 'handoff-setup' in str(r) and 'handoff-setup' in str(a)))
        handoff_hint.ON.update(keep[4])
        handoff_hint.target = keep[5]
        cwd = str(ROOT)
        handoff_hint.hint = lambda c, engine, **kw: 'TIP %s %s' % (engine, c)
        r = m.start({'cwd': cwd})
        ctx = ((r or {}).get('hookSpecificOutput') or {}).get('additionalContext', '')
        out.append(('Claude Code: コピーを書かなくても、勧めの文を additionalContext で渡す', ctx == 'TIP Claude Code %s' % cwd))
        build.sync_auto = lambda **kw: [('Claude Code', Path.home() / '.claude' / 'CLAUDE.md')]
        ctx = ((m.start({'cwd': cwd}) or {}).get('hookSpecificOutput') or {}).get('additionalContext', '')
        out.append(('Claude Code: 読み直しの文と勧めの文を両方渡す', 'CLAUDE.md' in ctx and ctx.endswith('TIP Claude Code %s' % cwd)))
        build.sync_auto = lambda **kw: []
        a = agy_bridge.session_start({'hookEventName': 'SessionStart', 'workspacePaths': [cwd]})
        msg = (((a.get('injectSteps') or [{}])[0]).get('systemMessage') or {}).get('systemMessage', '')
        out.append(('Antigravity: 勧めの文を injectSteps で渡す (workspacePaths から cwd を取る)', msg == 'TIP Antigravity %s' % cwd))
        cb.read_stdin = lambda *a, **kw: {'cwd': cwd, 'source': 'startup'}
        cb.sync = lambda c=None: []
        sys.argv = ['codex_bridge.py', 'sync']
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cb.main()
        ctx = json.loads(buf.getvalue() or '{}').get('hookSpecificOutput', {}).get('additionalContext', '')
        out.append(('Codex: 勧めの文を sync の additionalContext の終わりに渡す', ctx.endswith('TIP Codex %s' % cwd)))
        def boom(*a, **kw):
            raise OSError('試しの失敗')
        handoff_hint.hint = boom
        out.append(('勧めの文が失敗しても止めずに何も足さない', m.start({'cwd': cwd}) is None
                    and agy_bridge.session_start({'hookEventName': 'SessionStart', 'cwd': cwd}) == {}))
    finally:
        handoff_hint.hint, cb.read_stdin, cb.sync, sys.argv = keep[:4]
        handoff_hint.ON.update(keep[4])
        handoff_hint.target = keep[5]
    return out


def start_cases():
    """会話の始め (on_core_edit.start と Antigravity の変換スクリプトの session_start)。同期スクリプトの書く所を差し替え、本物のホームに触らない"""
    sys.path.insert(0, str(ROOT / 'engines'))
    sys.path.insert(0, str(ROOT / 'engines' / 'antigravity'))
    import build
    import agy_bridge
    home = Path.home()
    claude_md = home / '.claude' / 'CLAUDE.md'
    agy_md = home / '.gemini' / 'config' / 'rules' / 'agent-os.md'
    keep, keep_log, keep_cb_log = build.sync_auto, m.LOG, agy_bridge.cb.LOG
    m.LOG = Path(__file__).resolve().parent / '_on_core_edit_test.log'
    agy_bridge.cb.LOG = m.LOG   # 変換スクリプトの記録も本物の codex_bridge.log に書かない
    out = []
    try:
        build.sync_auto = lambda **kw: [('Claude Code', claude_md), ('Antigravity', agy_md)]
        r = m.start({'source': 'startup'})
        ctx = ((r or {}).get('hookSpecificOutput') or {}).get('additionalContext', '')
        out.append(('会話の始めに全体のルールのコピーを書いたら、Claude Code に読み直しの文を返す',
                    r and r['hookSpecificOutput']['hookEventName'] == 'SessionStart' and str(claude_md) in ctx and str(agy_md) not in ctx))
        a = agy_bridge.session_start({'hookEventName': 'SessionStart', 'workspacePaths': [str(ROOT)]})
        msg = (((a.get('injectSteps') or [{}])[0]).get('systemMessage') or {}).get('systemMessage', '')
        out.append(('Antigravity の会話の始めは injectSteps の systemMessage で読み直しを頼む', str(agy_md) in msg and str(claude_md) not in msg))
        build.sync_auto = lambda **kw: [('Codex のスキル x', home / '.codex' / 'skills' / 'x' / 'SKILL.md')]
        out.append(('ルール以外をコピーしただけなら何も返さない', m.start({}) is None and agy_bridge.session_start({}) == {}))
        def boom(**kw):
            raise OSError('試しの失敗')
        build.sync_auto = boom
        out.append(('同期スクリプトが失敗しても止めずに何も返さない', m.start({}) is None and agy_bridge.session_start({}) == {}))
        out += hint_cases(m, agy_bridge, build)
    finally:
        build.sync_auto, m.LOG, agy_bridge.cb.LOG = keep, keep_log, keep_cb_log
        try:
            (Path(__file__).resolve().parent / '_on_core_edit_test.log').unlink()
        except OSError:
            pass
    return out


def layout_cases():
    """作業フォルダの並ぶ場所の決め方 (資料/設計/フォルダの整理.md): 前の形 (Agent OS と同じ段) と新しい形 (隣の projects)"""
    import shutil
    import tempfile
    sys.path.insert(0, str(ROOT / 'engines'))
    import build
    out = [('フックと同期スクリプトの決め方が同じ', m.PROJECTS_ROOT == build.find_projects_root(m.ROOT) == build.PROJECTS_ROOT)]
    tmp = Path(tempfile.mkdtemp(prefix='agentos_layout_'))
    try:
        old = tmp / 'Claude Code' / 'Agent OS'
        old.mkdir(parents=True)
        (tmp / 'Claude Code' / 'Sample App').mkdir()
        out.append(('前の形: Agent OS と同じ段を作業フォルダの並ぶ場所にする', build.find_projects_root(old) == old.parent))
        new = tmp / 'Agents' / 'agent-os'
        new.mkdir(parents=True)
        (tmp / 'Agents' / 'projects' / 'sample-app').mkdir(parents=True)
        pr = build.find_projects_root(new)
        out.append(('新しい形: 隣の projects を作業フォルダの並ぶ場所にする', pr == new.parent / 'projects'))
        out.append(('新しい形の作業フォルダの一覧に Agent OS と projects 自身が入らない',
                    [d.name for d in build.projects(pr)] == ['sample-app']))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def main():
    bad = 0
    for name, ok in layout_cases():
        bad += not ok
        print('[%s] %s' % ('通った' if ok else '失敗', name))
    for name, data, want in CASES:
        got = m.touches_core(data)
        ok = got == want
        bad += not ok
        print('[%s] %s' % ('通った' if ok else '失敗', name))
    for name, ok in start_cases():
        bad += not ok
        print('[%s] %s' % ('通った' if ok else '失敗', name))
    print('結果: 失敗 %d 件' % bad)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
