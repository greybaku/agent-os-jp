"""engines/export.py の試験 (ほかの人が入れる形の段階 5)。書き出しは仮のフォルダへ。
  python -X utf8 tests/export_test.py   … 全部通れば 0
"""
import io
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'engines'))
import export  # noqa: E402

results = []


def check(name, ok, detail=''):
    results.append((name, bool(ok), detail))


def run(*args):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = export.main(list(args))
    return code, buf.getvalue()


def main():
    rels = export.export_files()
    if (ROOT / '.git').exists():
        check('配る物に共通ルール・同期スクリプト・入れるスクリプト・README が入る',
              {'core/rules/global.md', 'engines/build.py', 'engines/install.py', 'README.md'} <= set(rels), str(rels)[:300])
    else:   # zip で受け取った形など。配る物の一覧は git から作るので確かめられない
        print('[飛ばした] 配る物に共通ルール・同期スクリプト・入れるスクリプト・README が入る (Agent OS が git で持たれていないため)')
    check('この人だけのルール・入口・資料・この人の環境のツールは入らない',
          not (set(rels) & export.EXCLUDE) and not any(r.startswith('資料/') for r in rels), str(rels)[:300])
    check('この PC の人の言葉にホームの名前が入る', Path.home().name.lower() in export.personal_patterns())

    with tempfile.TemporaryDirectory(prefix='agentos_export_test_') as tmp:
        tmp = Path(tmp)
        src = tmp / 'src'
        (src / 'a').mkdir(parents=True)
        (src / 'a' / 'x.md').write_text('作った人は Someone です\n', encoding='utf-8')
        (src / 'someone-app.md').write_text('中身\n', encoding='utf-8')
        (src / 'ok.md').write_text('中身\n', encoding='utf-8')
        hits = export.scan(src, ['a/x.md', 'someone-app.md', 'ok.md'], ['someone'])
        check('個人の言葉を、中身 (大文字小文字を問わない) とファイルの名前の両方で見つける',
              hits == [('a/x.md', 'someone'), ('someone-app.md', 'someone')], str(hits))
        (src / 'LICENSE').write_text('Copyright (c) Someone / Real Name\n', encoding='utf-8')
        hits = export.scan(src, ['LICENSE', 'a/x.md'], ['real name', 'someone'], account='someone')
        check('アカウントの名前は LICENSE の中だけ通し、本名とほかのファイルは見つける',
              hits == [('LICENSE', 'real name'), ('a/x.md', 'someone')], str(hits))

        check('無いフォルダ・空のフォルダには書き出せる', export.target_ok(tmp / 'none') and export.target_ok(src / 'a' / '..' / 'a') is False
              and export.target_ok((tmp / 'empty').mkdir() or tmp / 'empty'))
        other = tmp / 'other'
        other.mkdir()
        (other / 'mine.txt').write_text('私の物', encoding='utf-8')
        code, out = run('--to', str(other), '--write')
        check('空でなく印もないフォルダには書き出さず 2 を返す (中身を消さない)',
              code == 2 and sorted(p.name for p in other.iterdir()) == ['mine.txt'], out[-200:])

        dst = tmp / 'dst'
        code, out = run('--to', str(dst))
        check('見るだけでは何も書かない', code == 0 and not dst.exists(), out[-200:])
        code, out = run('--to', str(dst), '--write')
        check('書き出すと配る物と印ができる', code == 0 and (dst / export.MARK).is_file()
              and all((dst / r).is_file() for r in rels) and not (dst / 'HANDOFF.md').exists(), out[-200:])
        (dst / 'old.txt').write_text('古い', encoding='utf-8')
        (dst / '.git').mkdir()
        (dst / '.git' / 'HEAD').write_text('ref', encoding='utf-8')
        code, out = run('--to', str(dst), '--write')
        check('書き出し直すと、配る物にない物は消し、.git の下は残す',
              code == 0 and not (dst / 'old.txt').exists() and (dst / '.git' / 'HEAD').is_file(), out[-200:])
        check('書き出すと、前の版から消した物の一覧 (.agent-os-removed) もできる', (dst / export.REMOVED).is_file())

        # ---- 前の版から消した物の一覧 (仮の git のリポジトリで)
        import shutil
        import subprocess
        if shutil.which('git'):
            repo = tmp / 'repo'
            (repo / 'core' / 'skills' / 'old').mkdir(parents=True)
            (repo / '資料').mkdir()
            for rel in ('keep.md', 'core/skills/old/SKILL.md', '資料/memo.md', 'moved.md'):
                (repo / rel).write_text('x\n', encoding='utf-8')
            g = ['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@example.com']
            subprocess.run(['git', 'init', '-q', str(repo)], check=True)
            subprocess.run(g + ['add', '-A'], check=True)
            subprocess.run(g + ['commit', '-qm', '1'], check=True)
            subprocess.run(g + ['rm', '-rq', 'core/skills/old', '資料/memo.md'], check=True)
            subprocess.run(g + ['mv', 'moved.md', 'renamed.md'], check=True)
            subprocess.run(g + ['commit', '-qm', '2'], check=True)
            got = export.removed_files(repo)
            check('消した配る物と、名前を変えた前の名前が一覧に入り、資料/ の下は入らない',
                  got == ['core/skills/old/SKILL.md', 'moved.md'], str(got))
            fake = 'sk-' + 'ant-' + 'Zq7Wv5Ut3' * 4   # 試験のファイル自体が鍵の形にならないよう組み立てる
            (repo / 'conf.py').write_text('a = 1\nKEY = "%s"\n' % fake, encoding='utf-8')
            subprocess.run(g + ['add', 'conf.py'], check=True)
            subprocess.run(g + ['commit', '-qm', '3', '--no-verify'], check=True)
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = export.main(['--to', str(tmp / 'dst_secret'), '--write'], root=repo, projects_root=tmp / 'none')
            out = buf.getvalue()
            check('鍵の形があれば何も写さず、ファイル名と行を知らせ、値は出さない',
                  code == 1 and not (tmp / 'dst_secret').exists() and 'conf.py:2' in out and 'Zq7Wv5Ut3' not in out, out[-300:])
        else:
            print('[飛ばした] 前の版から消した物の一覧 (git が無いため)')

    fails = [r for r in results if not r[1]]
    for name, ok, detail in results:
        print('[%s] %s' % ('通った' if ok else '落ちた', name) + ('' if ok else '\n    ' + detail))
    print('結果: 失敗 %d 件' % len(fails))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
