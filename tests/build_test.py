"""engines/build.py の試験 (段階 2・3)。本物のホームには触らず、仮のホームと仮の core で確かめる。
  python -X utf8 tests/build_test.py   … 全部通れば 0
"""
import io
import json
import shutil
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'engines'))
import build  # noqa: E402

HOOKS = {'hooks': [
    {'name': 'a', 'event': 'stop', 'command': 'python "{AGENT_OS}/core/hooks/x.py" stop', 'timeout': 15, 'statusMessage': '確認中'},
    {'name': 'b', 'event': 'pre_tool', 'tools': '*', 'command': 'python "{AGENT_OS}/core/hooks/x.py" pre-tool', 'timeout': 15},
    {'name': 'c', 'event': 'post_tool', 'tools': ['edit', 'write'], 'command': 'python y.py', 'timeout': 30},
]}


PROJECTS = None   # 仮の作業フォルダの並ぶ場所 (main で決める。本物の作業フォルダを見ないため)


def run(home, src, bk, core, argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = build.main(argv + ['--all'], home=home, source=src, backups=bk, core=core, projects_root=PROJECTS)
    return code, buf.getvalue()


def main():
    global PROJECTS
    tmp = Path(tempfile.mkdtemp(prefix='agentos_build_test_'))
    PROJECTS = tmp / 'projects'
    PROJECTS.mkdir()
    results = []
    try:
        # 仮の作業フォルダ: A は一番上の CLAUDE.md、B は .claude/CLAUDE.md とスキル、C はルールなし
        pa, pb, pc = PROJECTS / 'A', PROJECTS / 'B', PROJECTS / 'C'
        pa.mkdir()
        (pa / 'CLAUDE.md').write_bytes('# A の決まり\r\n'.encode('utf-8'))
        (pb / '.claude' / 'skills' / 'cheat').mkdir(parents=True)
        (pb / '.claude' / 'CLAUDE.md').write_text('# B の決まり\n', encoding='utf-8')
        (pb / '.claude' / 'skills' / 'cheat' / 'SKILL.md').write_text('---\nname: cheat\n---\n# 本文\n', encoding='utf-8')
        pc.mkdir()
        home = tmp / 'home'
        (home / '.claude').mkdir(parents=True)
        (home / '.codex').mkdir()
        core = tmp / 'core'
        (core / 'rules').mkdir(parents=True)
        src = core / 'rules' / 'global.md'
        body = '# 決まり\r\n\r\n- 日本語で書く。\r\n'
        src.write_bytes(body.encode('utf-8'))
        (home / '.claude' / 'CLAUDE.md').write_bytes(body.encode('utf-8'))   # 今は元と同じ中身 (頭なし)
        bk = tmp / 'backups'

        # ---- ルール (段階 2)
        code, out = run(home, src, bk, core, [])
        results.append(('見るだけのモードは違いを見せて 1 を返し、書かない', code == 1 and '+> **この共通ルールは' in out
                        and (home / '.claude' / 'CLAUDE.md').read_bytes() == body.encode('utf-8'), out[:200]))
        results.append(('Antigravity を入れていなければ ~/.gemini を作らない', not (home / '.gemini').exists(), ''))

        code, out = run(home, src, bk, core, ['--write'])
        c = (home / '.claude' / 'CLAUDE.md').read_bytes().decode('utf-8')
        x = (home / '.codex' / 'AGENTS.md').read_bytes().decode('utf-8')
        results.append(('書くと Claude Code のコピーは「頭 + 元の全文」で、改行は元の CRLF のまま',
                        c.startswith('> **この共通ルールは Agent OS の写しです。**') and c.endswith(body) and '\n' not in c.replace('\r\n', ''), repr(c[:120])))
        results.append(('Codex のコピーは変換スクリプトの印で始まり、元の全文で終わる', x.startswith(build.NOTE_MARK) and x.endswith(body), repr(x[:80])))
        results.append(('書く前のコピーをバックアップする (Claude Code の分 1 個)', len(list(bk.glob('claude_CLAUDE.md.*'))) == 1, str(list(bk.iterdir()))))

        code, out = run(home, src, bk, core, [])
        results.append(('書いた後は「すべて元と同じ」で 0 を返す', code == 0 and 'すべて元と同じ' in out, out[:200]))

        # ---- この人だけのルール (personal.md。ほかの人が入れる形の段階 2)
        before = (home / '.claude' / 'CLAUDE.md').read_bytes()
        pers = core / 'rules' / 'personal.md'
        pers.write_text('## この人だけ\n- 「ええで」は承認。\n', encoding='utf-8')   # LF で書く
        code, out = run(home, src, bk, core, ['--write'])
        c = (home / '.claude' / 'CLAUDE.md').read_bytes().decode('utf-8')
        x = (home / '.codex' / 'AGENTS.md').read_bytes().decode('utf-8')
        want = body.rstrip('\r\n') + '\r\n\r\n## この人だけ\r\n- 「ええで」は承認。'
        results.append(('personal.md があれば、元の後ろに 1 行空けてつなぎ、改行は元の CRLF に合わせる',
                        c.endswith(want) and x.endswith(want) and '\n' not in c.replace('\r\n', ''), repr(c[-80:])))
        pers.write_text('\n\n', encoding='utf-8')
        code, out = run(home, src, bk, core, ['--write'])
        results.append(('personal.md が空なら何も足さない', (home / '.claude' / 'CLAUDE.md').read_bytes() == before, ''))
        pers.unlink()
        code, out = run(home, src, bk, core, ['--write'])
        results.append(('personal.md を消せば、コピーは global.md だけの形に戻る', (home / '.claude' / 'CLAUDE.md').read_bytes() == before, ''))
        results.append(('personal.md がなくても動く (誰かが入れたばかりの形)', code == 0, out[:200]))

        # ---- フック (段階 3)
        (core / 'hooks').mkdir()
        (core / 'hooks' / 'hooks.json').write_text(json.dumps(HOOKS, ensure_ascii=False), encoding='utf-8')
        st = home / '.claude' / 'settings.json'
        st.write_text(json.dumps({'hooks': {'Old': []}, 'language': 'japanese', 'env': {'A': '1'}}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        code, out = run(home, src, bk, core, ['--write'])
        s = json.loads(st.read_text(encoding='utf-8'))
        h = s['hooks']
        root = str(build.ROOT).replace('\\', '/')
        ok = (list(s) == ['hooks', 'language', 'env'] and s['env'] == {'A': '1'} and list(h) == ['Stop', 'PreToolUse', 'PostToolUse']
              and 'matcher' not in h['Stop'][0] and h['Stop'][0]['hooks'][0] == {'type': 'command', 'command': 'python "%s/core/hooks/x.py" stop' % root, 'timeout': 15, 'statusMessage': '確認中'}
              and h['PreToolUse'][0]['matcher'] == '*' and h['PostToolUse'][0]['matcher'] == 'Edit|MultiEdit|NotebookEdit|Write')
        results.append(('settings.json は hooks 欄だけを作り直し、ほかの設定と並びは残す', ok, json.dumps(s, ensure_ascii=False)[:300]))
        results.append(('settings.json を書く前のコピーをバックアップする', len(list(bk.glob('claude_settings.json.*'))) == 1, ''))

        # ---- スキル (段階 3)
        sk = core / 'skills' / 'demo'
        sk.mkdir(parents=True)
        (sk / 'SKILL.md').write_text('---\nname: demo\ndescription: 試し\n---\n\n# 本文\n', encoding='utf-8')
        (sk / 'tool.py').write_bytes(b'print(1)\n')
        code, out = run(home, src, bk, core, ['--write'])
        cs = home / '.claude' / 'skills' / 'demo' / 'SKILL.md'
        t = cs.read_text(encoding='utf-8') if cs.is_file() else ''
        ok = (t.startswith('---\nname: demo') and build.NOTE_MARK in t and t.endswith('# 本文\n')
              and (home / '.codex' / 'skills' / 'demo' / 'tool.py').read_bytes() == b'print(1)\n')
        results.append(('スキルを Claude Code・Codex へ写し、SKILL.md の --- の後に断り書きを入れる', ok, repr(t[:120])))

        own = home / '.claude' / 'skills' / 'mine'   # 同期スクリプトが作っていない (印のない) スキルは消さない
        own.mkdir()
        (own / 'SKILL.md').write_text('---\nname: mine\n---\n', encoding='utf-8')
        shutil.rmtree(sk)
        code, out = run(home, src, bk, core, ['--write'])
        results.append(('元から消えたスキルのコピーは消し、印のないスキルは残す',
                        not (home / '.claude' / 'skills' / 'demo').exists() and not (home / '.codex' / 'skills' / 'demo').exists() and own.is_dir(), out[:300]))

        # ---- 手順書 (ほかの人が入れる形の段階 3)
        (core / '手順').mkdir()
        proc = '# 手順\r\n\r\n- 候補に書く。\r\n'.encode('utf-8')
        (core / '手順' / '自己進化.md').write_bytes(proc)
        mine = home / '.claude' / '手順' / '自分の.md'   # 元にない手順書は消さない
        mine.parent.mkdir(parents=True)
        mine.write_bytes(b'x')
        code, out = run(home, src, bk, core, ['--write'])
        results.append(('手順書は ~/.claude/手順/ へ中身をそのまま (頭の文なし・CRLF のまま) 写し、Codex には写さない',
                        (home / '.claude' / '手順' / '自己進化.md').read_bytes() == proc and not (home / '.codex' / '手順').exists(), out[:200]))
        results.append(('元にない手順書は消さない', mine.read_bytes() == b'x', ''))
        proc2 = '# 手順\r\n\r\n- 候補に書く。直した。\r\n'.encode('utf-8')   # 元を直すと、同期スクリプトが前に書いたコピーは新しくなる
        (core / '手順' / '自己進化.md').write_bytes(proc2)
        code, out = run(home, src, bk, core, ['--write'])
        results.append(('元を直すと、同期スクリプトが前に書いた手順書 (記録の指紋が合う) は新しくなる',
                        (home / '.claude' / '手順' / '自己進化.md').read_bytes() == proc2, out[:200]))
        (core / '手順' / '自分の.md').write_bytes(b'core')   # 元に足した手順書と同じ名前の、その人の物がある
        code, out = run(home, src, bk, core, ['--write'])
        results.append(('元に足した手順書と同じ名前の、その人の物は上書きせず「触らない」と知らせる',
                        mine.read_bytes() == b'x' and '触らない: ' in out and '自分の.md' in out, out[:300]))
        (core / '手順' / '自分の.md').unlink()

        # ---- 作業フォルダ (段階 4。Antigravity を入れる前)
        bs = pb / '.agents' / 'skills' / 'cheat' / 'SKILL.md'
        t = bs.read_text(encoding='utf-8') if bs.is_file() else ''
        results.append(('作業フォルダのスキルを .agents/skills へ、変換スクリプトと同じ断り書きで写す',
                        t.startswith('---\nname: cheat') and build.PROJECT_SKILL_NOTE in t and t.endswith('# 本文\n'), repr(t[:150])))
        results.append(('Antigravity を入れる前は作業フォルダに .agents/rules を作らない',
                        not (pa / '.agents').exists() and not (pb / '.agents' / 'rules').exists(), ''))

        # ---- 写す先に同じ名前の、コピーでない物がある (その人が自分で置いた物は上書きしない)
        p2 = tmp / 'projects2'
        pd = p2 / 'D'
        (pd / '.claude' / 'skills' / 'own').mkdir(parents=True)
        (pd / '.claude' / 'skills' / 'own' / 'SKILL.md').write_text('---\nname: own\n---\n元\n', encoding='utf-8')
        (pd / '.claude' / 'skills' / 'two').mkdir()
        (pd / '.claude' / 'skills' / 'two' / 'SKILL.md').write_text('---\nname: two\n---\n元\n', encoding='utf-8')
        mine_sk = pd / '.agents' / 'skills' / 'own' / 'SKILL.md'
        mine_sk.parent.mkdir(parents=True)
        mine_text = '---\nname: own\n---\n自分で置いた\n'.encode('utf-8')
        mine_sk.write_bytes(mine_text)
        (pd / '.agents' / 'skills' / 'two').mkdir()   # SKILL.md は無いが自分の物がある
        (pd / '.agents' / 'skills' / 'two' / 'tool.py').write_bytes(b'mine\n')
        buf = io.StringIO()
        with redirect_stdout(buf):
            build.main(['--write', '--all'], home=home, source=src, backups=bk, core=core, projects_root=p2)
        out = buf.getvalue()
        results.append(('写す先にコピーでない同じ名前のスキルがあれば、上書きも書き足しもせず「触らない」と知らせる',
                        mine_sk.read_bytes() == mine_text
                        and sorted(x.name for x in (pd / '.agents' / 'skills' / 'two').iterdir()) == ['tool.py']
                        and out.count('触らない: ') == 2, out[:300]))
        mine_sk.unlink()
        shutil.rmtree(pd / '.agents' / 'skills' / 'two')
        with redirect_stdout(io.StringIO()):
            build.main(['--write', '--all'], home=home, source=src, backups=bk, core=core, projects_root=p2)
        results.append(('自分の物をどければ、次からは写す',
                        build.NOTE_MARK in mine_sk.read_text(encoding='utf-8')
                        and (pd / '.agents' / 'skills' / 'two' / 'SKILL.md').is_file(), ''))

        # ---- Antigravity (入れたとき)
        (home / '.gemini').mkdir()
        auto = [str(p) for n, p, o, w in build.plan(home, src, core, None, PROJECTS, agy=False) if o != w]
        dflt = [str(p) for n, p, o, w in build.plan(home, src, core, None, PROJECTS) if o != w]
        results.append(('agy=False なら Antigravity の分を書かず、plan の既定は AGY_AUTO に従う',
                        not any('.gemini' in x or 'rules' in x for x in auto)
                        and any('.gemini' in x for x in dflt) == build.AGY_AUTO, str(auto)))
        code, out = run(home, src, bk, core, ['--write'])
        g = home / '.gemini' / 'config' / 'rules' / 'agent-os.md'
        ah = home / '.gemini' / 'config' / 'hooks.json'
        a = json.loads(ah.read_text(encoding='utf-8')) if ah.is_file() else {}
        gt = g.read_bytes().decode('utf-8') if g.is_file() else ''
        ok = (gt.startswith('---\r\ntrigger: always_on\r\n---\r\n' + build.NOTE_MARK) and gt.endswith(body)
              and not (home / '.gemini' / 'AGENTS.md').exists()
              and list(a.get('agent-os', {})) == ['Stop', 'PreToolUse', 'PostToolUse']
              and a['agent-os']['PreToolUse'][0]['matcher'] == '*'
              and 'agy_bridge.py' in a['agent-os']['Stop'][0]['command'] and 'hooks' not in a['agent-os']['Stop'][0])
        results.append(('手で書くと ~/.gemini/config/rules/agent-os.md (trigger: always_on) と、Stop を包まない hooks.json を作る', ok, repr(gt[:120]) + out[:200]))
        ra, rb = pa / '.agents' / 'rules' / 'agent-os.md', pb / '.agents' / 'rules' / 'agent-os.md'
        aa = ra.read_bytes().decode('utf-8') if ra.is_file() else ''
        ab = rb.read_text(encoding='utf-8') if rb.is_file() else ''
        results.append(('作業フォルダのルールを .agents/rules/agent-os.md へ写す (trigger: always_on。改行は元のまま)',
                        aa.startswith('---\r\ntrigger: always_on\r\n---\r\n' + build.NOTE_MARK) and aa.endswith('# A の決まり\r\n') and '`CLAUDE.md`' in aa
                        and ab.startswith('---\ntrigger: always_on\n---\n') and ab.endswith('# B の決まり\n') and '`.claude/CLAUDE.md`' in ab
                        and not (pc / '.agents').exists(), repr(aa[:100])))
        ra.write_text('自分で書いた物\n', encoding='utf-8')   # 印のない写し先は触らない
        (pb / 'AGENTS.md').write_text('一番上の AGENTS.md\n', encoding='utf-8')         # 一番上に AGENTS.md があれば写さない
        names = [n for n, p, o, w in build.plan(home, src, core, build.ALL_KINDS, PROJECTS) if o != w]
        results.append(('印のない写し先と、一番上に AGENTS.md のあるフォルダは触らない',
                        not any(n.startswith(('A のルール', 'B のルール')) for n in names), str(names)))

        src.write_bytes((body + '- 新しい決まり。\r\n').encode('utf-8'))
        code, out = run(home, src, bk, core, [])
        results.append(('元のルールを直すと 3 つとも違いとして出る', code == 1 and out.count('=== ') == 3 and '+- 新しい決まり。' in out, out[:300]))

        # ---- 会話の始めに写す (メモ帳などで元を直したとき)
        hs = HOOKS['hooks'] + [{'name': 's', 'event': 'session_start', 'command': 'python z.py start', 'timeout': 30}]
        ch = build.claude_hooks(hs)
        results.append(('session_start は Claude Code の SessionStart になり、matcher を付けない',
                        ch.get('SessionStart') == [{'hooks': [{'type': 'command', 'command': 'python z.py start', 'timeout': 30}]}], str(ch.get('SessionStart'))))
        keep = build.AGY_SESSION_START
        try:
            build.AGY_SESSION_START = False
            off = build.antigravity_hooks(hs)['agent-os']
            build.AGY_SESSION_START = True
            on = build.antigravity_hooks(hs)['agent-os']
        finally:
            build.AGY_SESSION_START = keep
        results.append(('Antigravity の SessionStart は AGY_SESSION_START が True のときだけ、包まずに登録する',
                        'SessionStart' not in off and 'agy_bridge.py' in on['SessionStart'][0]['command'] and 'hooks' not in on['SessionStart'][0],
                        str(list(off)) + str(list(on))))
        written = build.sync_auto(home=home, source=src, core=core, projects_root=PROJECTS, backups=bk)
        paths = [p for _, p in written]
        n_claude = build.start_notice(paths, 'Claude Code', home=home)
        n_codex = build.start_notice(paths, 'Codex', home=home)
        n_agy = build.start_notice(paths, 'Antigravity', home=home, cwd=str(pb))
        results.append(('会話の始めに写すと、各エンジンが読む全体のルールのコピーだけを読み直しの文に挙げる',
                        n_claude and str(home / '.claude' / 'CLAUDE.md') in n_claude and 'AGENTS.md' not in n_claude
                        and n_codex and str(home / '.codex' / 'AGENTS.md') in n_codex
                        and n_agy and 'agent-os.md' in n_agy and str(pb) not in n_agy, str(paths)))
        again = build.sync_auto(home=home, source=src, core=core, projects_root=PROJECTS, backups=bk)
        results.append(('コピーが新しければ何も書かず、読み直しの文も出さない',
                        again == [] and build.start_notice([], 'Claude Code', home=home) is None, str(again)))
        (pb / 'AGENTS.md').unlink()
        (pb / '.claude' / 'CLAUDE.md').write_text('# B の新しい決まり\n', encoding='utf-8')
        paths = [p for _, p in build.sync_auto(home=home, source=src, core=core, projects_root=PROJECTS, backups=bk)]
        n_in = build.start_notice(paths, 'Antigravity', home=home, cwd=str(pb / 'sub'))
        n_out = build.start_notice(paths, 'Antigravity', home=home, cwd=str(pa))
        n_cc = build.start_notice(paths, 'Claude Code', home=home)
        results.append(('作業フォルダのルールのコピーは、そのフォルダ (の下) で始めた Antigravity にだけ挙げる',
                        n_in and str(rb) in n_in and n_out is None and n_cc is None, str(paths)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    bad = 0
    for name, ok, detail in results:
        print('[%s] %s' % ('通った' if ok else '失敗', name))
        if not ok:
            bad += 1
            print('    ', detail.replace('\n', ' '))
    print('結果: 失敗 %d 件' % bad)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
