"""Agent OS の同期スクリプト (段階 2: 全体のルール、段階 3: 全体のフック・スキル)。

元 (core/) から、各エンジンが読む形のコピーを作る。
  core/rules/global.md  → ~/.claude/CLAUDE.md・~/.codex/AGENTS.md・~/.gemini/config/rules/agent-os.md (頭に「コピーなので直さない」)
  (+ core/rules/personal.md があれば後ろにつなぐ。誰にでも効くルールと、この人だけのルールを分けておくため)
  core/hooks/hooks.json → ~/.claude/settings.json の "hooks" 欄だけ (ほかの設定は触らない)
                          ~/.gemini/config/hooks.json (Antigravity の変換スクリプト engines/antigravity/agy_bridge.py を呼ぶ形)
                          Codex は ~/.codex/hooks.json → 変換スクリプト → ~/.claude/settings.json を読むので、コピーは要らない
  core/skills/<名前>/    → ~/.claude/skills/・~/.codex/skills/・~/.gemini/config/skills/ (SKILL.md に断り書き。元から消えたコピーは消す)
  core/手順/             → ~/.claude/手順/ (共通ルールが指す手順書。中身はそのまま)
  python -X utf8 engines/build.py           … 違いだけを見せる (書かない)。違いがあれば終わりの番号 1
  python -X utf8 engines/build.py --write   … 違うコピーだけを書く。書き換える・消す前のコピーを ~/.claude/backups/ にバックアップする
エンジンの置き場所がない物 (Antigravity を入れていないときの ~/.gemini など) は作らずに飛ばす。
Antigravity の置き場所と形は、入れた版に付く説明書 (~/.gemini/antigravity/builtin/skills/agy-customizations/) による。
AGY_AUTO が False の間は、Antigravity の分を手で動かしたときだけ扱い、変換スクリプト・すぐ写すフックが呼ぶ plan() の既定では写さない
(2026-12-10 本物で確かめて True にした。新しく確かめていない形を足すときは False に戻す)。
"""
import difflib
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # Agent OS
CORE = ROOT / 'core'
SOURCE = CORE / 'rules' / 'global.md'
HOME = Path.home()
BACKUPS = HOME / '.claude' / 'backups'
NOTE_MARK = '<!-- codex_bridge の写し -->'   # Codex の変換スクリプトが前から使う印 (コピーを見分ける。今ある PC の見分けに使うため、この文字は変えない)
AGY_BRIDGE = ROOT / 'engines' / 'antigravity' / 'agy_bridge.py'
AGY_AUTO = True   # Antigravity の分を自動のコピー (変換スクリプト・すぐ写すフック) でも書くか (2026-12-10 本物で確かめた)
AGY_RULE_FRONT = '---\ntrigger: always_on\n---\n'   # Antigravity の rules/*.md の頭 (いつも読ませる)
AGY_SESSION_START = True   # Antigravity の SessionStart (会話の始めに写す) を登録するか。本物で確かめていない形を足すときは False に戻す

CLAUDE_HEADER = (
    '> **この共通ルールは Agent OS の写しです。** 元は `%s` です。'
    '直すときは元を直してから `python -X utf8 "%s" --write` で写してください (このコピーを直接直さない)。\n\n'
    % (SOURCE, ROOT / 'engines' / 'build.py'))

AGENTS_HEADER = NOTE_MARK + '''
# Codex・Antigravity で読むときの断り書き (Agent OS の同期スクリプトが自動で付けた。このコピーは直さない)

- 下のルールは Agent OS の共通ルールのコピーです。元は `%s` で、直すときは元を直します。
- 各作業フォルダのルールは、そのフォルダの `CLAUDE.md` か `.claude/CLAUDE.md` です (Codex は自動で読みます)。
- ルールに出てくる Claude Code だけのツール (wrap_up・update_plan の欄・SendUserFile・Skill・ToolSearch・scratchpad など) がないときは、同じ目的を文や手元のファイルで果たしてください。
- スキルは `.agents/skills/` にあるコピーです (元は `.claude/skills/`。直すときは元を直します)。
- Claude Code のフックは、このエンジンのフックから同じ物が動きます。止められたら、ルールもフックも弱めず、やり方を直してください。

''' % SOURCE

SKILL_NOTE = NOTE_MARK + '\n> この SKILL.md はコピーです (Agent OS の同期スクリプトか codex_bridge.py が作る)。直すときは元を直してください。\n\n'
# 作業フォルダのスキルのコピーの断り書き (印の NOTE_MARK だけは、前から付けていた文字のまま)
PROJECT_SKILL_NOTE = NOTE_MARK + '\n> この SKILL.md は `.claude/skills/` のコピーです (codex_bridge.py が作る)。直すときは元を直してください。\n\n'
def find_projects_root(root=ROOT):
    """作業フォルダの並ぶ場所: Agent OS の隣に projects があればそこ (新しい形 Desktop/Agents/projects)、
    なければ Agent OS と同じ段 (前の形 Desktop/Claude Code)。資料/設計/フォルダの整理.md"""
    new = root.parent / 'projects'
    return new if new.is_dir() else root.parent


PROJECTS_ROOT = find_projects_root()   # 作業フォルダの並ぶ場所

PROJECT_AGENTS_HEADER = NOTE_MARK + '''
# Antigravity で読むときの断り書き (Agent OS の同期スクリプトが自動で付けた。このコピーは直さない)

- 下はこの作業フォルダのルール `%s` のコピーです。直すときは元を直します (Claude Code・Codex は元を読みます)。
- 全体のルールは `~/.gemini/config/rules/agent-os.md` (Agent OS の共通ルールのコピー) です。

'''

# エンジンに寄らない事象・ツールの名前 → 各エンジンの名前
CLAUDE_EVENTS = {'session_start': 'SessionStart', 'pre_tool': 'PreToolUse', 'post_tool': 'PostToolUse', 'stop': 'Stop'}
CLAUDE_TOOLS = {'shell': ['Bash', 'PowerShell'], 'edit': ['Edit', 'MultiEdit', 'NotebookEdit'], 'write': ['Write'], 'read': ['Read', 'Grep'],
                'web': ['WebFetch', 'WebSearch', 'mcp__.*']}


# ---------------------------------------------------------------- ルール

def render(header, body, front=''):
    """(front +) 頭の文 + 元の中身。改行は元に合わせる (元が CRLF なら頭も CRLF)"""
    header = front + header
    if '\r\n' in body:
        header = header.replace('\r\n', '\n').replace('\n', '\r\n')
    return header + body


def read_text(path):
    with open(path, encoding='utf-8', newline='') as f:
        return f.read()


def codex_home_of(home):
    return Path(os.environ.get('CODEX_HOME') or (home / '.codex')) if home == HOME else home / '.codex'


def rule_body(source):
    """全体のルールの中身: global.md の後ろに、同じ所の personal.md (あれば) を 1 行空けてつなぐ。
    personal.md の改行は global.md に合わせる (コピーの中で CRLF と LF が混ざらないように)"""
    body = read_text(source)
    personal = source.with_name('personal.md')
    if personal.is_file():
        nl = '\r\n' if '\r\n' in body else '\n'
        extra = read_text(personal).replace('\r\n', '\n').strip('\n').replace('\n', nl)
        if extra:
            body = body.rstrip('\r\n') + nl + nl + extra
    return body


def rule_items(home, source, agy=True):
    """全体のルール。Antigravity は ~/.gemini/config/ の下の rules/*.md を、頭に trigger: always_on を付けて読む
    (~/.gemini/AGENTS.md は読む場所として説明書にない)"""
    body = rule_body(source)
    for name, path, header, base, front in [
            ('Claude Code', home / '.claude' / 'CLAUDE.md', CLAUDE_HEADER, home / '.claude', ''),
            ('Codex', codex_home_of(home) / 'AGENTS.md', AGENTS_HEADER, codex_home_of(home), ''),
            ('Antigravity', home / '.gemini' / 'config' / 'rules' / 'agent-os.md', AGENTS_HEADER, home / '.gemini', AGY_RULE_FRONT)]:
        if base.is_dir() and (agy or name != 'Antigravity'):
            yield name, path, render(header, body, front).encode('utf-8')


# ---------------------------------------------------------------- フック

def load_hooks(core=CORE):
    p = core / 'hooks' / 'hooks.json'
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding='utf-8')).get('hooks') or []


def fill(command, root=ROOT):
    return command.replace('{AGENT_OS}', str(root).replace('\\', '/'))


def claude_hooks(hooks, root=ROOT):
    """settings.json の "hooks" 欄。事象の並びは元に出てきた順、1 つのフックを 1 つの組にする"""
    out = {}
    for h in hooks:
        ev = CLAUDE_EVENTS[h['event']]
        group = {}
        if h['event'] in ('pre_tool', 'post_tool'):
            tools = h.get('tools', '*')
            group['matcher'] = '*' if tools == '*' else '|'.join(n for t in tools for n in CLAUDE_TOOLS[t])
        handler = {'type': 'command', 'command': fill(h['command'], root), 'timeout': h.get('timeout', 60)}
        if h.get('statusMessage'):
            handler['statusMessage'] = h['statusMessage']
        group['hooks'] = [handler]
        out.setdefault(ev, []).append(group)
    return out


def antigravity_hooks(hooks, root=ROOT):
    """~/.gemini/config/hooks.json。事象ごとに Antigravity の変換スクリプトを 1 つ登録し、どのフックを動かすかは変換スクリプトが決める。
    形は説明書 (agy-customizations/docs/hooks.md): PreToolUse・PostToolUse は matcher + hooks の入れ子、
    ほかの事象 (Stop・SessionStart) は処理を直接並べる。本物ではまだ確かめていない"""
    cmd = 'python -X utf8 "%s"' % str(AGY_BRIDGE if root == ROOT else root / 'engines' / 'antigravity' / 'agy_bridge.py').replace('\\', '/')
    events = []
    for h in hooks:
        ev = CLAUDE_EVENTS[h['event']]   # Antigravity の事象の名前は Claude Code と同じ
        if ev == 'SessionStart' and not AGY_SESSION_START:
            continue
        if ev not in events:
            events.append(ev)
    body = {}
    for ev in events:
        handler = {'type': 'command', 'command': cmd, 'timeout': 120}
        body[ev] = [{'matcher': '*', 'hooks': [handler]}] if ev in ('PreToolUse', 'PostToolUse') else [handler]
    return {'agent-os': body}


def hook_items(home, core, agy=True):
    hooks = load_hooks(core)
    if hooks is None:
        return
    settings = home / '.claude' / 'settings.json'
    if settings.parent.is_dir():
        try:
            data = json.loads(settings.read_text(encoding='utf-8')) if settings.is_file() else {}
        except ValueError:
            data = None   # 壊れた settings.json は書き換えない
        if data is not None:
            data['hooks'] = claude_hooks(hooks)
            yield 'Claude Code のフック', settings, (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    if agy and (home / '.gemini').is_dir():
        yield ('Antigravity のフック', home / '.gemini' / 'config' / 'hooks.json',
               (json.dumps(antigravity_hooks(hooks), ensure_ascii=False, indent=2) + '\n').encode('utf-8'))


# ---------------------------------------------------------------- スキル

def skill_copy_text(src_text, note=SKILL_NOTE):
    """SKILL.md のコピー: 頭の --- の書き出し (name・description) の後に断り書きを入れる"""
    m = re.match(r'(---\r?\n.*?\r?\n---\r?\n)', src_text, flags=re.S)
    if m:
        return m.group(1) + '\n' + note + src_text[m.end():].lstrip('\r\n')
    return note + src_text


SKIPPED = []   # 写す先にコピーでない物があって触らなかったスキルのフォルダ (手で動かしたときに知らせる)


def not_a_copy(dd):
    """dd (写す先のスキルのフォルダ) に、コピーの印のない物がある: 印のない SKILL.md か、SKILL.md の無い中身"""
    sk = dd / 'SKILL.md'
    if sk.is_file():
        return NOTE_MARK not in sk.read_text(encoding='utf-8', errors='replace')
    return dd.is_dir() and any(dd.iterdir())


def copy_skills(engine, src_root, dst_root, note):
    """src_root/<名前>/ の各スキルを dst_root/<名前>/ へ写す項目と、元から消えたコピー (印のある物だけ) を消す項目。
    写す先に同じ名前の、コピーでない物 (その人が自分で置いた物) があれば、そのスキルは触らない"""
    skills = sorted(d for d in src_root.iterdir() if (d / 'SKILL.md').is_file()) if src_root.is_dir() else []
    names = {d.name for d in skills}
    for sd in skills:
        if not_a_copy(dst_root / sd.name):
            if dst_root / sd.name not in SKIPPED:
                SKIPPED.append(dst_root / sd.name)
            continue
        for f in sorted(sd.rglob('*')):
            if not f.is_file() or '__pycache__' in f.parts:
                continue
            rel = f.relative_to(sd)
            new = skill_copy_text(read_text(f), note).encode('utf-8') if rel.as_posix() == 'SKILL.md' else f.read_bytes()
            yield '%s のスキル %s' % (engine, sd.name), dst_root / sd.name / rel, new
    if dst_root.is_dir():
        for dd in sorted(dst_root.iterdir()):
            sk = dd / 'SKILL.md'
            if dd.is_dir() and dd.name not in names and sk.is_file() and NOTE_MARK in sk.read_text(encoding='utf-8', errors='replace'):
                for f in sorted(dd.rglob('*')):
                    if f.is_file():
                        yield '%s のスキル %s (元にない)' % (engine, dd.name), f, None


def skill_roots(home):
    """(名前, スキルの置き場所, エンジンの置き場所)。3 つとも本物の新しい会話で読まれるのを確かめた (2026-12-10)"""
    return [('Claude Code', home / '.claude' / 'skills', home / '.claude'),
            ('Codex', codex_home_of(home) / 'skills', codex_home_of(home)),
            ('Antigravity', home / '.gemini' / 'config' / 'skills', home / '.gemini')]


def skill_items(home, core, agy=True):
    for engine, root, base in skill_roots(home):
        if base.is_dir() and (agy or engine != 'Antigravity'):
            yield from copy_skills(engine, core / 'skills', root, SKILL_NOTE)


# ---------------------------------------------------------------- 作業フォルダ (段階 4。元は各作業フォルダに置いたまま)

def projects(projects_root=PROJECTS_ROOT):
    """作業フォルダの一覧 (Agent OS 自身と、. で始まる物は除く)"""
    if not projects_root.is_dir():
        return []
    return sorted(d for d in projects_root.iterdir()
                  if d.is_dir() and not d.name.startswith('.') and d.resolve() != ROOT.resolve())


def project_rules_source(proj):
    """作業フォルダのルールの元: 一番上の CLAUDE.md、なければ .claude/CLAUDE.md、どちらもなければ None"""
    for p in (proj / 'CLAUDE.md', proj / '.claude' / 'CLAUDE.md'):
        if p.is_file():
            return p
    return None


def project_items(home, projects_root, agy=True):
    """各作業フォルダについて:
    - スキル .claude/skills/ → .agents/skills/ (Codex と Antigravity が読む。git に入れないコピー)
    - ルール → .agents/rules/agent-os.md (Antigravity だけが読む場所。頭に trigger: always_on。~/.gemini があるときだけ。
      一番上に AGENTS.md がある (Antigravity が直接読む)・コピーでない (印がない) 物がある フォルダは触らない)"""
    gemini = agy and (home / '.gemini').is_dir()
    for proj in projects(projects_root):
        yield from copy_skills(proj.name, proj / '.claude' / 'skills', proj / '.agents' / 'skills', PROJECT_SKILL_NOTE)
        if not gemini:
            continue
        src = project_rules_source(proj)
        dst = proj / '.agents' / 'rules' / 'agent-os.md'
        if src is None or (proj / 'AGENTS.md').is_file():
            continue
        if dst.is_file() and NOTE_MARK not in dst.read_text(encoding='utf-8', errors='replace'):
            continue
        rel = src.relative_to(proj).as_posix()
        yield '%s のルール (Antigravity)' % proj.name, dst, render(PROJECT_AGENTS_HEADER % rel, read_text(src), AGY_RULE_FRONT).encode('utf-8')


# ---------------------------------------------------------------- まとめ

# 変換スクリプト (Codex の会話の始めと終わり) とすぐ写すフックが、ふだん写す物 (2026-12-09 段階 3 の承認でフック・スキルも足した)
PROCEDURE_LEDGER = '.agent-os-written.json'   # 同期スクリプトが ~/.claude/手順/ に書いた中身の指紋 (印を付けられない手順書の見分け用)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def procedure_ledger(home):
    p = home / '.claude' / '手順' / PROCEDURE_LEDGER
    try:
        return json.loads(p.read_text(encoding='utf-8')) if p.is_file() else {}
    except ValueError:
        return {}


def procedure_items(home, core):
    """手順書 (core/手順/ の下) → ~/.claude/手順/。共通ルールがこのパスを指し、Codex・Antigravity もここを読むので
    Claude Code の置き場所 1 か所だけに写す。中身はそのまま (共通ルールのコピーと違い頭の文は付けない)。元にない物は消さない。
    写す先に、元とも同期スクリプトが書いた中身 (記録の指紋) とも違う物があれば、その人の物なので触らない"""
    src = core / '手順'
    if not (src.is_dir() and (home / '.claude').is_dir()):
        return
    dst_root = home / '.claude' / '手順'
    known = procedure_ledger(home)
    ledger = {}
    for f in sorted(src.rglob('*')):
        if f.is_file():
            rel = f.relative_to(src).as_posix()
            dst, new = dst_root / rel, f.read_bytes()
            if dst.is_file():
                cur = dst.read_bytes()
                if cur != new and sha(cur) != known.get(rel):
                    if dst not in SKIPPED:
                        SKIPPED.append(dst)
                    continue
            ledger[rel] = sha(new)
            yield '手順書 %s' % f.name, dst, new
    if ledger:
        yield '手順書の記録', dst_root / PROCEDURE_LEDGER, (json.dumps(ledger, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


ALL_KINDS = ('rules', 'hooks', 'skills', 'projects', 'procedures')
AUTO_KINDS = ALL_KINDS


def plan(home=HOME, source=SOURCE, core=None, kinds=None, projects_root=None, agy=None):
    """[(名前, パス, 今の中身 (bytes か None), 新しい中身 (bytes。None は消す))]。置き場所のないエンジンは入れない。
    agy: Antigravity の分を入れるか。既定 (None) は AGY_AUTO (変換スクリプト・すぐ写すフックはこの既定で呼ぶ)"""
    core = core or source.parent.parent
    kinds = AUTO_KINDS if kinds is None else kinds
    agy = AGY_AUTO if agy is None else agy
    items = []
    if 'projects' in kinds:
        items += list(project_items(home, projects_root or PROJECTS_ROOT, agy))
    if 'rules' in kinds:
        items += list(rule_items(home, source, agy))
    if 'hooks' in kinds:
        items += list(hook_items(home, core, agy))
    if 'skills' in kinds:
        items += list(skill_items(home, core, agy))
    if 'procedures' in kinds:
        items += list(procedure_items(home, core))
    out = []
    for name, path, new in items:
        old = path.read_bytes() if path.is_file() else None
        out.append((name, path, old, new))
    return out


def show_diff(name, path, old, new):
    def lines(b):
        return (b or b'').decode('utf-8', 'replace').replace('\r\n', '\n').splitlines(keepends=True)
    d = list(difflib.unified_diff(lines(old), lines(new), '今の ' + str(path), '新しい ' + str(path), n=1))
    if not d and old != new:
        d = ['(文字は同じで、改行の形だけが違う)\n']
    sys.stdout.write('=== %s: %s%s\n' % (name, path, ' (消す)' if new is None else ''))
    sys.stdout.writelines(d)
    sys.stdout.write('\n')


def write(path, new, backups=BACKUPS):
    """new が None なら消す。書き換える・消す前のコピーをバックアップする"""
    path = Path(path)
    if isinstance(new, str):
        new = new.encode('utf-8')
    if path.is_file():
        backups.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime('%Y%m%d_%H%M%S')
        tag = path.parent.name.lstrip('.')   # claude / codex / gemini / config / スキルの名前
        (backups / ('%s_%s.%s' % (tag, path.name, stamp))).write_bytes(path.read_bytes())
    if new is None:
        if path.is_file():
            path.unlink()
        try:
            path.parent.rmdir()   # 空になったスキルのフォルダを消す (空でなければそのまま)
        except OSError:
            pass
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(new)


def ask_then_write(main, argv, ask=input, **kw):
    """--ask: 見るだけで動かし、することがあれば (終わりの番号 1) 尋ねて、はいなら --write で動かす (ダブルクリックの .bat 用)"""
    argv = [a for a in argv if a != '--ask']
    code = main(argv, **kw)
    if code != 1:
        return code
    try:
        ans = ask('\n上のとおりに書きますか？ はいなら y と打って Enter (それ以外は書かずに終わる): ')
    except EOFError:
        ans = ''
    if ans.replace('﻿', '').strip().lower() not in ('y', 'yes', 'はい'):   # 流し込みの頭の BOM は除く
        print('書かずに終わりました。')
        return 1
    print()
    return main(argv + ['--write'], **kw)


def sync_auto(backups=BACKUPS, **kw):
    """自動のコピー (すぐ写すフック・会話の始め) で、違うコピーだけを書く。書いた [(名前, パス)] を返す。kw は plan() へ"""
    written = []
    for name, path, old, new in plan(**kw):
        if old != new:
            write(path, new, backups)
            written.append((name, path))
    return written


def rule_copy_paths(engine, home=HOME, cwd=None):
    """そのエンジンが会話の始めに読むルールのコピー。Claude Code は作業フォルダの CLAUDE.md を元のまま読むので全体のコピーだけ"""
    paths = {'Claude Code': [home / '.claude' / 'CLAUDE.md'],
             'Codex': [codex_home_of(home) / 'AGENTS.md'],
             'Antigravity': [home / '.gemini' / 'config' / 'rules' / 'agent-os.md']}[engine]
    if engine == 'Antigravity' and cwd:
        here = Path(cwd)
        paths += [d / '.agents' / 'rules' / 'agent-os.md' for d in [here] + list(here.parents)]
    return paths


START_NOTICE = (
    '# Agent OS: 会話の始めにルールのコピーを新しくした\n\n'
    'ルールの元がコピーの外 (メモ帳など) で直されていたため、この会話の始めに同期スクリプトが下のコピーを書き換えた。'
    'この会話の始めに読み込まれたルールは古いかもしれない。最初の作業の前に下のファイルを読み直し、新しい方に従うこと。\n\n')


def start_notice(written, engine, home=HOME, cwd=None):
    """written (書いたパスの並び) に、そのエンジンが読むルールのコピーがあれば、読み直しを頼む文。なければ None"""
    def key(p):
        return os.path.normcase(os.path.abspath(str(p)))
    done = {key(p) for p in written}
    hits = [p for p in rule_copy_paths(engine, home, cwd) if key(p) in done]
    if not hits:
        return None
    return START_NOTICE + ''.join('- `%s`\n' % p for p in hits)


def main(argv=None, home=HOME, source=SOURCE, backups=BACKUPS, core=None, projects_root=None):
    argv = sys.argv[1:] if argv is None else argv
    do_write = '--write' in argv
    kinds = ALL_KINDS if '--all' in argv else AUTO_KINDS
    # 手で動かしたときは Antigravity の分も扱う (見る・書くを人が決めるため)
    SKIPPED.clear()
    changed = [(n, p, o, w) for n, p, o, w in plan(home, source, core, kinds, projects_root, agy=True) if o != w]
    for d in SKIPPED:
        print('触らない: %s (同じ名前の、コピーでない物がある。写したいなら、その物を別の名前にするか消す)' % d)
    if not changed:
        print('コピーはすべて元と同じです。')
        return 0
    for n, p, o, w in changed:
        if do_write:
            write(p, w, backups)
            print('%s: %s (%s)' % ('消した' if w is None else '書いた', p, n))
        else:
            show_diff(n, p, o, w)
    if not do_write:
        print('違うコピー %d 個 (書くときは --write)' % len(changed))
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
