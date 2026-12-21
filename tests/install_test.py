"""engines/install.py の試験 (ほかの人が入れる形の段階 4)。本物のホームには触らず、仮のホームで確かめる。
  python -X utf8 tests/install_test.py   … 全部通れば 0
"""
import io
import json
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'engines'))
import build  # noqa: E402
import install  # noqa: E402

results = []


def check(name, ok, detail=''):
    results.append((name, bool(ok), detail))


def run(home, projects, *args):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = install.main(list(args), home=home, projects_root=projects)
    return code, buf.getvalue()


def files(d):
    return sorted(str(p.relative_to(d)) for p in d.rglob('*')) if d.exists() else []


def main():
    with tempfile.TemporaryDirectory(prefix='agentos_install_test_') as tmp:
        tmp = Path(tmp)
        projects = tmp / 'projects'
        projects.mkdir()

        # ---- エンジンが 1 つも無い
        home = tmp / 'none'
        home.mkdir()
        code, out = run(home, projects)
        check('エンジンが無ければ何もせず 2 を返す', code == 2 and files(home) == [], out[-200:])

        # ---- 新しい版を上書きで展開した人: 前の版の残りを、バックアップを取ってから消す
        root = tmp / 'agent-os-new'
        (root / 'core' / 'skills' / 'old').mkdir(parents=True)
        (root / 'core' / 'skills' / 'old' / 'SKILL.md').write_text('古い\n', encoding='utf-8')
        (root / 'core' / 'rules').mkdir(parents=True)
        (root / 'core' / 'rules' / 'personal.md').write_text('私の決まり\n', encoding='utf-8')
        for n in ('入れる.bat', 'インストール.bat'):   # 名前を変える前の物と、今の物
            (root / n).write_text('x', encoding='utf-8')
        (root / '.agent-os-removed').write_text('入れる.bat\ncore/skills/old/SKILL.md\ncore/none.md\n../outside.md\n', encoding='utf-8')
        (tmp / 'outside.md').write_text('外\n', encoding='utf-8')
        home = tmp / 'upd'
        (home / '.claude').mkdir(parents=True)
        st = [(d, f) for d, f in install.steps(home, root) if d.startswith('前の版の残り')]
        check('新しい版の一覧にない、前の版の残りを見つける (無い物・外を指す物は数えない)',
              len(st) == 1 and '2 個' in st[0][0] and st[0][1] is not None, str([d for d, f in install.steps(home, root)])[:300])
        if st:
            st[0][1]()
        check('前の版の残りはバックアップを取ってから消し、空のフォルダも片付け、自分の物と外の物は残す',
              not (root / 'core' / 'skills' / 'old').exists() and (root / 'core' / 'skills').is_dir() is False
              and (root / 'core' / 'rules' / 'personal.md').is_file() and (tmp / 'outside.md').is_file()
              and any((home / '.claude' / 'backups' / 'agent-os-old').rglob('SKILL.md')))
        check('名前を変える前の .bat は消し、今の .bat は残す', not (root / '入れる.bat').exists() and (root / 'インストール.bat').is_file()
              and any((home / '.claude' / 'backups' / 'agent-os-old').rglob('入れる.bat')))

        # ---- Windows でない人 (今は対応しない)
        home = tmp / 'mac'
        (home / '.claude').mkdir(parents=True)
        real_win = install.is_windows
        install.is_windows = lambda: False
        try:
            code, out = run(home, projects, '--write')
        finally:
            install.is_windows = real_win
        check('Windows でなければ、何も書かず 2 を返し、Windows 専用と知らせる',
              code == 2 and files(home) == ['.claude'] and 'Windows 専用' in out, out[-300:])

        # ---- `python` という名前で Python が動かない人 (py でしか動かない・Store の替え玉)
        home = tmp / 'no_python'
        (home / '.claude').mkdir(parents=True)
        real = install.python_on_path
        install.python_on_path = lambda: '`python` という名前が見つからない'
        try:
            code, out = run(home, projects, '--write')
        finally:
            install.python_on_path = real
        check('`python` で Python が動かなければ、何も書かず 2 を返し、入れ直し方を知らせる',
              code == 2 and files(home) == ['.claude'] and 'Add python.exe to PATH' in out, out[-300:])
        check('この PC の `python` は動くと見る', install.python_on_path() is None, str(install.python_on_path()))

        # ---- ダブルクリックの .bat (--ask): 見せてから尋ね、はいの時だけ書く
        home = tmp / 'ask'
        (home / '.claude').mkdir(parents=True)
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = build.ask_then_write(install.main, ['--ask'], ask=lambda p: 'n', home=home, projects_root=projects)
        check('--ask で「はい」以外なら何も書かず 1 を返す', code == 1 and files(home) == ['.claude'] and '書かずに終わりました' in buf.getvalue(),
              buf.getvalue()[-200:])
        with redirect_stdout(io.StringIO()):
            code = build.ask_then_write(install.main, ['--ask'], ask=lambda p: '﻿y\r', home=home, projects_root=projects)
        check('--ask で y なら書く (流し込みの頭の BOM と行末の CR は除く)', code == 0 and (home / '.claude' / 'CLAUDE.md').is_file())
        check('入れる・外すの .bat が Agent OS の一番上にあり、CRLF で --ask を呼ぶ',
              all((ROOT / n).is_file() and b'\r\n' in (ROOT / n).read_bytes() and b'--ask' in (ROOT / n).read_bytes()
                  for n in ('インストール.bat', 'アンインストール.bat')))

        # ---- Codex だけ入っている人
        home = tmp / 'codex_only'
        (home / '.codex').mkdir(parents=True)
        code, out = run(home, projects)
        check('見るだけでは何も書かず、することを見せて 1 を返す', code == 1 and files(home) == ['.codex'] and 'する: ' in out, out[-300:])

        code, out = run(home, projects, '--write')
        hj = json.loads((home / '.codex' / 'hooks.json').read_text(encoding='utf-8'))
        bridge = str(ROOT / 'engines' / 'codex' / 'codex_bridge.py').replace('\\', '/')
        check('書くと ~/.claude と ~/.claude/hooks を作る (変換スクリプトが settings.json を読むため)',
              (home / '.claude' / 'hooks').is_dir(), out[-300:])
        check('Codex の hooks.json は 4 つの事象で Agent OS の変換スクリプトを直接呼ぶ',
              list(hj['hooks']) == ['SessionStart', 'PreToolUse', 'PostToolUse', 'Stop']
              and hj['hooks']['SessionStart'][0]['hooks'][0]['command'] == 'python "%s" sync' % bridge
              and hj['hooks']['Stop'][0]['hooks'][0]['command'] == 'python "%s" hook' % bridge, json.dumps(hj, ensure_ascii=False)[:300])
        check('教訓の候補の雛形を作る', (home / '.claude' / 'lessons.md').read_text(encoding='utf-8') == install.LESSONS_TEMPLATE)
        c = (home / '.claude' / 'CLAUDE.md').read_text(encoding='utf-8') if (home / '.claude' / 'CLAUDE.md').is_file() else ''
        check('同期スクリプトで、Claude Code・Codex のルールのコピーを書く',
              'この共通ルールは Agent OS の写しです' in c and (home / '.codex' / 'AGENTS.md').is_file(), c[:120])
        s = json.loads((home / '.claude' / 'settings.json').read_text(encoding='utf-8'))
        check('Claude Code の settings.json を作り、フック一覧を書く', 'Stop' in s.get('hooks', {}), json.dumps(s, ensure_ascii=False)[:200])
        check('手順書とスキルも写す', (home / '.claude' / '手順' / 'ルールの自己進化.md').is_file()
              and (home / '.claude' / 'skills' / 'handoff-setup' / 'SKILL.md').is_file()
              and (home / '.codex' / 'skills' / 'handoff-setup' / 'SKILL.md').is_file())
        check('Antigravity を入れていなければ ~/.gemini を作らない', not (home / '.gemini').exists())
        check('書いたら 0 を返す', code == 0, out[-300:])

        code, out = run(home, projects)
        check('入れた後に見ると「することはありません」で 0 を返す', code == 0 and 'することはありません' in out, out[-300:])
        check('Agent OS が書いたフックは「Agent OS のでないフック」と知らせない', 'Agent OS のでないフック' not in out, out[-300:])

        # ---- 前から自分の物がある人
        home = tmp / 'has_own'
        (home / '.claude').mkdir(parents=True)
        (home / '.codex').mkdir()
        (home / '.claude' / 'lessons.md').write_text('私の候補\n', encoding='utf-8')
        own_hooks = '{"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "python my.py"}]}]}}\n'
        (home / '.codex' / 'hooks.json').write_text(own_hooks, encoding='utf-8')
        mine = {'model': 'x', 'hooks': {'Stop': [{'hooks': [{'type': 'command', 'command': 'python claude_mine.py'}]}]}}
        (home / '.claude' / 'settings.json').write_text(json.dumps(mine) + '\n', encoding='utf-8')
        (home / '.claude' / 'CLAUDE.md').write_text('# 私の決まり\n', encoding='utf-8')
        code, out = run(home, projects)
        check('自分の全体のルール (CLAUDE.md) があれば、入れている間は効かないことと移し先 (personal.md) を知らせる',
              'CLAUDE.md はその人のルール' in out and 'personal.md' in out, out[-500:])
        check('Claude Code の settings.json に自分のフックがあれば、入れている間は動かないことと移し先を知らせる',
              '知らせ: ' in out and 'python claude_mine.py' in out and 'hooks.json に足す' in out, out[-500:])
        code, out = run(home, projects, '--write')
        check('前からある教訓の候補は書き換えない', (home / '.claude' / 'lessons.md').read_text(encoding='utf-8') == '私の候補\n')
        check('別のフックを書いた Codex の hooks.json は書き換えず、足し方を知らせる',
              (home / '.codex' / 'hooks.json').read_text(encoding='utf-8') == own_hooks and '知らせ: ' in out and 'codex_bridge.py' in out, out[-400:])

        # ---- 前から変換スクリプトを呼んでいる人 (作った人の中継の形)
        home = tmp / 'relay'
        (home / '.codex').mkdir(parents=True)
        relay = '{"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "python \\"C:/x/.claude/hooks/codex_bridge.py\\" hook"}]}]}}\n'
        (home / '.codex' / 'hooks.json').write_text(relay, encoding='utf-8')
        code, out = run(home, projects, '--write')
        check('既に変換スクリプトを呼ぶ hooks.json は触らず、知らせも出さない (信頼し直しを起こさない)',
              (home / '.codex' / 'hooks.json').read_text(encoding='utf-8') == relay and '知らせ: ' not in out, out[-300:])

    fails = [r for r in results if not r[1]]
    for name, ok, detail in results:
        print('[%s] %s' % ('通った' if ok else '落ちた', name) + ('' if ok else '\n    ' + detail))
    print('結果: 失敗 %d 件' % len(fails))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
