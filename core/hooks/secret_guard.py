"""鍵・証明書・トークンを外へ出さないフック (共通ルール「安全性と確認」。細目は ~/.claude/手順/鍵と証明書.md)。

見つけた値は、どの形でも画面・返事・ログに出さない (ファイル名・行・種類だけを出す)。

1. フック (ツールを使う前。Claude Code の PreToolUse の形。Codex・Antigravity は変換スクリプトが形を直して呼ぶ)
   - Read・Grep で鍵のファイル (.env・*.pem・*.key・id_rsa など) を開こうとしたら止める
   - シェル (Bash・PowerShell) で鍵のファイルを読む・写す・送る命令 (cat・type・Get-Content・cp・curl など) を止める
   - シェルの git commit の前に、commit に入る中身を探し、鍵の形があれば止める
   - Edit・Write で、本物の形の鍵 (sk-ant-…・ghp_…・PRIVATE KEY など) を書き込もうとしたら止める
2. スクリプトから (engines/backup_drive.py・engines/export.py が import して使う)
   - scan_file(パス) / scan_text(文) → [(行, 種類)]
3. 手で動かす
   python -X utf8 secret_guard.py --scan パス…      … ファイル・フォルダを探して一覧にする (見つかれば 1 で終わる)
   python -X utf8 secret_guard.py --staged [リポジトリ] … commit に入る中身を探す (git の pre-commit から呼ぶ)

鍵でない物をフックが鍵と見たときは、その行に「agent-os: not-a-secret」と書いておけば飛ばす。
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ALLOW_MARK = 'agent-os: not-a-secret'

# 本物の形の鍵 (形だけで鍵と分かる物)
STRONG = [
    ('Anthropic の API キー', re.compile(r'\bsk-ant-[A-Za-z0-9_\-]{20,}')),
    ('OpenAI の API キー', re.compile(r'\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_\-]{32,}')),
    ('GitHub のトークン', re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})')),
    ('Google の API キー', re.compile(r'\bAIza[0-9A-Za-z_\-]{35}\b')),
    ('Slack のトークン', re.compile(r'\bxox[abposr]-[A-Za-z0-9\-]{10,}')),
    ('AWS のアクセスキー', re.compile(r'\b(?:AKIA|ASIA)[0-9A-Z]{16}\b')),
    ('Stripe の秘密キー', re.compile(r'\b[rs]k_live_[0-9A-Za-z]{20,}')),
]
# 名前が鍵らしい設定に、文字の値が入っている物
_NAME = r'[A-Za-z0-9_.\-]*(?:api[_\-]?key|secret|token|passw(?:or)?d|private[_\-]?key|access[_\-]?key|client[_\-]?secret)[A-Za-z0-9_.\-]*'
ASSIGN = [
    re.compile(r'(?i)["\']?(' + _NAME + r')["\']?\s*[:=]\s*["\']([^"\'\s]{12,})["\']'),          # key = "値"・"key": "値"
    re.compile(r'(?im)^\s*(?:export\s+|\$env:)?(' + _NAME + r')\s*=\s*([^\s#"\'$%<{]{12,})\s*$'),  # .env の KEY=値
]
PEM_HEAD = re.compile(r'-----BEGIN [A-Z0-9 ]*PRIVATE KEY( BLOCK)?-----')
PEM_BODY = re.compile(r'^[A-Za-z0-9+/=]{40,}$')                  # 秘密鍵の本体の行 (見出しだけの見本は鍵と見ない)
_PLACEHOLDER = re.compile(r'(?i)your|example|dummy|sample|placeholder|changeme|xxxx|\*\*\*|\.\.\.|<|>|\$\{|\$\(|^\$|^%|test|fake|redacted')

# 鍵のファイルの名前
SECRET_NAME = re.compile(r'(?i)^(?:\.env(?:\..+)?|.+\.(?:pem|key|p12|pfx|jks|keystore|ppk)|(?:id|.+)_(?:rsa|dsa|ecdsa|ed25519)(?:_key)?'
                         r'|keystore\.properties|auth\.json|credentials(?:\.json)?|\.netrc|_netrc|\.pypirc|\.sandbox-secrets)$')
NOT_SECRET_NAME = re.compile(r'(?i)^\.env\.(?:example|sample|template|dist|defaults?)$')


def is_secret_name(path):
    name = Path(str(path).strip('"\'')).name
    return bool(SECRET_NAME.match(name)) and not NOT_SECRET_NAME.match(name)


def _looks_real(value):
    if _PLACEHOLDER.search(value) or re.search(r'[/\\()]', value):   # パス・式 (token_urlsafe(12) など)
        return False
    if any(all(ord(value[i + j + 1]) == ord(value[i + j]) + 1 for j in range(4)) for i in range(len(value) - 4)):
        return False                             # ABCDE・23456 のような文字の並び (使う文字の一覧)
    if len(set(value)) < 6:                     # aaaaaaaa・12341234 など
        return False
    return bool(re.search(r'[A-Za-z]', value) and re.search(r'[0-9]', value)) or len(value) >= 24


def scan_line(line, strong_only=False, next_line=''):
    """1 行の中の鍵の種類 (無ければ None)。値は返さない。next_line は秘密鍵の見出しの次の行を見るため"""
    if ALLOW_MARK in line:
        return None
    m = PEM_HEAD.search(line)
    if m:
        rest = re.split(r'\\n|\s', line[m.end():].strip())
        if PEM_BODY.match(next_line.strip()) or any(PEM_BODY.match(x) for x in rest if x):
            return '秘密鍵 (PRIVATE KEY)'
    for kind, rx in STRONG:
        if rx.search(line):
            return kind
    if strong_only:
        return None
    for rx in ASSIGN:
        m = rx.search(line)
        if m and _looks_real(m.group(2)):
            return '鍵らしい名前の設定 (%s)' % m.group(1)
    return None


def scan_text(text, strong_only=False):
    out = []
    lines = text.splitlines()
    for i, line in enumerate(lines, 1):
        kind = scan_line(line, strong_only, lines[i] if i < len(lines) else '')
        if kind:
            out.append((i, kind))
    return out


def scan_file(path):
    """[(行, 種類)]。鍵のファイルの名前なら中身を見ずに [(0, 種類)]"""
    p = Path(path)
    if is_secret_name(p):
        return [(0, '鍵のファイル (%s)' % p.name)]
    try:
        data = p.read_bytes()
    except OSError:
        return []
    if b'\0' in data[:4096]:
        return []
    return scan_text(data.decode('utf-8', errors='ignore'))


def scan_paths(paths):
    hits = []
    for root in paths:
        r = Path(root)
        files = [r] if r.is_file() else sorted(p for p in r.rglob('*') if p.is_file() and '.git' not in p.parts)
        for f in files:
            hits += [(f, ln, kind) for ln, kind in scan_file(f)]
    return hits


def where(f, ln):
    return '%s:%d' % (f, ln) if ln else str(f)


# ---------------------------------------------------------------- git commit の前

def _git(args, cwd):
    r = subprocess.run(['git'] + args, cwd=cwd, capture_output=True, encoding='utf-8', errors='replace')
    return r.stdout if r.returncode == 0 else ''


def scan_diff(diff):
    """git diff の足した行だけを探す → [(ファイル, 行, 種類)]"""
    hits, f, n = [], None, 0
    lines = diff.splitlines()
    for idx, line in enumerate(lines):
        if line.startswith('+++ '):
            f = line[6:] if line.startswith('+++ b/') else None
        elif line.startswith('@@'):
            m = re.search(r'\+(\d+)', line)
            n = int(m.group(1)) if m else 0
        elif f and line.startswith('+'):
            nxt = lines[idx + 1] if idx + 1 < len(lines) else ''
            kind = scan_line(line[1:], next_line=nxt[1:] if nxt.startswith('+') else '')
            if kind:
                hits.append((f, n, kind))
            n += 1
        elif f and not line.startswith('-'):
            n += 1
    return hits


def scan_commit(cwd, include_unstaged=False):
    """commit に入る中身 (足すファイルの名前と、足した行) を探す"""
    names = _git(['diff', '--cached', '--name-only', '--diff-filter=AMR'], cwd).splitlines()
    diffs = _git(['diff', '--cached', '-U0', '--no-color', '--no-ext-diff'], cwd)
    if include_unstaged:                         # git commit -a は、今変えてある追いかけ中のファイルも入る
        names += _git(['diff', '--name-only', '--diff-filter=AMR'], cwd).splitlines()
        diffs += '\n' + _git(['diff', '-U0', '--no-color', '--no-ext-diff'], cwd)
    hits = [(n, 0, '鍵のファイル (%s)' % Path(n).name) for n in names if is_secret_name(n)]
    return hits + [h for h in scan_diff(diffs) if not is_secret_name(h[0])]


# ---------------------------------------------------------------- フック

# 命令が始まる所: 先頭・かっこ ( { ` の後・PowerShell の代入の後・xargs や find -exec の後・bash -c や powershell -Command の中。
# その後ろに sudo・then・do・VAR=値 などが付いていてもよい (2026-12-21 Codex が if (…) { Get-Content .env } で読めたため広げた)
_START = (r'(?:^|[({`]|\$[\w:.]+\s*\+?=|\bxargs\b(?:\s+-\S+(?:\s+(?:\d+|\{\}))?)*\s|\s-exec(?:dir)?\s|\s(?:-l?c|-command|/c)\s+["\']?)\s*'
          r'(?:(?:sudo|env|then|do|else|elif|if|while|until|!|time|exec|command|nohup|return)\s+|\w+=\S*\s+)*')
READ_VERB = re.compile(r'(?i)' + _START + r'(?:cat|tac|type|more|less|head|tail|get-content|gc|sed|awk|grep|egrep|rg|findstr'
                       r'|select-string|sls|strings|xxd|od|hexdump|format-hex|base64|certutil|openssl|python[0-9.]*|py|node|perl|ruby'
                       r'|cut|sort|uniq|dd|diff|cp|copy|copy-item'
                       r'|cpi|mv|move|move-item|scp|rsync|curl|wget|invoke-webrequest|iwr|invoke-restmethod|irm|import-csv|nl|bat)(?:\.exe)?\b')
DOTNET_READ = re.compile(r'(?i)\b(?:ReadAll(?:Text|Lines|Bytes)|ReadLines|OpenText|OpenRead|StreamReader)\b')   # [IO.File]::ReadAllText(…) など
STDIN_FROM = re.compile(r'(?<!<)<(?![<(])\s*["\']?([^\s"\'<>|;&)]+)')                                           # … < .env
PIPE_READ = re.compile(r'(?i)^\s*(?:%\s*\{\s*|foreach-object\s*\{\s*)?(?:get-content|gc|xargs)\b')               # ls .env | Get-Content
_ASSIGN = re.compile(r'(?:^|[\s;{(])\$?(\w+)\s*=\s*([^;\n|&]+)')                                               # $f = '.env'
_FOR_IN = re.compile(r'(?i)\b(?:for|foreach)\s*\(?\s*\$?(\w+)\s+in\s+([^;\n)]+)')                               # for f in .env a.txt
GIT_COMMIT = re.compile(r'\bgit\b((?:\s+-[Cc]\s+(?:"[^"]*"|\'[^\']*\'|\S+))*)\s+commit\b([^\n;&|]*)')


def _tokens(command):
    return [t for t in re.split(r'[\s|;&<>=\'"(),`{}]+', command) if t]


def _secret_tokens(text):
    return [t for t in _tokens(text) if is_secret_name(t)]


def secret_reads(command):
    """命令が読む・写す・送る形で触っている、鍵のファイル名の一覧。読む命令より後ろに名前があるときだけ数える
    (あるかを確かめてから別のファイルを読む命令や、説明の文は止めない)"""
    found = []
    held = {}   # 鍵のファイル名を入れた変数: 名前 → ファイル名
    for rx in (_ASSIGN, _FOR_IN):
        for m in rx.finditer(command):
            names = _secret_tokens(m.group(2))
            if names and not READ_VERB.match(m.group(2)):
                held[m.group(1).lower()] = names[0]
    for part in re.split(r'\n|\|\||;|&&?', command):
        piped = []   # | の左側に出てきた鍵のファイル名
        for seg in part.split('|'):
            if '.gitignore' in seg:   # .gitignore の中の名前を確かめる命令は止めない
                continue
            m = READ_VERB.search(seg) or DOTNET_READ.search(seg)
            if m:
                rest = seg[m.end():]
                found += _secret_tokens(rest)
                found += [held[v.lower()] for v in re.findall(r'\$\{?(\w+)', rest) if v.lower() in held]
            found += [t for t in STDIN_FROM.findall(seg) if is_secret_name(t)]
            if piped and PIPE_READ.search(seg):
                found += piped
            piped += _secret_tokens(seg)
    return sorted(set(found))


def _commit_dir(command, m, cwd):
    c = re.search(r'-C\s+("[^"]*"|\'[^\']*\'|\S+)', m.group(1) or '')
    if c:
        return str(Path(cwd or '.') / c.group(1).strip('"\''))
    d = re.findall(r'(?:^|[;&]\s*)(?:cd|Set-Location|sl|pushd)\s+("[^"]*"|\'[^\']*\'|[^\s;&]+)', command[:m.start()])
    if d:
        return str(Path(cwd or '.') / d[-1].strip('"\''))
    return cwd or None


def check_tool(data):
    """止める理由 (止めないなら None)"""
    tool = data.get('tool_name') or ''
    inp = data.get('tool_input') or {}
    cwd = data.get('cwd')
    if tool in ('Read', 'Grep', 'NotebookRead'):
        for key in ('file_path', 'path', 'notebook_path'):
            p = inp.get(key)
            if isinstance(p, str) and is_secret_name(p):
                return ('%s は鍵・証明書のファイル (の形の名前) なので、中身を読みません。'
                        'あるかを確かめるだけなら Glob か ls を使い、中身が要るときはユーザーに伝えて相談してください。' % p)
        return None
    if tool in ('Bash', 'PowerShell'):
        command = inp.get('command') or ''
        if not isinstance(command, str):
            return None
        secrets = secret_reads(command)
        if secrets:
            return ('この命令は鍵・証明書のファイル (%s) を読む・写す・送る形なので止めました。'
                    'ファイルがあるかだけなら Test-Path・ls・git check-ignore を使ってください。'
                    '中身が本当に要るときは、値を出さずに済む方法をユーザーと相談してください。' % '・'.join(secrets))
        for m in GIT_COMMIT.finditer(command):
            opts = m.group(2) or ''
            all_flag = bool(re.search(r'(?:^|\s)(?:--all|-[a-zA-Z]*a[a-zA-Z]*)\b', opts))
            hits = scan_commit(_commit_dir(command, m, cwd), include_unstaged=all_flag)
            if hits:
                return ('commit に鍵・証明書の形の物が入っています (値は出しません): %s。'
                        'commit から外し (git restore --staged)、鍵のファイルなら .gitignore に足してください。'
                        '鍵でない物を見間違えたなら、その行に「%s」と書けば飛ばします。どれもユーザーに伝えてから進めてください。'
                        % ('、'.join(where(f, ln) + ' ' + k for f, ln, k in hits[:10]), ALLOW_MARK))
        return None
    if tool in ('Write', 'Edit', 'MultiEdit'):
        texts = [inp.get('content'), inp.get('new_string')] + [e.get('new_string') for e in inp.get('edits') or [] if isinstance(e, dict)]
        for t in texts:
            if isinstance(t, str):
                hits = scan_text(t, strong_only=True)
                if hits:
                    return ('書き込もうとしている中身に、本物の形の鍵 (%s) があります。鍵はコードや資料に書き込まず、'
                            '環境変数か鍵の金庫から読む形にしてください (~/.claude/手順/鍵と証明書.md)。' % hits[0][1])
    return None


def hook_main():
    try:
        data = json.loads(sys.stdin.buffer.read().decode('utf-8', 'replace'))
    except ValueError:
        return 0
    reason = check_tool(data)
    if reason:
        print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
                                                 'permissionDecisionReason': reason}}, ensure_ascii=True))
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == '--scan':
        hits = scan_paths(argv[1:] or ['.'])
        for f, ln, kind in hits:
            print('鍵の形: %s (%s)' % (where(f, ln), kind))
        print('鍵の形 %d 件 (値は出していません)' % len(hits))
        return 1 if hits else 0
    if argv and argv[0] == '--staged':
        hits = scan_commit(argv[1] if len(argv) > 1 else os.getcwd())
        for f, ln, kind in hits:
            print('鍵の形: %s (%s)' % (where(f, ln), kind))
        if hits:
            print('commit を止めました。鍵を commit から外すか、鍵でなければその行に「%s」と書いてください。' % ALLOW_MARK)
            return 1
        return 0
    return hook_main()


if __name__ == '__main__':
    sys.exit(main())
