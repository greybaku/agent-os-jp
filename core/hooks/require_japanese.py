"""Claude の返答が日本語でなければ止めて、日本語で書き直させるフック。

元は Agent OS の core/hooks/ (一覧は core/hooks/hooks.json)。入出力は Claude Code の形で、Codex・Antigravity は変換スクリプトが形を直して呼ぶ。
使い方（同期スクリプトが作る ~/.claude/settings.json から呼ぶ）:
- Stop フック:       python require_japanese.py stop
    ターンの最後の返答が英語なら、終了をブロックして書き直させる。
- PreToolUse フック: python require_japanese.py pre-tool
    作業途中の経過報告が英語なら、そのツール実行を拒否して日本語で言い直させる。

判定方法:
- コードブロック・インラインコード・URL・パスなどを除いた本文で、
  日本語の文字（ひらがな・カタカナ・漢字）と英字の数を比べる。
- 英字が 15 文字以上あり、日本語の割合が 25% 未満なら「英語の返答」とみなす。
  （このプロジェクトの過去の返答では、日本語の返答は 51% 以上、英語の返答は 1% 以下だった）
- 無限ループ防止: Stop は書き直しを 1 回求めた後（stop_hook_active）は止めない。
  PreToolUse は同じメッセージを 2 回以上は指摘しない。
"""
import json
import os
import re
import sys

MIN_LATIN = 15
MIN_JP_RATIO = 0.25

JP = re.compile(r"[぀-ヿ㐀-鿿ｦ-ﾟ]")
LATIN = re.compile(r"[A-Za-z]")


def last_assistant_text(data: dict) -> str:
    """フック入力から最後の返答の本文を取り出す。"""
    msg = data.get("last_assistant_message")
    if isinstance(msg, str) and msg.strip():
        return msg
    if isinstance(msg, dict):
        texts = [c.get("text", "") for c in msg.get("content", []) if isinstance(c, dict) and c.get("type") == "text"]
        if any(t.strip() for t in texts):
            return "\n".join(texts)

    path = data.get("transcript_path")
    if not path:
        return ""
    last = ""
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if entry.get("type") != "assistant":
                    continue
                content = (entry.get("message") or {}).get("content")
                if isinstance(content, str):
                    texts = [content]
                elif isinstance(content, list):
                    texts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
                else:
                    texts = []
                text = "\n".join(t for t in texts if t.strip())
                if text:
                    last = text
    except OSError:
        return ""
    return last


def strip_non_prose(text: str) -> str:
    """言語判定に関係ない部分（コード・URL・パス・リンク先）を取り除く。"""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)       # コードブロック
    text = re.sub(r"`[^`\n]*`", " ", text)                    # インラインコード
    text = re.sub(r"\]\([^)]*\)", "]", text)                  # Markdown リンクの URL 部分
    text = re.sub(r"https?://\S+", " ", text)                 # URL
    text = re.sub(r"[A-Za-z]:[\\/][^\s]*", " ", text)          # Windows パス
    text = re.sub(r"(?:\.{0,2}/)?(?:[\w.-]+/)+[\w.-]+", " ", text)  # 相対パス
    return text


def judge(text: str):
    prose = strip_non_prose(text)
    jp = len(JP.findall(prose))
    latin = len(LATIN.findall(prose))
    ratio = jp / (jp + latin) if (jp + latin) else 1.0
    is_english = latin >= MIN_LATIN and ratio < MIN_JP_RATIO
    return is_english, jp, latin, ratio


# 2026-12-09: 元を Agent OS の core/hooks/ に移した。指摘済みの記録は前と同じ ~/.claude/hooks/ に置く (動いている途中の物で、git に入れない)
STATE_FILE = os.path.join(os.path.expanduser("~"), ".claude", "hooks", ".require_japanese_flagged.json")


def last_text_entry(path: str):
    """トランスクリプトから、最後に本文を含むアシスタントのエントリ（uuid, 本文）を返す。"""
    found = (None, "")
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if entry.get("type") != "assistant":
                    continue
                content = (entry.get("message") or {}).get("content")
                if not isinstance(content, list):
                    continue
                text = "\n".join(c.get("text", "") for c in content
                                 if isinstance(c, dict) and c.get("type") == "text")
                if text.strip():
                    found = (entry.get("uuid") or entry.get("message", {}).get("id"), text)
    except OSError:
        pass
    return found


def pre_tool(data: dict) -> int:
    """作業途中の経過報告が英語なら、ツール実行を拒否して日本語で言い直させる。"""
    path = data.get("transcript_path")
    if not path:
        return 0
    uid, text = last_text_entry(path)
    if not uid or not text:
        return 0
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            flagged = json.load(f)
    except (OSError, ValueError):
        flagged = []
    if uid in flagged:
        return 0  # 指摘済みのメッセージは 2 回目は止めない
    is_english, jp, latin, ratio = judge(text)
    if not is_english:
        return 0
    flagged = (flagged + [uid])[-300:]
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(flagged, f)
    except OSError:
        pass
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                "直前の経過報告が英語になっています（日本語の文字の割合 "
                f"{ratio:.0%}）。ユーザーのルールにより、経過報告も含めて必ず日本語（です・ます調）で書く必要があります。"
                "直前の報告を日本語で言い直してから、同じツールをもう一度実行してください。"
            ),
        }
    }, ensure_ascii=True))
    return 0


def main():
    # Windows の既定 (cp932) ではなく UTF-8 で読む（日本語の判定がずれないように）
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except ValueError:
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "pre-tool":
        return pre_tool(data)
    if data.get("stop_hook_active"):
        return 0  # 一度書き直しを求めた後は止めない（無限ループ防止）
    text = last_assistant_text(data)
    if not text:
        return 0
    is_english, jp, latin, ratio = judge(text)
    if is_english:
        print(json.dumps({
            "decision": "block",
            "reason": (
                "最後の返答が英語になっています（日本語の文字の割合 "
                f"{ratio:.0%}）。ユーザーのルールにより、返答は必ず日本語（です・ます調）で書く必要があります。"
                "直前の返答と同じ内容を、日本語で書き直して送ってください。"
                "コマンドやコード、ファイル名はそのままで構いません。"
            ),
        }, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
