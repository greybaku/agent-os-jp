"""Claude Code の PostToolUse (Edit・Write・MultiEdit) で、Agent OS の core/ の下が直されたら、すぐ同期スクリプトを動かす (段階 2)。

Codex は会話の始めに AGENTS.md を読み、そのあとで変換スクリプトの sync がコピーを新しくするため、元を直した直後の 1 回目の会話が古いコピーで始まっていた。
元を直したその場で写せば、次の会話の前にコピーが新しくなる。Codex の apply_patch でも、変換スクリプトがこのフックを Edit として動かす。
段階 4 から、作業フォルダ (PROJECTS_ROOT の下) のルール (CLAUDE.md・.claude/CLAUDE.md) とスキル (.claude/skills/) を直したときも写す。
それ以外の編集では何もしないで終わる。失敗してもツールを止めない (記録だけ残す)。
`on_core_edit.py start` は Claude Code の SessionStart から呼ぶ: メモ帳などフックの外で元を直したときも、会話の始めに写す。
全体のルールのコピーを書き換えたときは、読み直しを頼む文 (additionalContext) を返す。
"""
import json
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent   # Agent OS
CORE = ROOT / 'core'
LOG = Path.home() / '.claude' / 'hooks' / 'codex_bridge.log'


def read_stdin(wait=5.0):
    box = []

    def reader():
        try:
            box.append(sys.stdin.buffer.read())
        except OSError:
            box.append(b'')

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    t.join(wait)
    if not box or not box[0].strip():
        return {}
    return json.loads(box[0].decode('utf-8', 'replace'))


# 作業フォルダの並ぶ場所: 隣に projects があればそこ (新しい形)、なければ Agent OS と同じ段 (前の形)。
# build.find_projects_root と同じ決め方 (フックのたびに同期スクリプトを読み込まないよう、ここにも書く)
PROJECTS_ROOT = ROOT.parent / 'projects' if (ROOT.parent / 'projects').is_dir() else ROOT.parent
PROJECT_SOURCES = ('CLAUDE.md', '.claude/CLAUDE.md')   # 作業フォルダのルールの元 (と .claude/skills/ の下)


def is_project_source(rel):
    """作業フォルダの中の相対パス (/ 区切り) が、ルールかスキルの元か"""
    return rel in PROJECT_SOURCES or rel.startswith('.claude/skills/')


def path_hits(p):
    try:
        rp = Path(p).resolve()
    except OSError:
        return False
    try:
        rp.relative_to(CORE.resolve())
        return True
    except ValueError:
        pass
    try:
        rel = rp.relative_to(PROJECTS_ROOT.resolve())
    except ValueError:
        return False
    parts = rel.parts
    if len(parts) < 2 or Path(PROJECTS_ROOT / parts[0]).resolve() == ROOT.resolve():
        return False
    return is_project_source('/'.join(parts[1:]))


def touches_core(data):
    inp = data.get('tool_input') or {}
    paths = [p for p in (inp.get('file_path'), inp.get('path')) if isinstance(p, str) and p]
    if paths:   # Claude Code の Edit・Write: パスだけで決める (書いた文に core のパスが出てきても当てない)
        return any(path_hits(p) for p in paths)
    # Codex の apply_patch: 中身の文にパスが入る (作業フォルダが cwd なら、そこからの相対)
    text = json.dumps(inp, ensure_ascii=False).replace('\\\\', '/').replace('\\', '/')
    if str(CORE).replace('\\', '/') in text:
        return True
    cwd = data.get('cwd') or ''
    try:
        here = Path(cwd).resolve()
    except OSError:
        return False
    if here == ROOT.resolve():
        return 'File: core/' in text or '"core/' in text
    if here.parent == PROJECTS_ROOT.resolve():   # 作業フォルダの一番上で動いている Codex
        import re
        return any(is_project_source(m) for m in re.findall(r'File: ([^\s"\\]+)', text))
    return False


def log(msg):
    try:
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write(time.strftime('%Y-%m-%d %H:%M:%S ') + msg + '\n')
    except OSError:
        pass


def sync(when):
    """同期スクリプトで違うコピーだけを書き、書いた [(名前, パス)] を返す。失敗しても止めない (記録だけ残す)"""
    try:
        sys.path.insert(0, str(ROOT / 'engines'))
        import build
        written = build.sync_auto()
        log('同期スクリプト (%s): %s' % (when, '、'.join(n for n, _ in written) if written else '違いなし'))
        return written
    except Exception as e:  # noqa: BLE001
        log('同期スクリプト 失敗 (%s): %r' % (when, e))
        return []


def start(data):
    """Claude Code の SessionStart: メモ帳などで元を直したときも、会話の始めに写す。
    全体のルールのコピーを書き換えたら、読み直しを頼む文を返す (会話が古いコピーを読み込んだ後かもしれないため)"""
    written = sync('会話の始め %s' % (data.get('source') or ''))
    notice = None
    if written:
        try:
            import build
            notice = build.start_notice([p for _, p in written], 'Claude Code')
        except Exception as e:  # noqa: BLE001
            log('読み直しの文 失敗: %r' % e)
    # 入口のない作業フォルダなら、引き継ぎの形を作るか勧める (handoff_hint.ON で入り切り)
    try:
        if str(ROOT / 'engines') not in sys.path:
            sys.path.insert(0, str(ROOT / 'engines'))
        import handoff_hint
        tip = handoff_hint.hint(data.get('cwd'), 'Claude Code')
    except Exception as e:  # noqa: BLE001
        log('勧めの文 失敗: %r' % e)
        tip = None
    ctx = '\n\n'.join(t for t in (notice, tip) if t)
    if ctx:
        return {'hookSpecificOutput': {'hookEventName': 'SessionStart', 'additionalContext': ctx}}
    return None


def main():
    try:
        data = read_stdin()
    except ValueError:
        data = {}
    if len(sys.argv) > 1 and sys.argv[1] == 'start':
        out = start(data)
        if out:
            sys.stdout.write(json.dumps(out, ensure_ascii=True))
        return 0
    if not touches_core(data):
        return 0
    sync('core の編集の後')
    return 0


if __name__ == '__main__':
    os.environ.setdefault('PYTHONUTF8', '1')
    sys.exit(main())
