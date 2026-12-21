"""engines/uninstall.py の試験。仮のホームで「入れる → 使う → 外す」をして、入れる前の形に戻ることを確かめる。
  python -X utf8 tests/uninstall_test.py   … 全部通れば 0
"""
import io
import json
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'engines'))
import install  # noqa: E402
import uninstall  # noqa: E402

results = []


def check(name, ok, detail=''):
    results.append((name, bool(ok), detail))


def quiet(fn, *args, **kw):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = fn(*args, **kw)
    return code, buf.getvalue()


def snap(*roots):
    """{パス: 中身}。バックアップの置き場所は除く"""
    out = {}
    for r in roots:
        for p in r.rglob('*'):
            if p.is_file() and 'backups' not in p.relative_to(r).parts:
                out[str(p)] = p.read_bytes()
    return out


def dirs(r):
    return sorted(str(p.relative_to(r)) for p in r.rglob('*') if p.is_dir() and 'backups' not in p.relative_to(r).parts)


def main():
    with tempfile.TemporaryDirectory(prefix='agentos_uninstall_test_') as tmp:
        tmp = Path(tmp)

        # ---- A: まっさらな人 (Codex と Antigravity だけ。作業フォルダにルールとスキル)
        home, pr = tmp / 'a' / 'home', tmp / 'a' / 'projects'
        (home / '.codex').mkdir(parents=True)
        (home / '.gemini').mkdir()
        demo = pr / 'demo'
        (demo / '.claude' / 'skills' / 's1').mkdir(parents=True)
        (demo / 'CLAUDE.md').write_text('# demo\n', encoding='utf-8')
        (demo / '.claude' / 'skills' / 's1' / 'SKILL.md').write_text('---\nname: s1\n---\n本文\n', encoding='utf-8')
        before, before_dirs, before_pr = snap(home, pr), dirs(home), dirs(pr)

        code, out = quiet(uninstall.main, [], home=home, projects_root=pr)
        check('入れる前のバックアップが無ければ何もせず 2 を返す', code == 2 and snap(home, pr) == before, out[-200:])

        code, out = quiet(install.main, ['--write'], home=home, projects_root=pr)
        m = uninstall.load_manifest(home)
        check('入れると入れる前の形をバックアップする (無かった物は backup なし)', code == 0 and m is not None
              and all(e['backup'] is None for e in m['files']) and str(home / '.claude') in m['dirs_created'], out[-300:])
        check('入れると作業フォルダに .agents/ のコピーができる', (demo / '.agents' / 'skills' / 's1' / 'SKILL.md').is_file()
              and (demo / '.agents' / 'rules' / 'agent-os.md').is_file())

        st = home / '.claude' / 'settings.json'   # 入れた後に、その人が許可を足した
        data = json.loads(st.read_text(encoding='utf-8'))
        data['permissions'] = {'allow': ['Bash(ls)']}
        st.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        for name in uninstall.RUNTIME_FILES:   # 使っているうちにフックが書く物
            (home / '.claude' / 'hooks' / name).write_text('動いた\n', encoding='utf-8')

        mid = snap(home, pr)
        code, out = quiet(uninstall.main, [], home=home, projects_root=pr)
        check('見るだけでは何も変えず、することを見せて 1 を返す', code == 1 and snap(home, pr) == mid and 'する: ' in out, out[-300:])

        code, out = quiet(uninstall.main, ['--write'], home=home, projects_root=pr)
        after = snap(home, pr)
        extra = {k for k in after if k not in before}
        check('外すと、入れる前に無かった物は settings.json の足した設定だけが残る', extra == {str(st)}, str(sorted(extra))[:300])
        check('settings.json はフックの欄だけ外し、入れた後に足した許可は残す',
              json.loads(st.read_text(encoding='utf-8')) == {'permissions': {'allow': ['Bash(ls)']}}, st.read_text(encoding='utf-8')[:200])
        check('入れる前からあった物はすべて同じ中身', all(after.get(k) == v for k, v in before.items()))
        check('フックが動いて書いた物も消え、入れたときに作った hooks のフォルダも残らない',
              not (home / '.claude' / 'hooks').exists(), str(dirs(home)))
        check('作業フォルダの .agents/ は消え、作業フォルダの元のフォルダの形に戻る', dirs(pr) == before_pr, str(dirs(pr)))
        check('~/.codex・~/.gemini の下のフォルダの形も入れる前に戻る',
              [d for d in dirs(home) if not d.startswith('.claude')] == [d for d in before_dirs if not d.startswith('.claude')], str(dirs(home)))
        check('戻す前の中身をバックアップし、入れたときのバックアップは .done にする',
              any((home / '.claude' / 'backups' / 'agent-os-uninstall').rglob('index.json'))
              and uninstall.load_manifest(home) is None and any((home / '.claude' / 'backups').glob('agent-os-install.*.done')), out[-200:])

        code, out = quiet(install.main, ['--write'], home=home, projects_root=pr)
        check('もう一度入れると、そのときの形を新しくバックアップする', code == 0 and uninstall.load_manifest(home) is not None
              and any(e['backup'] for e in uninstall.load_manifest(home)['files'] if e['path'] == str(st)), out[-200:])

        # ---- B: 前から自分の物がある人 (Claude Code・Codex)
        home, pr = tmp / 'b' / 'home', tmp / 'b' / 'projects'
        pr.mkdir(parents=True)
        (home / '.claude' / 'skills' / 'mine').mkdir(parents=True)
        (home / '.codex').mkdir()
        (home / '.claude' / 'CLAUDE.md').write_text('# 私の決まり\n', encoding='utf-8')
        own = {'hooks': {'Stop': [{'hooks': [{'type': 'command', 'command': 'python my.py'}]}]}, 'model': 'x'}
        (home / '.claude' / 'settings.json').write_text(json.dumps(own, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        (home / '.claude' / 'skills' / 'mine' / 'SKILL.md').write_text('---\nname: mine\n---\n', encoding='utf-8')
        (home / '.claude' / 'lessons.md').write_text('私の候補\n', encoding='utf-8')
        (home / '.codex' / 'AGENTS.md').write_text('# Codex の私の決まり\n', encoding='utf-8')
        own_proc = home / '.claude' / '手順' / 'ルールの自己進化.md'   # 元の手順書と同じ名前の、自分の物
        own_proc.parent.mkdir()
        own_proc.write_text('私の手順\n', encoding='utf-8')
        before = snap(home, pr)
        quiet(install.main, ['--write'], home=home, projects_root=pr)
        check('(B) 同じ名前の自分の手順書は、入れても上書きしない', own_proc.read_text(encoding='utf-8') == '私の手順\n')
        check('(B) 入れると自分のルールはコピーに替わる', '私の決まり' not in (home / '.claude' / 'CLAUDE.md').read_text(encoding='utf-8'))
        code, out = quiet(uninstall.main, ['--write'], home=home, projects_root=pr)
        after = snap(home, pr)
        check('(B) 外すと、入れる前からあった物はすべて同じ中身に戻り、増えた物はない',
              after == before, str(sorted(set(after) ^ set(before)))[:300] + ' / 違う: ' + str([k for k in before if after.get(k) != before[k]])[:300])

        # ---- C: 入れた後に教訓の候補を書き足した人
        home, pr = tmp / 'c' / 'home', tmp / 'c' / 'projects'
        pr.mkdir(parents=True)
        (home / '.claude').mkdir(parents=True)
        quiet(install.main, ['--write'], home=home, projects_root=pr)
        lessons = home / '.claude' / 'lessons.md'
        lessons.write_text(install.LESSONS_TEMPLATE + '- [2026-12-10] [回数: 1] 試し：書き足した\n', encoding='utf-8')
        code, out = quiet(uninstall.main, ['--write'], home=home, projects_root=pr)
        check('(C) 書き足した教訓の候補は残し、残したと知らせる', lessons.is_file() and '残す: ' in out, out[-300:])

        # ---- D: 入れる前から ~/.claude/hooks に記録があった人 (手で組んだ形から入れ直した など)
        home, pr = tmp / 'd' / 'home', tmp / 'd' / 'projects'
        pr.mkdir(parents=True)
        (home / '.claude' / 'hooks').mkdir(parents=True)
        log = home / '.claude' / 'hooks' / 'codex_bridge.log'
        log.write_text('前からの記録\n', encoding='utf-8')
        quiet(install.main, ['--write'], home=home, projects_root=pr)
        with log.open('a', encoding='utf-8') as f:
            f.write('入れた後の記録\n')
        code, out = quiet(uninstall.main, ['--write'], home=home, projects_root=pr)
        check('(D) 入れる前から hooks のフォルダがあれば、フックの記録は消さない', log.is_file(), out[-300:])

    fails = [r for r in results if not r[1]]
    for name, ok, detail in results:
        print('[%s] %s' % ('通った' if ok else '落ちた', name) + ('' if ok else '\n    ' + detail))
    print('結果: 失敗 %d 件' % len(fails))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
