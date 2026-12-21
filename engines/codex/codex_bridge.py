"""Codex から、Claude Code 用に書いたルール・スキル・フックをそのまま使うための変換スクリプト (2026-12-09 作成)。

置き場所: Agent OS の engines/codex/ (元)。~/.codex/hooks.json が呼ぶ ~/.claude/hooks/codex_bridge.py は、
これを動かすだけの中継 (Agent OS 段階 1)。記録 (LOG) は前と同じ ~/.claude/hooks/codex_bridge.log。

ここはコピーと受け渡しだけをする (元を 2 か所に書かない)。全体のルールの元は Agent OS の core/rules/global.md (段階 2)。
  python codex_bridge.py sync   … Codex の SessionStart (と Stop の後):
        Agent OS の同期スクリプト engines/build.py でコピーを新しくする (全体のルール・フック・スキル、
        作業フォルダの .claude/skills/<名前>/ → .agents/skills/<名前>/ (git に入れないコピー))
  python codex_bridge.py hook   … Codex の PreToolUse・PostToolUse・Stop:
        ~/.claude/settings.json と <作業フォルダ>/.claude/settings.json のフックを、その都度読んで動かす。
        Codex の入力を Claude Code の形に直し (ツールの名前・会話の記録)、結果を Codex の形で返す。
各フォルダの一番上の CLAUDE.md は ~/.codex/config.toml の project_doc_fallback_filenames で Codex が直接読む (写さない)。
.claude/CLAUDE.md にだけルールがあるフォルダは、sync が会話の始めの文 (additionalContext) として中身を渡す。

まだ本物の Codex の会話では確かめていない所: 返事の文・ツールの呼び出しの記録の行の形 (convert_transcript)。
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HOME = Path.home()
CLAUDE_HOME = HOME / '.claude'
CODEX_HOME = Path(os.environ.get('CODEX_HOME') or (HOME / '.codex'))
LOG = CLAUDE_HOME / 'hooks' / 'codex_bridge.log'
BREAK = os.environ.get('CODEX_BRIDGE_BREAK') == '1'   # 試験の壊し方 (結果を返さない)
T0 = time.time()   # 2026-12-09: 変換スクリプトが動き出してからの時間を測る (コマンドの前の待ちの長さ)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # Agent OS の engines (同期スクリプト)
import build  # noqa: E402

NOTE_MARK = build.NOTE_MARK

# Codex のツールの名前 → Claude Code のツールの名前 (Claude Code の settings.json の matcher に当てるため)
TOOL_MAP = {'apply_patch': 'Edit', 'shell': 'Bash', 'shell_command': 'Bash', 'exec_command': 'Bash',
            'local_shell': 'Bash', 'container.exec': 'Bash'}


def log(msg):
    try:
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write(time.strftime('%Y-%m-%d %H:%M:%S ') + msg + '\n')
    except OSError:
        pass


def read_stdin(wait=5.0):
    box = []

    def reader():
        chunks = []
        try:
            while True:
                b = os.read(0, 65536)
                if not b:
                    break
                chunks.append(b)
        except OSError:
            pass
        box.append(b''.join(chunks))

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    t.join(wait)
    if not box or not box[0].strip():
        return {}
    return json.loads(box[0].decode('utf-8', 'replace'))


def find_project(cwd):
    """cwd から上へたどり、.claude/settings.json か .claude/skills か .claude/CLAUDE.md がある最初のフォルダ。なければ None"""
    p = Path(cwd or os.getcwd()).resolve()
    for d in [p] + list(p.parents):
        if d == HOME:   # ホームの .claude は共通の物 (作業フォルダではない)
            break
        c = d / '.claude'
        if (c / 'settings.json').is_file() or (c / 'skills').is_dir() or (c / 'CLAUDE.md').is_file():
            return d
    return None


# ---------------------------------------------------------------- コピー (sync)

def sync(cwd=None):
    """コピーは Agent OS の同期スクリプトに任せる (変換スクリプトと取り合わない)。全体のルール・フック・スキルと、
    作業フォルダの並ぶ場所 (build.PROJECTS_ROOT) の下の作業フォルダのスキル (.claude/skills → .agents/skills) を写す。
    その外の作業フォルダで Codex を使ったときは、そのフォルダのスキルだけを同期スクリプトの同じ関数で写す"""
    changed = []
    try:
        items = build.plan()
        proj = find_project(cwd)
        if proj and proj.resolve() not in {x.resolve() for x in build.projects()}:
            items += [(n, d, d.read_bytes() if d.is_file() else None, w) for n, d, w in
                      build.copy_skills(proj.name, proj / '.claude' / 'skills', proj / '.agents' / 'skills', build.PROJECT_SKILL_NOTE)]
        for _name, path, old, new in items:
            if old != new:
                build.write(path, new)
                changed.append(('消した ' if new is None else '') + str(path))
    except OSError as e:
        log('同期スクリプト 失敗: %r' % e)
    if changed:
        log('sync: ' + ' / '.join(changed))
    return changed


def project_rules_context(cwd):
    """作業フォルダのルールが .claude/CLAUDE.md にだけあるとき、その中身を会話の始めに渡す文。
    Codex 0.174 は project_doc_fallback_filenames にパス付きの名前 (.claude/CLAUDE.md) を書いても読まない
    (2026-12-09 に codex debug prompt-input で確かめた。0.153 は読んだ)。一番上に CLAUDE.md・AGENTS.md があれば Codex が自分で読むので渡さない"""
    proj = find_project(cwd)
    if not proj:
        return None
    src = proj / '.claude' / 'CLAUDE.md'
    if not src.is_file() or (proj / 'CLAUDE.md').is_file() or (proj / 'AGENTS.md').is_file():
        return None
    return ('# 作業フォルダのルール (%s。Codex が自分では読まない場所なので、codex_bridge.py が会話の始めに渡した。直すときは元を直す)\n\n'
            % src) + src.read_text(encoding='utf-8')


# ---------------------------------------------------------------- 会話の記録の変換

def _texts(content, kinds):
    out = []
    if isinstance(content, str):
        return [content]
    for c in content or []:
        if isinstance(c, dict) and c.get('type') in kinds and isinstance(c.get('text'), str):
            out.append(c['text'])
    return out


def _command_of(args):
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return args, {'command': args}
    if not isinstance(args, dict):
        return '', {}
    cmd = args.get('command', args.get('cmd', ''))
    if isinstance(cmd, list):
        cmd = ' '.join(str(x) for x in cmd)
    inp = dict(args)
    inp['command'] = cmd
    return cmd, inp


def is_injected(text):
    s = text.lstrip()
    return s.startswith('<') or s.startswith('# AGENTS.md instructions')


def convert_transcript(path):
    """Codex の記録 (rollout の JSONL) を、Claude Code の記録の形 (type: user/assistant + message.content) に直す"""
    out = []
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get('type') != 'response_item':
                continue
            p = d.get('payload') or {}
            t = p.get('type')
            if t == 'message':
                role = p.get('role')
                if role == 'user':
                    text = '\n'.join(_texts(p.get('content'), ('input_text', 'text')))
                    if text.strip() and not is_injected(text):
                        out.append({'type': 'user', 'message': {'role': 'user', 'content': text}})
                elif role == 'assistant':
                    texts = _texts(p.get('content'), ('output_text', 'text'))
                    if any(x.strip() for x in texts):
                        mid = p.get('id') or ('m%d' % len(out))
                        out.append({'type': 'assistant', 'uuid': mid, 'message': {
                            'id': mid, 'role': 'assistant',
                            'content': [{'type': 'text', 'text': x} for x in texts]}})
            elif t in ('function_call', 'custom_tool_call', 'local_shell_call'):
                name = p.get('name') or ('local_shell' if t == 'local_shell_call' else '')
                if t == 'custom_tool_call':
                    cmd, inp = p.get('input', ''), {'command': p.get('input', '')}
                elif t == 'local_shell_call':
                    cmd, inp = _command_of((p.get('action') or {}))
                else:
                    cmd, inp = _command_of(p.get('arguments'))
                cid = p.get('call_id') or p.get('id') or ''
                out.append({'type': 'assistant', 'message': {'role': 'assistant', 'content': [
                    {'type': 'tool_use', 'id': cid, 'name': TOOL_MAP.get(name, name), 'input': inp}]}})
            elif t in ('function_call_output', 'custom_tool_call_output'):
                o = p.get('output')
                if isinstance(o, dict):
                    o = o.get('output', o.get('content', json.dumps(o, ensure_ascii=False)))
                out.append({'type': 'user', 'message': {'role': 'user', 'content': [
                    {'type': 'tool_result', 'tool_use_id': p.get('call_id', ''), 'content': o if isinstance(o, str) else json.dumps(o, ensure_ascii=False)}]}})
    return out


def converted_path(data):
    src = data.get('transcript_path')
    if not src or not os.path.isfile(src):
        return None
    tid = data.get('tool_use_id')
    if tid:   # そのツールの行が記録に書かれるまで少し待つ (Claude Code 側の check_japanese_pre.py と同じ考え)
        # Codex 0.174 はコマンドを JavaScript (exec) の中から呼び、中のコマンドの番号は記録に出ないので、長くは待たない
        # (2026-12-09: 3 秒待つと、check_japanese_pre.py の 3 秒と合わせてコマンドごとに 7 秒かかった)
        for _ in range(5):
            try:
                if tid in open(src, encoding='utf-8').read():
                    break
            except OSError:
                break
            time.sleep(0.1)
    try:
        entries = convert_transcript(src)
    except OSError:
        return None
    d = Path(tempfile.gettempdir()) / 'codex_bridge'
    d.mkdir(exist_ok=True)
    sid = re.sub(r'[^\w.-]', '_', str(data.get('session_id') or 'nosession'))
    dst = d / (sid + '.jsonl')
    with open(dst, 'w', encoding='utf-8') as f:
        for e in entries:
            f.write(json.dumps(e, ensure_ascii=False) + '\n')
    return str(dst)


# ---------------------------------------------------------------- フック (hook)

def load_settings(proj):
    files = [CLAUDE_HOME / 'settings.json']
    if proj:
        files.append(proj / '.claude' / 'settings.json')
    out = []
    for f in files:
        try:
            out.append(json.loads(f.read_text(encoding='utf-8')))
        except (OSError, ValueError):
            pass
    return out


def matches(matcher, tool):
    if matcher in (None, '', '*'):
        return True
    if tool is None:
        return False
    try:
        return re.fullmatch(matcher, tool) is not None
    except re.error:
        return matcher == tool


def collect_hooks(settings_list, event, tool):
    hooks = []
    for s in settings_list:
        env = s.get('env') or {}
        for group in (s.get('hooks') or {}).get(event, []) or []:
            if event in ('PreToolUse', 'PostToolUse') and not matches(group.get('matcher'), tool):
                continue
            for h in group.get('hooks') or []:
                if h.get('type', 'command') == 'command' and h.get('command'):
                    hooks.append((h, env))
    return hooks


def run_one(h, env_extra, payload, proj, cwd):
    cmd = h['command']
    pdir = str(proj).replace('\\', '/') if proj else ''
    cmd = cmd.replace('${CLAUDE_PROJECT_DIR}', pdir).replace('$CLAUDE_PROJECT_DIR', pdir)
    env = dict(os.environ)
    env.update({k: str(v) for k, v in env_extra.items()})
    env.setdefault('PYTHONUTF8', '1')
    env['PYTHONUTF8'] = '1'
    env['PYTHONUNBUFFERED'] = '1'
    if proj:
        env['CLAUDE_PROJECT_DIR'] = str(proj)
    try:
        r = subprocess.run(cmd, shell=True, cwd=cwd or None, input=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                           capture_output=True, timeout=float(h.get('timeout', 60)), env=env)
    except subprocess.TimeoutExpired:
        log('時間切れ: ' + cmd)
        return None
    except OSError as e:
        log('動かせない: %s (%s)' % (cmd, e))
        return None
    out = r.stdout.decode('utf-8', 'replace').strip()
    err = r.stderr.decode('utf-8', 'replace').strip()
    if r.returncode == 2:
        return err or out or '(フックが理由なしで止めた)'
    if r.returncode != 0:
        log('終わりの番号 %d: %s / %s' % (r.returncode, cmd, err[:300]))
        return None
    if not out:
        return None
    try:
        j = json.loads(out.splitlines()[-1] if not out.startswith('{') else out)
    except ValueError:
        return None
    hso = j.get('hookSpecificOutput') or {}
    if hso.get('permissionDecision') == 'deny':
        return hso.get('permissionDecisionReason') or '(理由なし)'
    if hso.get('permissionDecision') == 'ask':   # このエンジンには確かめの画面が無いので、素通りさせず止める
        return ((hso.get('permissionDecisionReason') or '(理由なし)')
                + ' (このエンジンでは確かめの画面を出せないので止めました。ユーザーに伝え、ユーザー自身が行うか Claude Code で行ってもらってください)')
    if j.get('decision') == 'block':
        return j.get('reason') or '(理由なし)'
    return None


PATCH_FILE = re.compile(r'[ \t]*\*\*\* (Add File|Update File|Delete File|Move to):[ \t]*(.+?)[ \t]*$')


def patch_edits(text, cwd):
    """apply_patch の文を、ファイルごとの Edit の入力 (file_path・old_string・new_string) に分ける。
    守りのフックは file_path と書く中身を見るので、これが無いと Codex の編集が素通りする (2026-12-16 の予行で見つけた)"""
    edits = []
    for line in (text if isinstance(text, str) else '').splitlines():
        m = PATCH_FILE.match(line)
        if m:
            edits.append({'file_path': str(Path(cwd) / m.group(2).strip('"\'')), 'old': [], 'new': []})
        elif edits and line[:1] in ('+', '-'):
            edits[-1]['new' if line[0] == '+' else 'old'].append(line[1:])
    return [{'file_path': e['file_path'], 'old_string': '\n'.join(e['old']), 'new_string': '\n'.join(e['new'])} for e in edits]


def stages_of(hooks, payload, settings, event, cwd):
    """[(フックの並び, 入力)]。編集はファイルごとに分けて順に見る (同時に動かすと、同期スクリプトなど書くフックが重なるため)"""
    inp = payload.get('tool_input') if isinstance(payload.get('tool_input'), dict) else {}
    command = inp.get('command')
    tool = payload['tool_name']
    if event not in ('PreToolUse', 'PostToolUse') or not isinstance(command, str) or 'apply_patch' not in (payload['codex_tool_name'] or '') + command:
        return [(hooks, payload)]
    if tool not in ('Edit', 'Bash'):
        return [(hooks, payload)]
    edit_hooks = hooks if tool == 'Edit' else collect_hooks(settings, event, 'Edit')
    edits = [(edit_hooks, dict(payload, tool_name='Edit', tool_input=dict(inp, **e))) for e in patch_edits(command, cwd)]
    if tool == 'Edit':
        return edits or [(hooks, payload)]
    return [(hooks, payload)] + [x for x in edits if edit_hooks]   # シェルから apply_patch を呼ぶ形は、命令としても編集としても見る


def hook(data):
    event = data.get('hook_event_name') or ''
    cwd = data.get('cwd') or os.getcwd()
    proj = find_project(cwd)
    if event == 'Stop':
        try:
            sync(cwd)   # 次の会話で読むコピーを新しくしておく (Codex は会話の初めにルールを読むため)
        except Exception as e:  # noqa: BLE001
            log('sync 失敗: %r' % e)
    codex_tool = data.get('tool_name')
    tool = TOOL_MAP.get(codex_tool, codex_tool)
    settings = load_settings(proj)
    hooks = collect_hooks(settings, event, tool)
    cmd = str((data.get('tool_input') or {}).get('command', ''))[:80].replace('\n', ' ')
    log('呼ばれた %s (%s) フック %d 個 %s' % (event, codex_tool, len(hooks), cmd))   # 本物の Codex で呼ばれ方を確かめるため
    if not hooks:
        return None
    payload = dict(data)
    payload['tool_name'] = tool
    payload['codex_tool_name'] = codex_tool
    t_conv = time.time()
    payload['transcript_path'] = converted_path(data)
    t_conv = time.time() - t_conv
    tid = data.get('tool_use_id')
    if tid and payload['transcript_path']:
        try:
            if tid not in open(payload['transcript_path'], encoding='utf-8').read():
                payload.pop('tool_use_id', None)   # 写した記録にない番号を渡すと、Claude Code 側のフックが 3 秒待ち切る
        except OSError:
            pass
    reasons, times = [], []   # times: (かかった秒, フックの命令)

    def work(i, h, env, given, results):
        t = time.time()
        results[i] = run_one(h, env, given, proj, cwd)
        times.append((time.time() - t, h['command']))

    t_hooks = time.time()
    for stage_hooks, given in stages_of(hooks, payload, settings, event, cwd):
        results = [None] * len(stage_hooks)
        ts = [threading.Thread(target=work, args=(i, h, env, given, results)) for i, (h, env) in enumerate(stage_hooks)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        reasons += [r for r in results if r and r not in reasons]
    t_hooks = time.time() - t_hooks
    slow, slow_cmd = max(times)
    slow_name = re.sub(r'.*[/\\]', '', slow_cmd).strip('" ')
    log('時間 %s (%s): 全体 %.2f 秒・記録のコピー %.2f 秒・フック %.2f 秒 (いちばん遅いのは %s %.2f 秒)'
        % (event, codex_tool, time.time() - T0, t_conv, t_hooks, slow_name, slow))
    if not reasons:
        return None
    reason = '\n\n'.join(reasons)
    log('%s で止めた (%s): %s' % (event, codex_tool, reason[:200].replace('\n', ' ')))
    if event == 'PreToolUse':
        return {'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
                                       'permissionDecisionReason': reason}}
    if event in ('PostToolUse', 'Stop'):
        return {'decision': 'block', 'reason': reason}
    return None


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ''
    try:
        data = read_stdin()
    except ValueError:
        data = {}
    if mode == 'sync':
        written = []
        try:
            written = sync(data.get('cwd'))
        except Exception as e:  # noqa: BLE001
            log('sync 失敗: %r' % e)
        ctx = project_rules_context(data.get('cwd'))
        # Codex は AGENTS.md を読んでから SessionStart を呼ぶので、ここでコピーを書き換えたら読み直しを頼む
        notice = build.start_notice([p for p in written if not p.startswith('消した ')], 'Codex')
        if notice:
            ctx = notice + ('\n\n' + ctx if ctx else '')
        # 入口のない作業フォルダなら、引き継ぎの形を作るか勧める (handoff_hint.ON で入り切り)
        try:
            import handoff_hint
            tip = handoff_hint.hint(data.get('cwd'), 'Codex')
        except Exception as e:  # noqa: BLE001
            log('勧めの文 失敗: %r' % e)
            tip = None
        if tip:
            ctx = (ctx + '\n\n' if ctx else '') + tip
        log('呼ばれた SessionStart (%s) ルールを渡す %d 文字' % (data.get('source'), len(ctx or '')))
        if ctx and not BREAK:
            sys.stdout.write(json.dumps({'hookSpecificOutput': {'hookEventName': 'SessionStart', 'additionalContext': ctx}},
                                        ensure_ascii=True))
        return 0
    if mode == 'hook':
        try:
            out = hook(data)
        except Exception as e:  # noqa: BLE001  変換スクリプトが壊れても Codex を止めない (記録だけ残す)
            log('hook 失敗: %r' % e)
            out = None
        if BREAK:
            out = None
        if out is not None:
            sys.stdout.write(json.dumps(out, ensure_ascii=True))
        elif data.get('hook_event_name') == 'Stop':
            sys.stdout.write('{}')
        return 0
    print('使い方: codex_bridge.py sync|hook (Codex のフックから呼ぶ)', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
