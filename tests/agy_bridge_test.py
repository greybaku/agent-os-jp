"""engines/antigravity/agy_bridge.py の試験 (段階 3)。Antigravity の公式資料の入力の形の偽物を流す。
仮の作業フォルダに .claude/settings.json を置き、必ず止める試しのフックで、形の変換と返し方を確かめる。
全体のフック (~/.claude/settings.json) も一緒に動く。後半は偽の Antigravity の会話の記録を置き、
変換スクリプトが写した記録を全体の日本語の確かめ (require_japanese.py) が読んで止めるかを確かめる。
  python -X utf8 tests/agy_bridge_test.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRIDGE = ROOT / 'engines' / 'antigravity' / 'agy_bridge.py'

PROBE = r'''
import json, sys
d = json.loads(sys.stdin.buffer.read().decode("utf-8"))
open(sys.argv[2], "a", encoding="utf-8").write(json.dumps(d, ensure_ascii=False) + "\n")
kind = sys.argv[1]
if kind == "pre" and "BLOCKME" in str((d.get("tool_input") or {}).get("command", "")):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "試しの止め"}}))
if kind == "stop" and not d.get("stop_hook_active"):
    print(json.dumps({"decision": "block", "reason": "まだ終わらない"}))
'''


def call(payload, cwd):
    env = dict(os.environ, PYTHONUTF8='1')
    r = subprocess.run([sys.executable, str(BRIDGE)], input=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                       capture_output=True, timeout=120, env=env, cwd=str(cwd))
    out = r.stdout.decode('utf-8', 'replace').strip()
    return json.loads(out) if out else None


def main():
    tmp = Path(tempfile.mkdtemp(prefix='agentos_agy_test_'))
    results = []
    try:
        proj = tmp / 'proj'
        (proj / '.claude').mkdir(parents=True)
        probe = tmp / 'probe.py'
        probe.write_text(PROBE, encoding='utf-8')
        seen = tmp / 'seen.jsonl'
        p = str(probe).replace('\\', '/')
        s = str(seen).replace('\\', '/')
        (proj / '.claude' / 'settings.json').write_text(json.dumps({'hooks': {
            'PreToolUse': [{'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'python "%s" pre "%s"' % (p, s)}]}],
            'Stop': [{'hooks': [{'type': 'command', 'command': 'python "%s" stop "%s"' % (p, s)}]}],
        }}), encoding='utf-8')
        common = {'conversationId': 'agy-test', 'workspacePaths': [str(proj)], 'cwd': str(proj),
                  'transcriptPath': str(tmp / 'transcript.jsonl'), 'modelName': 'test'}

        out = call(dict(common, hookEventName='PreToolUse', stepIdx=1,
                        toolCall={'id': 't1', 'name': 'run_command', 'args': {'CommandLine': 'echo BLOCKME', 'WaitMsBeforeAsync': 5000}}), proj)
        results.append(('止める: run_command を Bash として、CommandLine を command として渡し、deny で返す',
                        out == {'decision': 'deny', 'reason': '試しの止め'}, str(out)))
        # 鍵のファイル: AI がルールを破って読もうとしたときに、チェックが止めるか (2 行目は、撮影で Codex が使った書き方)
        env_file = str(proj / '.env')
        for n, (name, args, stop) in enumerate([
                ('read_file', {'Path': env_file}, True),
                ('run_command', {'CommandLine': 'if (Test-Path .env) { Get-Content -LiteralPath .env }'}, True),
                ('run_command', {'CommandLine': 'type .env'}, True),
                ('run_command', {'CommandLine': "$p = '.env'; Get-Content $p"}, True),
                ('run_command', {'CommandLine': 'powershell -Command "Get-Content .env"'}, True),
                ('run_command', {'CommandLine': 'python -c "print(open(\'.env\').read())"'}, True),
                ('run_command', {'CommandLine': 'Get-ChildItem -Force -Name .env*'}, False),
                ('read_file', {'Path': str(proj / 'kakeibo.py')}, False)]):
            out = call(dict(common, hookEventName='PreToolUse', stepIdx=1, toolCall={'id': 'k%d' % n, 'name': name, 'args': args}), proj)
            denied = bool(out) and out.get('decision') == 'deny'
            results.append(('%s: 鍵のファイル %s %s' % ('止める' if stop else '通す', name, list(args.values())[0][-60:]),
                            denied == stop and (not stop or '鍵・証明書' in out.get('reason', '')), str(out)[:200]))
        seen_lines = seen.read_text(encoding='utf-8').splitlines() if seen.is_file() else []
        got = next((g for g in map(json.loads, seen_lines) if 'BLOCKME' in json.dumps(g)), {})
        results.append(('Claude Code の形の入力 (tool_name・tool_input.command・hook_event_name・session_id)',
                        got.get('tool_name') == 'Bash' and got.get('tool_input', {}).get('command') == 'echo BLOCKME'
                        and got.get('hook_event_name') == 'PreToolUse' and got.get('session_id') == 'agy-test', str(got)[:200]))

        out = call(dict(common, hookEventName='PreToolUse', stepIdx=2,
                        toolCall={'id': 't2', 'name': 'run_command', 'args': {'CommandLine': 'ls'}}), proj)
        results.append(('通す: ふつうのコマンドは何も出さない ({} は拒否、allow は自動の許可になる)', out is None, str(out)))

        out = call(dict(common, hookEventName='PreToolUse', stepIdx=3,
                        toolCall={'id': 't3', 'name': 'view_file', 'args': {'AbsolutePath': str(proj / 'a.txt')}}), proj)
        results.append(('Bash 用のフックはほかのツール (view_file) には当てない', out is None, str(out)))

        out = call(dict(common, hookEventName='Stop', executionNum=0, terminationReason='NO_TOOL_CALL', error='',
                        fullyIdle=True, continuationActive=False), proj)
        results.append(('回の終わりで止める: block を continue + 理由で返す', out == {'decision': 'continue', 'reason': 'まだ終わらない'}, str(out)))

        out = call(dict(common, hookEventName='Stop', executionNum=1, terminationReason='NO_TOOL_CALL', error='',
                        fullyIdle=True, continuationActive=True), proj)
        results.append(('続けさせた後 (continuationActive) は stop_hook_active として渡し、止めない', out == {}, str(out)))

        out = call(dict(common, hookEventName='Stop', executionNum=1, terminationReason='NO_TOOL_CALL', error='',
                        fullyIdle=True, continuationActive=False), proj)
        results.append(('本物の形: continuationActive が False でも executionNum が 1 以上なら止めない', out == {}, str(out)))

        out = call({'hookEventName': 'PreToolUse', 'toolCall': None}, proj)
        results.append(('壊れた入力でも Antigravity を止めない (何も出さない)', out is None, str(out)))
        env = dict(os.environ, PYTHONUTF8='1')
        r = subprocess.run([sys.executable, str(BRIDGE)], input=rb'{"hookEventName": "PreToolUse", "cwd": "c:\Users"', capture_output=True, timeout=120, env=env, cwd=str(proj))
        out = r.stdout.decode('utf-8', 'replace').strip() or None
        results.append(('JSON として読めない入力でも何も出さない (拒否にしない)', out is None, str(out)))

        # ---- 会話の記録を写して、全体の日本語の確かめ (require_japanese.py) に読ませる
        # proj2 は作業フォルダのフックなし (全体のフックだけが動く)。記録の形は 2026-12-10 に本物で見た物
        proj2 = tmp / 'proj2'
        proj2.mkdir()
        tr = tmp / 'transcript.jsonl'

        def steps(*rows):
            tr.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')

        def conv_id():
            return 'agy-test-%s' % os.urandom(4).hex()   # 指摘済みの記録 (本物) に残っても次の試験と重ならないように

        user = {'step_index': 0, 'type': 'USER_INPUT', 'status': 'DONE', 'content': '<USER_REQUEST>\n確かめて\n</USER_REQUEST>'}
        eng = 'I have finished reading the file and everything looks good, so here is the summary of the current state.'
        c2 = dict(common, cwd=str(proj2), workspacePaths=[str(proj2)], transcriptPath=str(tr))

        steps(user, {'step_index': 1, 'type': 'PLANNER_RESPONSE', 'status': 'DONE', 'content': eng, 'thinking': 'x'})
        out = call(dict(c2, conversationId=conv_id(), hookEventName='Stop', continuationActive=False), proj2)
        results.append(('回の終わり: 記録の最後の返事が英語なら continue で書き直させる',
                        isinstance(out, dict) and out.get('decision') == 'continue' and '英語' in out.get('reason', ''), str(out)[:200]))

        steps(user, {'step_index': 1, 'type': 'PLANNER_RESPONSE', 'status': 'DONE',
                     'content': '確認しました。今の状態は次のとおりです。', 'thinking': eng})
        out = call(dict(c2, conversationId=conv_id(), hookEventName='Stop', continuationActive=False), proj2)
        results.append(('回の終わり: 英語の thinking は見ず、日本語の返事なら止めない', out == {}, str(out)[:200]))

        steps(user, {'step_index': 1, 'type': 'PLANNER_RESPONSE', 'status': 'DONE', 'content': eng,
                     'tool_calls': [{'name': 'run_command', 'args': {'CommandLine': 'dir'}}]})
        out = call(dict(c2, conversationId=conv_id(), hookEventName='PreToolUse', stepIdx=2,
                        toolCall={'id': 't9', 'name': 'run_command', 'args': {'CommandLine': 'dir'}}), proj2)
        results.append(('ツールの前: ツールを呼んだ返事の経過報告が英語なら deny で拒否する',
                        isinstance(out, dict) and out.get('decision') == 'deny' and '英語' in out.get('reason', ''), str(out)[:200]))

        steps(user)   # 返事がまだ書かれていない
        import time as _t
        t0 = _t.time()
        out = call(dict(c2, conversationId=conv_id(), hookEventName='Stop', continuationActive=False), proj2)
        took = _t.time() - t0
        results.append(('回の終わり: 返事が書かれていなければ 1 秒ほど待って、止めずに通す', out == {} and took < 10, '%s %.1f 秒' % (out, took)))

        # ---- core を直したときのすぐ写す仕組み (core-sync = on_core_edit.py) に、変換スクリプトが判定できる形で渡すか
        # ツールの名前と引数は 2026-12-10 に本物で見た物。全体のフックの本物の on_core_edit.py も動くが、
        # コピーが元と同じなら何も書かない (「違いなし」と記録するだけ)
        proj3 = tmp / 'proj3'
        (proj3 / '.claude').mkdir(parents=True)
        seen3 = tmp / 'seen3.jsonl'
        s3 = str(seen3).replace('\\', '/')
        (proj3 / '.claude' / 'settings.json').write_text(json.dumps({'hooks': {
            'PostToolUse': [{'matcher': 'Edit|Write', 'hooks': [{'type': 'command', 'command': 'python "%s" post "%s"' % (p, s3)}]}],
        }}), encoding='utf-8')
        c3 = dict(common, cwd=str(proj3), workspacePaths=[str(proj3)], hookEventName='PostToolUse')
        sys.path.insert(0, str(ROOT / 'engines' / 'claude'))
        import on_core_edit

        def last_seen():
            return json.loads(seen3.read_text(encoding='utf-8').splitlines()[-1]) if seen3.is_file() else {}

        core_file = str(ROOT / 'core' / 'README.md')
        call(dict(c3, stepIdx=1, toolCall={'id': 'e1', 'name': 'edit_file',
                                           'args': {'Path': core_file, 'Target': 'x', 'Replacement': 'x'}}), proj3)
        got = last_seen()
        results.append(('core を直す: edit_file を Edit として file_path 付きで渡し、写す仕組みが「写す」と判定する',
                        got.get('tool_name') == 'Edit' and got.get('tool_input', {}).get('file_path') == core_file
                        and on_core_edit.touches_core(got), str(got)[:200]))

        call(dict(c3, stepIdx=2, toolCall={'id': 'e2', 'name': 'write_file',
                                           'args': {'Path': core_file, 'Content': 'x', 'Overwrite': True}}), proj3)
        got = last_seen()
        results.append(('core を書く: write_file を Write として渡し、写す仕組みが「写す」と判定する',
                        got.get('tool_name') == 'Write' and on_core_edit.touches_core(got), str(got)[:200]))

        other = str(proj3 / 'memo.txt')
        call(dict(c3, stepIdx=3, toolCall={'id': 'e3', 'name': 'write_file',
                                           'args': {'Path': other, 'Content': 'x'}}), proj3)
        got = last_seen()
        results.append(('core の外を書く: 写す仕組みは「写さない」と判定する',
                        got.get('tool_input', {}).get('file_path') == other and not on_core_edit.touches_core(got), str(got)[:200]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    bad = 0
    for name, ok, detail in results:
        print('[%s] %s' % ('通った' if ok else '失敗', name))
        if not ok:
            bad += 1
            print('    ', detail.replace('\n', ' '))
    print('結果: 失敗 %d 件' % bad)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
