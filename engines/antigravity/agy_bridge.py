"""Antigravity から、Claude Code の形で書いたフックを動かす変換スクリプト (Agent OS 段階 3。本物ではまだ確かめていない)。

~/.gemini/config/hooks.json (同期スクリプト engines/build.py が作る) から呼ばれる。入力は Antigravity の形 (camelCase。toolCall.name・args)。
Codex の変換スクリプトと同じ settings.json のフック (全体と作業フォルダ) を探し、入力を Claude Code の形に直して動かし、結果を Antigravity の形で返す。
形は入れた版に付く説明書 ~/.gemini/antigravity/builtin/skills/agy-customizations/docs/hooks.md による。
  - PreToolUse の "allow" は「確認なしで自動で許可」なので返さない。止めないときは何も出力しない
    (2026-12-10 本物で試した: {} は「拒否」になる。何も出さない・終わりの番号 1 は素通し)。
  - PostToolUse は {} を返すだけで止められない → 止める理由は記録に残すだけ。
  - 会話の記録 (transcriptPath。1 行 1 手順の JSONL。2026-12-10 本物で見た形) を Claude Code の記録の形に写して渡す
    (日本語の確かめなど、記録から返事を読むフックのため)。返事は PLANNER_RESPONSE の content だけ (thinking は英語なので入れない)。
    フックが呼ばれた時点で返事が書かれているかは分からないので、書かれるまで少し待ち、待った結果を記録に残す。
  - ツールの名前と引数は本物で見た物だけを TOOL_MAP に書く (2026-12-10 試し: run_command {CommandLine}・write_file {Path, Content, Overwrite}・read_file {Path}・edit_file {Path, Target, Replacement})。
    知らないツールは引数の名前を記録に残す (本物で見てから足す)。
"""
import json
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'codex'))
import codex_bridge as cb  # noqa: E402  (settings.json の読み方・フックの動かし方を使い回す)

# Antigravity のツールの名前 →Claude Code の名前と、引数の直し方 (本物で見た物だけ)
TOOL_MAP = {
    'run_command': ('Bash', lambda a: {'command': a.get('CommandLine', a.get('command', '')), **a}),
    'write_file': ('Write', lambda a: {'file_path': a.get('Path', ''), 'content': a.get('Content', ''), **a}),
    'read_file': ('Read', lambda a: {'file_path': a.get('Path', ''), **a}),
    'edit_file': ('Edit', lambda a: {'file_path': a.get('Path', ''), 'old_string': a.get('Target', ''),
                                     'new_string': a.get('Replacement', ''), **a}),
}


def log(msg):
    cb.log('Antigravity: ' + msg)


WAIT = 1.0   # 返事が記録に書かれるまで待つ上限 (秒)


def read_steps(path):
    steps = []
    try:
        with open(path, encoding='utf-8') as f:
            for line in f:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    steps.append(d)
    except OSError:
        pass
    return steps


def this_turn(steps):
    """最後の USER_INPUT より後の手順"""
    last = max((i for i, s in enumerate(steps) if s.get('type') == 'USER_INPUT'), default=-1)
    return steps[last + 1:]


def ready(steps, event, step_idx):
    """フックが読みたい返事が、もう記録にあるか"""
    resp = [s for s in this_turn(steps) if s.get('type') == 'PLANNER_RESPONSE']
    if event == 'Stop':      # 回の終わり: ツールを呼ばない返事 (最後の返事)
        return any(not s.get('tool_calls') for s in resp)
    if event == 'PreToolUse':   # ツールの前: そのツールを呼んだ返事 (手順の番号がツールより前)
        return any(isinstance(s.get('step_index'), int) and isinstance(step_idx, int) and s['step_index'] < step_idx for s in resp)
    return True


def convert_transcript(steps, conv_id):
    """Antigravity の記録 → Claude Code の記録の形 (type: user/assistant + message.content)"""
    out = []
    for s in steps:
        t, n = s.get('type'), s.get('step_index')
        if t == 'USER_INPUT' and isinstance(s.get('content'), str):
            text = re.sub(r'<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>', '', s['content'], flags=re.S)
            text = re.sub(r'</?USER_REQUEST>', '', text).strip()
            out.append({'type': 'user', 'message': {'role': 'user', 'content': text}})
        elif t == 'PLANNER_RESPONSE':
            content = []
            if isinstance(s.get('content'), str) and s['content'].strip():
                content.append({'type': 'text', 'text': s['content']})
            for c in s.get('tool_calls') or []:
                if isinstance(c, dict):
                    name = c.get('name')
                    tool, conv = TOOL_MAP.get(name, (name, lambda a: dict(a)))
                    args = c.get('args') if isinstance(c.get('args'), dict) else {}
                    content.append({'type': 'tool_use', 'id': '', 'name': tool, 'input': conv(args)})
            if content:
                uid = '%s:%s' % (conv_id, n)
                out.append({'type': 'assistant', 'uuid': uid, 'message': {'id': uid, 'role': 'assistant', 'content': content}})
    return out


def converted_path(data, wait=WAIT):
    """記録を写したファイルのパス (写せないときは None)。返事が書かれるまで wait 秒まで待ち、様子を記録に残す"""
    src = data.get('transcriptPath')
    if not src or not os.path.isfile(src):
        return None
    event, step_idx = data.get('hookEventName'), data.get('stepIdx')
    t0 = time.time()
    steps = read_steps(src)
    while not ready(steps, event, step_idx) and time.time() - t0 < wait:
        time.sleep(0.1)
        steps = read_steps(src)
    entries = convert_transcript(steps, data.get('conversationId'))
    texts = [c['text'] for e in entries if e['type'] == 'assistant' for c in e['message']['content'] if c.get('type') == 'text']
    log('記録 %s 手順 %d 個・最後の手順 %s・ツールの番号 %s・返事 %s・待った %.1f 秒・最後の返事 %d 文字' % (
        event, len(steps), steps[-1].get('step_index') if steps else None, step_idx,
        'あり' if ready(steps, event, step_idx) else 'なし', time.time() - t0, len(texts[-1]) if texts else 0))
    d = Path(tempfile.gettempdir()) / 'agy_bridge'
    d.mkdir(exist_ok=True)
    dst = d / (re.sub(r'[^\w.-]', '_', str(data.get('conversationId') or 'noconv')) + '.jsonl')
    with open(dst, 'w', encoding='utf-8') as f:
        for e in entries:
            f.write(json.dumps(e, ensure_ascii=False) + '\n')
    return str(dst)


def to_claude(data):
    """Antigravity の入力 → Claude Code のフックの入力"""
    event = data.get('hookEventName') or ''
    call = data.get('toolCall') or {}
    agy_tool = call.get('name')
    tool, conv = TOOL_MAP.get(agy_tool, (agy_tool, lambda a: dict(a)))
    args = call.get('args') or {}
    if agy_tool and agy_tool not in TOOL_MAP:
        log('知らないツール %s 引数の名前 %s' % (agy_tool, sorted(args) if isinstance(args, dict) else type(args).__name__))
    payload = {
        'session_id': data.get('conversationId'),
        'transcript_path': None,   # run() でフックがあるときだけ写す
        'cwd': data.get('cwd') or (data.get('workspacePaths') or [None])[0],
        'hook_event_name': event,
        'agy_tool_name': agy_tool,
    }
    if event in ('PreToolUse', 'PostToolUse'):
        payload['tool_name'] = tool
        payload['tool_input'] = conv(args) if isinstance(args, dict) else {}
        # tool_use_id は渡さない: 写した記録のツールに番号がなく (Antigravity の記録にない)、番号を待つフックが待ち切るため
    if event == 'Stop':
        # 続けさせた後は止めない (無限に続けない)。本物では続けさせた後も continuationActive は False のままで、
        # executionNum が 0→1→2 と増えた (2026-12-10) ので、executionNum が 1 以上でも続けさせた後とみなす
        n = data.get('executionNum')
        payload['stop_hook_active'] = bool(data.get('continuationActive')) or (isinstance(n, int) and n > 0)
    return event, tool, payload


def session_start(data):
    """会話の始め (同期スクリプトが AGY_SESSION_START = True のときだけ登録する): 同期スクリプトで写し、
    Antigravity が読むルールのコピーを書き換えたら、読み直しを頼む文を injectSteps で渡す。
    settings.json の SessionStart のフックは動かさない (今あるのは Claude Code の会話の始めに写す物だけで、ここで同じことをするため)"""
    cwd = data.get('cwd') or (data.get('workspacePaths') or [None])[0]
    written = []
    try:
        written = cb.build.sync_auto()
    except Exception as e:  # noqa: BLE001
        log('会話の始めのコピー 失敗: %r' % e)
    log('呼ばれた SessionStart 写した %s' % ('、'.join(n for n, _ in written) or 'なし'))
    notice = cb.build.start_notice([p for _, p in written], 'Antigravity', cwd=cwd)
    # 入口のない作業フォルダなら、引き継ぎの形を作るか勧める (handoff_hint.ON で入り切り)
    try:
        import handoff_hint
        tip = handoff_hint.hint(cwd, 'Antigravity')
    except Exception as e:  # noqa: BLE001
        log('勧めの文 失敗: %r' % e)
        tip = None
    msg = '\n\n'.join(t for t in (notice, tip) if t)
    if msg:
        return {'injectSteps': [{'systemMessage': {'systemMessage': msg}}]}
    return {}


def run(data):
    if data.get('hookEventName') == 'SessionStart':
        return session_start(data)
    event, tool, payload = to_claude(data)
    cwd = payload['cwd'] or os.getcwd()
    proj = cb.find_project(cwd)
    hooks = cb.collect_hooks(cb.load_settings(proj), event, tool)
    log('呼ばれた %s (%s → %s) フック %d 個' % (event, payload.get('agy_tool_name'), tool, len(hooks)))
    if event == 'Stop':   # 書き直させた後に 2 回目も止めた (2026-12-10) ので、続けさせた印がどう来るかを残す
        log('回の終わり continuationActive=%r executionNum=%r terminationReason=%r' % (
            data.get('continuationActive'), data.get('executionNum'), data.get('terminationReason')))
    if hooks and event in ('PreToolUse', 'Stop'):   # 記録を読むフックがあるのはツールの前と回の終わり (ツールの後は待たない)
        payload['transcript_path'] = converted_path(data)
    results = [None] * len(hooks)

    def work(i, h, env):
        results[i] = cb.run_one(h, env, payload, proj, cwd)

    ts = [threading.Thread(target=work, args=(i, h, env)) for i, (h, env) in enumerate(hooks)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    reason = '\n\n'.join(r for r in results if r)
    if reason:
        log('%s で止めた: %s' % (event, reason[:200].replace('\n', ' ')))
    if event == 'PreToolUse':
        return {'decision': 'deny', 'reason': reason} if reason else None   # 何も出さない ({} は拒否、allow は自動の許可になる)
    if event == 'Stop':
        return {'decision': 'continue', 'reason': reason} if reason else {}
    return {} if event else None   # 事象が分からないときは何も出さない (PreToolUse への {} は拒否になる)


def main():
    t0 = time.time()
    try:
        data = cb.read_stdin()
    except ValueError:
        data = {}
    try:
        out = run(data)
    except Exception as e:  # noqa: BLE001  変換スクリプトが壊れても Antigravity を止めない (記録だけ残す)
        log('失敗: %r' % e)
        out = None   # 何も出さなければ素通し ({} は PreToolUse で拒否になる)
    log('時間 %.2f 秒' % (time.time() - t0))
    if out is not None:
        sys.stdout.write(json.dumps(out, ensure_ascii=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
