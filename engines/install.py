"""Agent OS を入れるスクリプト (ほかの人が入れられる形の段階 4。資料/設計/ほかの人が入れる.md)。

  python -X utf8 engines\\install.py           … 何をするかを見せるだけ (何も書かない)。することがあれば終わりの番号 1
  python -X utf8 engines\\install.py --write   … 書く (書き換える前のコピーは ~/.claude/backups/ に控える)
  python -X utf8 engines\\install.py --ask     … 見せてから尋ね、y なら書く (一番上の インストール.bat がこれを呼ぶ)
  --home DIR で入れる先のホームを変えられる (試験用)

すること:
  1. 前提を確かめる: Python 3.8 以上・git (無くても入れられるが、Agent OS を git で持つことを勧める)
  2. 入っているエンジンを見る: Claude Code (~/.claude)・Codex (~/.codex)・Antigravity (~/.gemini)。1 つも無ければ何もしない
  3. ~/.claude と ~/.claude/hooks を作る (Codex・Antigravity の変換スクリプトも ~/.claude/settings.json のフック一覧を読むため。変換スクリプトの記録もここ)
  4. 全体の教訓の候補 ~/.claude/lessons.md が無ければ雛形を作る (中身は人ごとなので、有れば触らない)
  5. Codex があれば ~/.codex/hooks.json で Agent OS の変換スクリプトを呼ぶ。無ければ作る。既に変換スクリプトを呼んでいれば触らない。
     ほかのフックを書いた hooks.json があれば書き換えず、足し方を見せる (その人のフックを消さないため)
  6. 同期スクリプト engines/build.py で、ルール・フック・スキル・手順書を各エンジンへ写す
     (~/.claude/settings.json のフックの欄は元のコピーで丸ごと書くので、前からあるその人のフックは入れている間は動かない。
      見つけたら知らせ、core/hooks/hooks.json へ移すよう勧める。外すと戻る)
書く前に、書く予定の物の「入れる前の中身 (無かったならその事)」を ~/.claude/backups/agent-os-install/ に控える
(最初に入れたときだけ)。engines/uninstall.py はこのバックアップで元に戻す。
"""
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build  # noqa: E402

ROOT = build.ROOT
CODEX_BRIDGE = ROOT / 'engines' / 'codex' / 'codex_bridge.py'
LESSONS_TEMPLATE = ('# 教訓の候補\n\n'
                    '> 決まりにする前の候補。書き方と扱いは ~/.claude/手順/ルールの自己進化.md。'
                    '承認されたものは決まりへ移し、ここから消す。**共通ルールが優先**。\n\n'
                    '## 候補\n')


def record_dir(home):
    return home / '.claude' / 'backups' / 'agent-os-install'


def record_before(home, dirs_created, paths):
    """入れる前の形を控える。既にバックアップがあれば何もしない (いちばん初めの形を残す)。
    manifest.json: {made_at, agent_os, dirs_created: [パス],files: [{path, backup (files/ の下の名前か null = 無かった)}]}"""
    rec = record_dir(home)
    if (rec / 'manifest.json').is_file():
        return False
    created = [Path(d) for d in dirs_created]
    for x in paths:   # 書くときに新しくできるフォルダ (無い親を、ある所までたどる)。外すときに空なら片付けてよい物
        for anc in Path(x).parents:
            if anc.exists():
                break
            created.append(anc)
    (rec / 'files').mkdir(parents=True, exist_ok=True)
    files = []
    for i, p in enumerate(dict.fromkeys(Path(x) for x in paths)):
        entry = {'path': str(p), 'backup': None}
        if p.is_file():
            entry['backup'] = '%04d_%s' % (i, p.name)
            shutil.copyfile(p, rec / 'files' / entry['backup'])
        files.append(entry)
    manifest = {'made_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'agent_os': str(ROOT),
                'dirs_created': [str(d) for d in dict.fromkeys(created)], 'files': files}
    (rec / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return True


def codex_hooks_json(root=ROOT):
    """~/.codex/hooks.json の中身。変換スクリプトを直接呼ぶ (中継は要らない)。事象と待ち時間は作った人の環境で本物で確かめた物と同じ"""
    bridge = str(root / 'engines' / 'codex' / 'codex_bridge.py').replace('\\', '/')

    def one(arg, timeout, msg, **extra):
        return [{'hooks': [dict({'type': 'command', 'command': 'python "%s" %s' % (bridge, arg),
                                 'timeout': timeout, 'statusMessage': msg}, **extra)]}]
    return {
        'description': 'Agent OS のルール・スキル・フックを Codex でも使う変換スクリプト (Agent OS の engines/install.py が書いた)',
        'hooks': {
            'SessionStart': one('sync', 30, 'Agent OS のルールとスキルをコピー中', additionalContextLimit=40000),
            'PreToolUse': one('hook', 120, 'Agent OS のフックで確認中'),
            'PostToolUse': one('hook', 120, 'Agent OS のフックで確認中'),
            'Stop': one('hook', 180, 'Agent OS のフックで確認中'),
        }}


def is_windows():
    return sys.platform == 'win32'


def python_on_path():
    """フックは `python` という名前で呼ぶ。その名前で 3.8 以上が動けば None、動かなければ理由の文
    (Windows の Store を開く替え玉・py でしか動かない形を見分けるため、実際に動かす)"""
    exe = shutil.which('python')
    if not exe:
        return '`python` という名前が見つからない'
    try:
        r = subprocess.run([exe, '-c', 'import sys; print("%d.%d" % sys.version_info[:2])'],
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        return '`python` (%s) が動かない: %r' % (exe, e)
    ver = r.stdout.strip()
    if r.returncode != 0 or not re.fullmatch(r'\d+\.\d+', ver):
        return '`python` (%s) が動かない (Store を開く替え玉かもしれない)' % exe
    if tuple(int(x) for x in ver.split('.')) < (3, 8):
        return '`python` (%s) は %s で、3.8 以上が要る' % (exe, ver)
    return None


def engines_found(home):
    return [(name, d) for name, d in [('Claude Code', home / '.claude'), ('Codex', build.codex_home_of(home)),
                                      ('Antigravity', home / '.gemini')] if d.is_dir()]


def own_hooks(home, root=ROOT):
    """~/.claude/settings.json のフックのうち、Agent OS の物でない命令の並び。
    同期スクリプトはフックの欄を元 (core/hooks/hooks.json) のコピーで丸ごと書くので、入れている間これらは動かない"""
    st = home / '.claude' / 'settings.json'
    try:
        data = json.loads(st.read_text(encoding='utf-8')) if st.is_file() else {}
    except ValueError:
        return []
    hooks = build.load_hooks(root / 'core')
    ours = {h['command'] for groups in build.claude_hooks(hooks or [], root).values() for g in groups for h in g['hooks']}
    out = []
    for groups in ((data.get('hooks') or {}) if isinstance(data, dict) else {}).values():
        for g in groups or []:
            for h in (g.get('hooks') or []) if isinstance(g, dict) else []:
                cmd = h.get('command') if isinstance(h, dict) else None
                if cmd and cmd not in ours and cmd not in out:
                    out.append(cmd)
    return out


CLAUDE_MARK = 'この共通ルールは Agent OS の写しです'


def own_rules(home):
    """コピーで丸ごと置き換わる、その人の全体のルール (コピーの印がなく中身のある物) のパス"""
    out = []
    for p, mark in ((home / '.claude' / 'CLAUDE.md', CLAUDE_MARK), (build.codex_home_of(home) / 'AGENTS.md', build.NOTE_MARK)):
        if p.is_file():
            t = p.read_text(encoding='utf-8', errors='replace')
            if t.strip() and mark not in t:
                out.append(p)
    return out


def stale_files(root=ROOT):
    """新しい版を上書きで展開したときに残った、前の版の配る物 (root/.agent-os-removed の一覧にあって、まだある物)"""
    lst = root / '.agent-os-removed'
    if not lst.is_file():
        return []
    rels = [l.strip() for l in lst.read_text(encoding='utf-8').splitlines() if l.strip()]
    return [root / r for r in rels if '..' not in Path(r).parts and (root / r).is_file()]


def remove_stale(home, root, files):
    """バックアップを ~/.claude/backups/agent-os-old/<時刻>/ に取ってから消し、空になったフォルダも片付ける"""
    bk = home / '.claude' / 'backups' / 'agent-os-old' / time.strftime('%Y%m%d_%H%M%S')
    for f in files:
        rel = f.relative_to(root)
        (bk / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, bk / rel)
        f.unlink()
        for d in f.parents:
            if d == root or root not in d.parents:
                break
            try:
                d.rmdir()   # 空のときだけ消える
            except OSError:
                break


def steps(home, root=ROOT):
    """[(説明, する関数 か None (することなし・知らせるだけ))]"""
    out = []
    stale = stale_files(root)
    if stale:
        out.append(('前の版の残りのファイル %d 個を消す (今の版にはない物。バックアップは ~/.claude/backups/agent-os-old/): %s'
                    % (len(stale), ' / '.join(str(f.relative_to(root)) for f in stale)),
                    lambda: remove_stale(home, root, stale)))
    for p in own_rules(home):
        out.append(('%s はその人のルールで、入れている間は Agent OS の共通ルールのコピーに替わるので効かない (外すと戻る)。'
                    '続けて使うなら中身を %s に移す' % (p, root / 'core' / 'rules' / 'personal.md'), None))
    own = own_hooks(home, root)
    if own:
        out.append(('%s に Agent OS のでないフックが %d 個ある (%s)。入れている間、フックの欄は Agent OS のコピーになるので'
                    'これらは動かない (外すと戻る)。続けて使うなら %s に足す'
                    % (home / '.claude' / 'settings.json', len(own), ' / '.join(own),
                       root / 'core' / 'hooks' / 'hooks.json'), None))
    claude = home / '.claude'
    for d in (claude, claude / 'hooks'):
        if not d.is_dir():
            out.append(('%s を作る' % d, lambda d=d: d.mkdir(parents=True, exist_ok=True)))
    lessons = claude / 'lessons.md'
    if not lessons.is_file():
        out.append(('全体の教訓の候補の雛形 %s を作る' % lessons,
                    lambda: lessons.write_bytes(LESSONS_TEMPLATE.encode('utf-8'))))   # 改行を LF にそろえる (外すときに比べるため)
    codex = build.codex_home_of(home)
    if codex.is_dir():
        hj = codex / 'hooks.json'
        text = hj.read_text(encoding='utf-8', errors='replace') if hj.is_file() else None
        if text is None:
            body = json.dumps(codex_hooks_json(root), ensure_ascii=False, indent=2) + '\n'
            out.append(('%s を作り、Agent OS の変換スクリプトを呼ぶ (次に Codex を開くと、フックの信頼を求められるので承認する)' % hj,
                        lambda: hj.write_text(body, encoding='utf-8')))
        elif 'codex_bridge.py' not in text:
            out.append(('%s に別のフックがあるので書き換えない。SessionStart に `python "%s" sync`、'
                        'PreToolUse・PostToolUse・Stop に `python "%s" hook` を手で足す'
                        % (hj, str(CODEX_BRIDGE).replace('\\', '/'), str(CODEX_BRIDGE).replace('\\', '/')), None))
    return out


def copy_plan(home, projects_root=None):
    """同期スクリプトで書く物 [(名前, パス)]。~/.claude をまだ作っていないときは、作った後の形で数える"""
    return [(n, p) for n, p, o, w in build.plan(home, kinds=build.ALL_KINDS, projects_root=projects_root, agy=True) if o != w]


def main(argv=None, home=None, projects_root=None):
    argv = sys.argv[1:] if argv is None else argv
    if '--ask' in argv:
        return build.ask_then_write(main, argv, home=home, projects_root=projects_root)
    do_write = '--write' in argv
    if '--home' in argv:
        home = Path(argv[argv.index('--home') + 1])
    home = home or Path.home()
    print('Agent OS: %s' % ROOT)
    print('入れる先のホーム: %s' % home)

    if not is_windows():
        print('Agent OS は今は Windows 専用です (パス・.bat・フックの呼び方が Windows の形)。この PC には入れません。')
        return 2
    if sys.version_info < (3, 8):
        print('Python 3.8 以上が必要です (今は %d.%d)。' % sys.version_info[:2])
        return 2
    why = python_on_path()
    if why:
        print('フックは `python` という名前で Python を呼びますが、%s。このままではフックが動かないので入れません。'
              'Python を入れ直し、入れる画面で「Add python.exe to PATH」にチェックを入れてから、もう一度動かしてください。' % why)
        return 2
    if not shutil.which('git'):
        print('注意: git が見つかりません。入れることはできますが、Agent OS を git で持つことを勧めます。')

    found = engines_found(home)
    if not found:
        print('Claude Code・Codex・Antigravity のどれも見つかりません (~/.claude・~/.codex・~/.gemini)。先にエンジンを入れてください。')
        return 2
    print('見つかったエンジン: %s' % '・'.join(n for n, d in found))
    if not (ROOT / 'core' / 'rules' / 'personal.md').is_file():
        print('自分だけのルールは core/rules/personal.md に書けます (無くても動きます)。')
    print('作業フォルダの並ぶ場所: %s (ルールのある作業フォルダには .agents/ のコピーを作ります)'
          % (projects_root or build.PROJECTS_ROOT))

    todo = steps(home)
    if do_write:
        # フォルダを作ってから、同期スクリプトが書く物も含めて入れる前の形を控え、それから書く
        dirs = [d for d in (home / '.claude', home / '.claude' / 'hooks') if not d.is_dir()]
        for d in dirs:
            d.mkdir(parents=True, exist_ok=True)
            print('した: %s を作る' % d)
        paths = [home / '.claude' / 'lessons.md', build.codex_home_of(home) / 'hooks.json']
        paths += [p for n, p in copy_plan(home, projects_root)]
        if record_before(home, dirs, paths):
            print('入れる前の形を %s に控えました (engines/uninstall.py で戻せます)。' % record_dir(home))
        todo = steps(home)
        for desc, fn in todo:
            if fn:
                fn()
                print('した: ' + desc)
            else:
                print('知らせ: ' + desc)
        code = build.main(['--write', '--all'], home=home, backups=home / '.claude' / 'backups',
                          projects_root=projects_root)
        print('入れ終わりました。各エンジンで新しい会話を開くと、ルール・フック・スキルが効きます。' if code == 0
              else '同期スクリプトが終わりの番号 %d を返しました。上の表示を見てください。' % code)
        return code

    copies = copy_plan(home, projects_root)
    for desc, fn in todo:
        print(('する: ' if fn else '知らせ: ') + desc)
    for n, p in copies:
        print('写す: %s (%s)' % (p, n))
    if not (home / '.claude').is_dir():
        print('写す: ~/.claude を作った後に、Claude Code のルール・フック・手順書のコピーも書く')
    if not any(fn for _, fn in todo) and not copies:
        print('もう入っています。することはありません。')
        return 0
    print('書くときは --write を付けてください。')
    return 1


if __name__ == '__main__':
    sys.exit(main())
