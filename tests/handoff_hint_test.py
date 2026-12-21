"""engines/handoff_hint.py の試験。仮のホームと作業フォルダで、勧める・勧めないを確かめる (本物の作業フォルダは読むだけ)。
  python -X utf8 tests/handoff_hint_test.py
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'engines'))
import build  # noqa: E402
import handoff_hint as h  # noqa: E402


def write(p, body=''):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding='utf-8')


def git_init(d):
    d.mkdir(parents=True, exist_ok=True)
    subprocess.run(['git', 'init', '-q', str(d)], check=True)


def main():
    base = Path(tempfile.mkdtemp(prefix='agentos_hint_'))
    home = base / 'home'
    projects = home / 'Desktop' / 'Agents' / 'projects'
    skip = base / 'skip.txt'
    cases = []

    def hint(cwd, **kw):
        return h.hint(str(cwd), 'Claude Code', home=home, projects_root=projects, skip_file=skip, on=kw.pop('on', True))

    def case(name, cwd, want, **kw):
        got = hint(cwd, **kw)
        cases.append((name, (got is not None) == want, repr(got)[:160]))

    try:
        # 作業フォルダ (projects の下)
        (projects / 'empty').mkdir(parents=True)
        case('勧める: projects の下で入口がない', projects / 'empty', True)
        (projects / 'empty' / 'src' / 'deep').mkdir(parents=True)
        case('勧める: projects の下の深い所で始めても、その作業フォルダを見る', projects / 'empty' / 'src' / 'deep', True)
        got = hint(projects / 'empty' / 'src')
        cases.append(('勧めの文は作業フォルダの一番上を指す', got is not None and str(projects / 'empty') + '`' in got
                      and str(projects / 'empty' / 'src') + '`' not in got, repr(got)[:120]))
        write(projects / 'a' / 'HANDOFF.md', '# 入口\n')
        case('勧めない: HANDOFF.md がある (言葉は問わない)', projects / 'a', False)
        write(projects / 'b' / 'docs' / '引き継ぎ.md', '> このファイルを最初に全部読む。\n')
        case('勧めない: docs の下の 引き継ぎ.md に「最初に全部読む」', projects / 'b', False)
        write(projects / 'c' / 'CLAUDE.md', '形は共通ルールの図書館方式に従う。\n')
        case('勧めない: CLAUDE.md に「図書館方式」', projects / 'c', False)
        write(projects / 'd' / '.claude' / 'CLAUDE.md', '最初に全部読む\n')
        case('勧めない: .claude/CLAUDE.md に「最初に全部読む」', projects / 'd', False)
        write(projects / 'e' / 'Foo 引き継ぎメモ.md', '最初に全部読む\n')
        case('勧めない: 一番上の〇〇 引き継ぎメモ.md', projects / 'e', False)
        write(projects / 'f' / '資料' / '状態' / 'HANDOFF.md', '# x\n')
        case('勧めない: 資料 の下 2 段目の HANDOFF.md', projects / 'f', False)
        write(projects / 'g' / 'CLAUDE.md', '# 決まり\nビルドは gradlew で。\n')
        case('勧める: CLAUDE.md はあるが入口の言葉がない', projects / 'g', True)
        write(projects / 'h' / 'docs' / 'x' / 'y' / 'HANDOFF.md', '# x\n')
        case('勧める: 3 段より深い HANDOFF.md は入口と見ない', projects / 'h', True)
        case('勧めない: projects そのもの (作業フォルダでない)', projects, False)

        # projects の外 (案 A: git のリポジトリの一番上だけ)
        git_init(base / 'elsewhere' / 'repo')
        case('勧める: projects の外の git のリポジトリ', base / 'elsewhere' / 'repo', True)
        (base / 'elsewhere' / 'repo' / 'sub').mkdir()
        got = hint(base / 'elsewhere' / 'repo' / 'sub')
        cases.append(('git の中の深い所では、リポジトリの一番上を指す', got is not None and str(base / 'elsewhere' / 'repo') + '`' in got, repr(got)[:120]))
        (base / 'elsewhere' / 'plain').mkdir(parents=True)
        case('勧めない: projects の外で git でもない', base / 'elsewhere' / 'plain', False)
        (home / 'Desktop' / 'x').mkdir(parents=True)
        case('勧めない: デスクトップの git でないフォルダ', home / 'Desktop' / 'x', False)
        case('勧めない: ホーム', home, False)
        case('勧めない: デスクトップ', home / 'Desktop', False)
        git_init(home / 'AppData' / 'Local' / 'tool')
        case('勧めない: AppData の下の git', home / 'AppData' / 'Local' / 'tool', False)

        # 入り切り・黙らせる一覧・壊れた入力
        case('勧めない: 切ってある', projects / 'empty', False, on=False)
        cases.append(('入り切り: 3 つのエンジンとも入れてある (段階 4)', h.ON == {'Claude Code': True, 'Codex': True, 'Antigravity': True}, repr(h.ON)))
        write(skip, '# 勧めないフォルダ\n%s\n' % (projects / 'g'))
        case('勧めない: 黙らせる一覧にある', projects / 'g', False)
        case('勧める: 黙らせる一覧にないフォルダは今までどおり', projects / 'empty', True)
        case('勧めない: 無いフォルダ', base / 'nothing', False)
        cases.append(('勧めない: cwd が空', h.hint(None, 'Codex', on=True) is None and h.hint('', 'Codex', on=True) is None, ''))
        cases.append(('勧めない: 知らないエンジン名 (切ってある扱い)', h.hint(str(projects / 'empty'), 'X') is None, ''))
    finally:
        shutil.rmtree(base, ignore_errors=True)

    # 本物の作業フォルダ (読むだけ): 作った人の環境では全部に入口がある。
    # 配る形 (engines/export.py) には HANDOFF.md を入れないので、ほかの人の手元ではこの 2 件を確かめない
    if (ROOT / 'HANDOFF.md').is_file():
        real = build.projects()
        miss = [p.name for p in real if not h.has_entrance(p)]
        cases.append(('本物の作業フォルダ %d 個すべてに入口があると見る' % len(real), len(real) >= 12 and not miss, '入口なしと見た: %s' % miss))
        cases.append(('本物の Agent OS では勧めない', h.hint(str(ROOT), 'Claude Code', on=True) is None, ''))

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
