"""配る形の書き出し (ほかの人が入れる形の段階 5。資料/設計/ほかの人が入れる.md)。

git で持っているファイルのうち、配る物だけを別のフォルダへ写す。今のリポジトリの記録 (経緯とパス) は外へ出さない。
  python -X utf8 engines\\export.py --to DIR           … 何を写すかと、個人の事が混ざっていないかを見るだけ
  python -X utf8 engines\\export.py --to DIR --write   … 写す
書き出し先は、無いフォルダ・空のフォルダ・前に書き出した印 (.agent-os-export) のあるフォルダだけ。
印のあるフォルダでは、.git の下を残して、配る物にない物を消す (別のリポジトリとして commit し続けられるように)。
配る物の中に、この PC の人の名前・ホームの名前・GitHub のアカウント・作業フォルダの名前が入っていたら、何も写さない。
鍵・トークン・証明書の秘密鍵の形 (core/hooks/secret_guard.py で探す) があっても、何も写さない (値は出さない)。
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'core' / 'hooks'))
import secret_guard  # noqa: E402

ROOT = build.ROOT
MARK = '.agent-os-export'
# 配らない物: 作った人の作業の経緯・この人だけのルール・この人の環境だけのツールと、その試験
EXCLUDE = {
    'HANDOFF.md',
    'core/rules/personal.md',
    'engines/backup_drive.py', 'tests/backup_drive_test.py',   # 作った人の Google ドライブへのバックアップ
    'engines/move_to_agents.ps1', 'engines/rename_project.ps1',  # 作った人のフォルダの整理のツール
    'tests/codex_bridge_test.py',   # 作った人の本物の作業フォルダのフックを使う
    'engines/public_check.py', 'tests/public_check_test.py', '.githooks/pre-push',   # 公開用が古くなっていないかを見る (元の側だけで使う)
}
EXCLUDE_DIRS = ('資料/',)


def git(args, root=ROOT):
    r = subprocess.run(['git', '-C', str(root)] + args, capture_output=True, text=True, encoding='utf-8')
    return r.stdout if r.returncode == 0 else ''


def export_files(root=ROOT):
    """配る物 (root からのパス、/ 区切り) の一覧"""
    out = []
    for line in git(['-c', 'core.quotepath=off', 'ls-files'], root).splitlines():
        rel = line.strip().strip('"')
        if rel and rel not in EXCLUDE and not rel.startswith(EXCLUDE_DIRS) and (root / rel).is_file():
            out.append(rel)
    return sorted(out)


REMOVED = '.agent-os-removed'   # 前の版にあって今は消した配る物の一覧 (新しい版を上書きで展開したときに、入れるスクリプトが残りを消す)


def removed_files(root=ROOT):
    """git の記録で消したことがあり、今は無い配る物 (root からのパス、/ 区切り) の一覧"""
    gone = {l.strip().strip('"') for l in git(['-c', 'core.quotepath=off', 'log', '--no-renames', '--diff-filter=D',
                                               '--name-only', '--pretty=format:'], root).splitlines()}
    now = {l.strip().strip('"') for l in git(['-c', 'core.quotepath=off', 'ls-files'], root).splitlines()}
    return sorted(r for r in gone - now if r and r not in EXCLUDE and not r.startswith(EXCLUDE_DIRS))


def personal_patterns(root=ROOT, home=None, projects_root=None):
    """配る物に入っていてはいけない言葉 (小文字)。この PC の人から集める"""
    home = Path(home or Path.home())
    words = {home.name}
    for key in ('user.name', 'user.email'):
        words.add(git(['config', key], root).strip())
    m = re.search(r'github\.com[:/]([^/]+)/', git(['remote', 'get-url', 'origin'], root))
    if m:
        words.add(m.group(1))
    pr = Path(projects_root or build.PROJECTS_ROOT)
    if pr.is_dir() and pr.resolve() != ROOT.parent.resolve():   # projects/ がある形のときだけ (無いと Agent OS の隣の物を全部拾う)
        words |= {d.name for d in pr.iterdir() if d.is_dir() and not d.name.startswith('.')}
    return sorted(w.lower() for w in words if w and len(w) >= 3)


def github_account(root=ROOT):
    """origin の GitHub のアカウントの名前 (小文字。無ければ空)"""
    m = re.search(r'github\.com[:/]([^/]+)/', git(['remote', 'get-url', 'origin'], root))
    return m.group(1).lower() if m else ''


def scan(root, rels, patterns, account=''):
    """[(パス, 言葉)]。ファイルの名前と中身の両方を見る。
    LICENSE の中の GitHub のアカウントの名前 (account) だけは、権利を持つ人の名前なので通す (本名・メールは通さない)"""
    hits = []
    for rel in rels:
        text = (rel + '\n' + (root / rel).read_bytes().decode('utf-8', errors='ignore')).lower()
        hits += [(rel, w) for w in patterns if w in text and not (rel == 'LICENSE' and account and w == account)]
    return hits


def target_ok(dst):
    dst = Path(dst)
    return not dst.exists() or (dst.is_dir() and (not any(dst.iterdir()) or (dst / MARK).is_file()))


def write_export(dst, rels, root=ROOT, removed=()):
    dst = Path(dst)
    dst.mkdir(parents=True, exist_ok=True)
    keep = set(rels) | {MARK, REMOVED}
    for p in sorted(dst.rglob('*'), reverse=True):   # 配る物にない物を消す (.git の下は残す)
        rel = p.relative_to(dst).as_posix()
        if rel == '.git' or rel.startswith('.git/'):
            continue
        if p.is_file() and rel not in keep:
            p.unlink()
        elif p.is_dir() and not any(p.iterdir()):
            p.rmdir()
    for rel in rels:
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / rel, dst / rel)
    (dst / MARK).write_text('この中身は Agent OS の engines/export.py が書き出した物です。直すときは元のリポジトリを直して書き出し直します。\n',
                            encoding='utf-8')
    (dst / REMOVED).write_text(''.join(r + '\n' for r in removed), encoding='utf-8')


def main(argv=None, root=ROOT, home=None, projects_root=None):
    argv = sys.argv[1:] if argv is None else argv
    if '--to' not in argv or argv.index('--to') + 1 >= len(argv):
        print('書き出し先を --to DIR で指定してください。')
        return 2
    dst = Path(argv[argv.index('--to') + 1])
    do_write = '--write' in argv
    rels = export_files(root)
    print('配る物 %d 個 → %s' % (len(rels), dst))
    print('外す物: %s と %s の下' % ('・'.join(sorted(EXCLUDE)), '・'.join(EXCLUDE_DIRS)))
    if git(['status', '--porcelain'], root).strip():
        print('注意: commit されていない変更があります。今のファイルの中身をコピーします。')
    removed = removed_files(root)
    pats = personal_patterns(root, home, projects_root)
    hits = scan(root, rels, pats, github_account(root)) + [(REMOVED, w) for w in pats if w in '\n'.join(removed).lower()]
    if hits:
        for rel, w in hits:
            print('個人の事が入っている: %s (「%s」)' % (rel, w))
        print('直してから書き出し直してください。何もコピーしていません。')
        return 1
    print('個人の事は見つかりませんでした。')
    secrets = [(rel, ln, k) for rel in rels for ln, k in secret_guard.scan_file(root / rel)]
    if secrets:
        for rel, ln, k in secrets:
            print('鍵・トークンの形がある: %s (%s。値は出しません)' % (secret_guard.where(rel, ln), k))
        print('鍵を外してから書き出し直してください。何もコピーしていません。')
        return 1
    print('鍵・トークンの形は見つかりませんでした。')
    if not target_ok(dst):
        print('%s は空でなく、前に書き出した印 (%s) もないのでコピーしません。' % (dst, MARK))
        return 2
    if not do_write:
        print('写すときは --write を付けてください。')
        return 0
    write_export(dst, rels, root, removed)
    print('写しました。別のリポジトリにするときは、そのフォルダで git init して commit します (公開するかは自分で決める)。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
