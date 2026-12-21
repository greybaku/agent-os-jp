"""会話の始めに、作業フォルダに引き継ぎの入口 (図書館方式) がなければ、作るか勧める文を返す。
3 つの変換スクリプト (Claude Code の on_core_edit.py start・Codex の codex_bridge.py sync・Antigravity の agy_bridge.py session_start) から呼ぶ。
会話の始めに毎回動くので、速く・失敗しても黙る (勧めないだけ)。作るのはユーザーが頼んでから handoff-setup で。
設計: 資料/設計/入口のないフォルダで勧める.md (どのフォルダで勧めるかは案 A)。
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build  # noqa: E402  (作業フォルダの並ぶ場所)

# 入り切り (エンジンごと)。本物で確かめたエンジンから入れる (進め方の約束: 本物で確かめる前の機能は既定で切る)
ON = {'Claude Code': True, 'Codex': True, 'Antigravity': True}
SKIP_FILE = HERE / 'handoff_hint_skip.txt'   # 勧めないフォルダ (1 行 1 フォルダ。ユーザーが「要らない」と言った物)
WORDS = ('図書館方式', '最初に全部読む')
MAX_READ = 20000   # 入口の候補は頭だけ読む (大きいファイルで遅くならないように)


def _key(p):
    return os.path.normcase(os.path.abspath(str(p)))


def _says_entrance(p):
    try:
        with open(p, encoding='utf-8', errors='replace') as f:
            head = f.read(MAX_READ)
    except OSError:
        return False
    return any(w in head for w in WORDS)


def has_entrance(folder):
    """handoff-setup の手順 1 と同じ見分け: HANDOFF.md、または「図書館方式」か「最初に全部読む」と書いた
    CLAUDE.md・.claude/CLAUDE.md・*引き継ぎ*.md が、一番上か docs/・資料/ の下 (2 段まで) にあれば、ある"""
    folder = Path(folder)
    dirs = [folder]
    for sub in ('docs', '資料'):
        d = folder / sub
        if d.is_dir():
            dirs.append(d)
            try:
                dirs += [c for c in d.iterdir() if c.is_dir()]
            except OSError:
                pass
    for d in dirs:
        if (d / 'HANDOFF.md').is_file():
            return True
        names = [d / 'CLAUDE.md', d / '.claude' / 'CLAUDE.md']
        try:
            names += [c for c in d.iterdir() if c.is_file() and c.suffix.lower() == '.md' and '引き継ぎ' in c.name]
        except OSError:
            pass
        if any(p.is_file() and _says_entrance(p) for p in names):
            return True
    return False


def _excluded(p, home):
    """作業フォルダでない場所: ホーム・デスクトップ・ドライブの一番上・AppData の下"""
    k = _key(p)
    if k in (_key(home), _key(Path(home) / 'Desktop')) or Path(k).parent == Path(k):
        return True
    appdata = _key(Path(home) / 'AppData')
    return k == appdata or k.startswith(appdata + os.sep)


def target(cwd, home=None, projects_root=None):
    """勧めるかを見るフォルダ (案 A)。projects/ の下ならその作業フォルダ、それ以外は git のリポジトリの一番上。どれでもなければ None"""
    home = Path(home or Path.home())
    projects_root = Path(projects_root or build.PROJECTS_ROOT)
    p = Path(cwd).resolve()
    if not p.is_dir():
        return None
    pr = projects_root.resolve()
    try:
        rel = p.relative_to(pr)
    except ValueError:
        rel = None
    if rel is not None and rel.parts:
        return pr / rel.parts[0]
    for d in [p] + list(p.parents):
        if _excluded(d, home):
            return None
        if (d / '.git').exists():
            return d
    return None


def skipped(folder, skip_file=None):
    try:
        lines = Path(skip_file or SKIP_FILE).read_text(encoding='utf-8').splitlines()
    except OSError:
        return False
    k = _key(folder)
    return any(_key(s.strip()) == k for s in lines if s.strip() and not s.lstrip().startswith('#'))


def text(folder, skip_file=None):
    return ('Agent OS より: この作業フォルダ `%s` には引き継ぎの入口 (図書館方式の HANDOFF.md など) がありません。'
            'ユーザーの最初の頼みを終えて返す最後の返事 (最終の答え) の終わりに、1 回だけ「このフォルダに引き継ぎの形を作りますか？ (スキル handoff-setup。前のファイルは書き換えません)」と尋ねてください。'
            'ツールを使う前後の経過報告には書かないでください (画面でたたまれて見えないことがあるため)。'
            'ユーザーが頼むまで作らないでください。ユーザーが「このフォルダは要らない」と言ったら、`%s` の終わりに `%s` を 1 行足してください (次からは勧めません)。'
            % (folder, skip_file or SKIP_FILE, folder))


def hint(cwd, engine, home=None, projects_root=None, skip_file=None, on=None):
    """勧めの文。勧めないときは None。何が起きても例外を出さない"""
    try:
        if not (ON.get(engine) if on is None else on) or not cwd:
            return None
        folder = target(cwd, home, projects_root)
        if folder is None or skipped(folder, skip_file) or has_entrance(folder):
            return None
        return text(folder, skip_file)
    except Exception:  # noqa: BLE001
        return None
