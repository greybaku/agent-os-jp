"""Agent OS を外すスクリプト (engines/install.py で入れた物を、入れる前の形に戻す)。

  python -X utf8 engines\\uninstall.py           … 何を戻す・消すかを見せるだけ (何も書かない)。することがあれば終わりの番号 1
  python -X utf8 engines\\uninstall.py --write   … 戻す
  python -X utf8 engines\\uninstall.py --ask     … 見せてから尋ね、y なら戻す (一番上の アンインストール.bat がこれを呼ぶ)
  --home DIR で外す先のホームを変えられる (試験用)

- install.py が最初に入れたときに控えた「入れる前の形」(~/.claude/backups/agent-os-install/manifest.json) のとおりに戻す。
  バックアップが無ければ (install.py で入れていない) 何もしない (戻す先が分からないため)。
- ~/.claude/settings.json はフックの欄 ("hooks") だけを入れる前の形に戻し、ほかの設定 (入れた後に足した許可など) は残す。
- 全体の教訓の候補 ~/.claude/lessons.md は、入れる前に無く、雛形のままなら消す。書き足してあれば残して知らせる。
- 入れた後に同期スクリプトが足したコピー (印のあるスキル・作業フォルダの .agents/ のコピー・手順書など) も消す。
- フックが動いて ~/.claude/hooks/ に書いた物 (RUNTIME_FILES) も、hooks のフォルダを入れたときに作ったなら消す。
- 戻す・消す前の中身は、すべて ~/.claude/backups/agent-os-uninstall/<時刻>/ に控える (外す作業も取り消せる)。
"""
import json
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build  # noqa: E402
import install  # noqa: E402

CLAUDE_MARK = 'この共通ルールは Agent OS の写しです'
# フックが動いたときに ~/.claude/hooks/ に書く物 (日本語チェックのフックの覚え・コピーと変換スクリプトの記録)
RUNTIME_FILES = ('.require_japanese_flagged.json', 'codex_bridge.log')


def read(p):
    return p.read_bytes() if p.is_file() else None


def marked(p, mark=build.NOTE_MARK):
    return p.is_file() and mark in p.read_text(encoding='utf-8', errors='replace')


def load_manifest(home):
    m = install.record_dir(home) / 'manifest.json'
    return json.loads(m.read_text(encoding='utf-8')) if m.is_file() else None


def settings_back(cur, orig):
    """settings.json の新しい中身: hooks 欄だけを入れる前の形にする。消すなら None"""
    data = json.loads(cur.decode('utf-8'))
    before = json.loads(orig.decode('utf-8')) if orig else {}
    if 'hooks' in before:
        data['hooks'] = before['hooks']
    else:
        data.pop('hooks', None)
    if not data and orig is None:
        return None
    if orig and data == before:
        return orig   # 入れる前と同じ中身なら、改行や書き方も入れる前のまま
    return (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def sweep_paths(home, projects_root=None):
    """入れた後に同期スクリプトが足したかもしれないコピー (印や中身で見分ける)"""
    out = []
    for engine, root, base in build.skill_roots(home):
        if root.is_dir():
            for d in sorted(root.iterdir()):
                if marked(d / 'SKILL.md'):
                    out += [f for f in sorted(d.rglob('*')) if f.is_file()]
    for proj in build.projects(Path(projects_root) if projects_root else build.PROJECTS_ROOT):
        sk = proj / '.agents' / 'skills'
        if sk.is_dir():
            for d in sorted(sk.iterdir()):
                if marked(d / 'SKILL.md'):
                    out += [f for f in sorted(d.rglob('*')) if f.is_file()]
        if marked(proj / '.agents' / 'rules' / 'agent-os.md'):
            out.append(proj / '.agents' / 'rules' / 'agent-os.md')
    proc = build.CORE / '手順'
    if proc.is_dir():   # 元と同じ中身か、同期スクリプトが書いた中身 (記録の指紋) の物だけ。その人の物は消さない
        known = build.procedure_ledger(home)
        for f in sorted(proc.rglob('*')):
            if f.is_file():
                rel = f.relative_to(proc).as_posix()
                dst = home / '.claude' / '手順' / rel
                if dst.is_file() and (dst.read_bytes() == f.read_bytes() or build.sha(dst.read_bytes()) == known.get(rel)):
                    out.append(dst)
    out.append(home / '.claude' / '手順' / build.PROCEDURE_LEDGER)
    if marked(home / '.claude' / 'CLAUDE.md', CLAUDE_MARK):
        out.append(home / '.claude' / 'CLAUDE.md')
    for p in (build.codex_home_of(home) / 'AGENTS.md', home / '.gemini' / 'config' / 'rules' / 'agent-os.md'):
        if marked(p):
            out.append(p)
    if marked(home / '.gemini' / 'config' / 'hooks.json', 'agy_bridge.py'):
        out.append(home / '.gemini' / 'config' / 'hooks.json')
    return [p for p in out if p.is_file()]


def plan(home, manifest, projects_root=None):
    """[(説明, パス,新しい中身 (bytes。None は消す) )] と [知らせ]"""
    rec = install.record_dir(home)
    lessons = home / '.claude' / 'lessons.md'
    acts, notes, seen = [], [], set()
    for e in manifest['files']:
        p = Path(e['path'])
        seen.add(str(p.resolve()))
        orig = (rec / 'files' / e['backup']).read_bytes() if e['backup'] else None
        cur = read(p)
        if cur == orig:
            continue
        if p == home / '.claude' / 'settings.json' and cur is not None:
            try:
                new = settings_back(cur, orig)
            except ValueError:
                notes.append('%s が読めない形なので触らない (フックの欄は手で外す)' % p)
                continue
            if new != cur:
                acts.append(('フックの欄を入れる前に戻す' if new else '消す (入れたときに作った物)', p, new))
        elif p == lessons:
            if orig is None and cur.replace(b'\r\n', b'\n') == install.LESSONS_TEMPLATE.encode('utf-8'):
                acts.append(('消す (雛形のまま)', p, None))
            elif cur is not None:
                notes.append('%s は書き足してあるので残す (要らなければ手で消す)' % p)
        elif orig is None:
            acts.append(('消す (入れたときに作った物)', p, None))
        else:
            acts.append(('入れる前の中身に戻す', p, orig))
    for p in sweep_paths(home, projects_root):
        if str(p.resolve()) not in seen:
            seen.add(str(p.resolve()))
            acts.append(('消す (入れた後にコピーした物)', p, None))
    hooks = home / '.claude' / 'hooks'
    if str(hooks) in manifest['dirs_created']:   # 入れる前から hooks があったなら、前からの記録かもしれないので残す
        for name in RUNTIME_FILES:
            p = hooks / name
            if p.is_file() and str(p.resolve()) not in seen:
                seen.add(str(p.resolve()))
                acts.append(('消す (フックが動いて書いた物)', p, None))
    return acts, notes


def removable_dirs(deleted, manifest, home, projects_root):
    """空なら片付けてよいフォルダ: 入れたときに新しくできたフォルダ (バックアップにある) と、Agent OS のコピーのフォルダ
    (スキルの置き場所の下の、印のあったスキルのフォルダ・作業フォルダの .agents の下)。入れる前からあったフォルダは入れない"""
    out = {Path(d) for d in manifest['dirs_created']}
    roots = [root for engine, root, base in build.skill_roots(home)]
    for p in deleted:
        for root in roots:
            if root in p.parents:
                out |= {d for d in p.parents if root in d.parents}
        if projects_root in p.parents:
            agents = projects_root / p.relative_to(projects_root).parts[0] / '.agents'
            if agents in p.parents:
                out |= {d for d in p.parents if d == agents or agents in d.parents}
    return sorted(out, key=lambda d: len(d.parts), reverse=True)


def main(argv=None, home=None, projects_root=None):
    argv = sys.argv[1:] if argv is None else argv
    if '--ask' in argv:
        return build.ask_then_write(main, argv, home=home, projects_root=projects_root)
    do_write = '--write' in argv
    if '--home' in argv:
        home = Path(argv[argv.index('--home') + 1])
    home = home or Path.home()
    manifest = load_manifest(home)
    if manifest is None:
        print('入れる前の形のバックアップ (%s) がありません。install.py --write で入れた物ではないので、何もしません。'
              % (install.record_dir(home) / 'manifest.json'))
        return 2
    print('入れる前の形: %s に控えた物 (Agent OS: %s)' % (manifest['made_at'], manifest['agent_os']))
    acts, notes = plan(home, manifest, projects_root)
    for desc, p, new in acts:
        print('%s%s: %s' % ('' if do_write else 'する: ', desc, p))
    for n in notes:
        print('残す: ' + n)
    if not do_write:
        if not acts:
            print('戻す物はありません。')
            return 0
        print('戻すときは --write を付けてください。')
        return 1

    stamp = time.strftime('%Y%m%d_%H%M%S')
    bk = home / '.claude' / 'backups' / 'agent-os-uninstall' / stamp
    (bk / 'files').mkdir(parents=True, exist_ok=True)
    index, deleted = [], []
    for i, (desc, p, new) in enumerate(acts):
        if p.is_file():
            name = '%04d_%s' % (i, p.name)
            shutil.copyfile(p, bk / 'files' / name)
            index.append({'path': str(p), 'backup': name})
        if new is None:
            if p.is_file():
                p.unlink()
            deleted.append(p)
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(new)
    (bk / 'index.json').write_text(json.dumps(index, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    pr = Path(projects_root) if projects_root else build.PROJECTS_ROOT
    for d in removable_dirs(deleted, manifest, home, pr):
        try:
            d.rmdir()   # 空のときだけ消える (バックアップのある ~/.claude は残る)
        except OSError:
            pass
    rec = install.record_dir(home)
    rec.rename(rec.with_name('agent-os-install.%s.done' % stamp))   # もう一度入れたら、そのときの形を新しく控える
    print('戻しました。戻す前の中身は %s に控えました。' % bk)
    return 0


if __name__ == '__main__':
    sys.exit(main())
