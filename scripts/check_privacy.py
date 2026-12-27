"""Offline preflight. Run before each commit and before sharing a commit range.

    python -B scripts/check_privacy.py
    python -B scripts/check_privacy.py --range origin/main..HEAD

Check staged blobs, or commit metadata and new file versions in the explicit range.
No checkout, hooks, filters, external diff, network, or reading local data files.
This guard supplements manual review. It cannot identify every personal fact.
"""
from pathlib import Path
import os
import re
import subprocess
import sys
import unicodedata


ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 8 * 1024 * 1024
MAX_COMMIT_BYTES = 1024 * 1024
DIFF = ("--raw", "-z", "--no-abbrev", "--no-renames", "--no-relative",
        "--no-ext-diff", "--no-textconv", "--ignore-submodules=none")
OID = re.compile(rb"(?:[0-9a-f]{40}|[0-9a-f]{64})")
IDENTITY = re.compile(r"(author|committer) ([^<>]+) <([^<>]+)> -?\d+ [+-]\d{4}")
NOREPLY = re.compile(
    r"(?ai)(?<![\w.+\[\]-])(?:noreply@github\.com|"
    r"(?:\d+\+)?[a-z0-9][a-z0-9-]{0,38}(?:\[bot\])?@users\.noreply\.github\.com)(?![\w.+-])")
PARAMETER_LINK = re.compile(r"(?i)https?://[^\s?#<>]{1,2048}[?#][^\s<>]")
EMAIL = re.compile(r"(?i)[\w.+-]@[\w.-]+\.[a-z]{2,}\b")
ROOT_FILES = frozenset("""
    .gitattributes .gitignore agents.md changelog.md readme.md server.py desktop.py
    desktop_browser.py desktop_diary.py desktop_companion.py desktop_reminders.py
    desktop_tray.py requirements-desktop.txt
""".split())
# New datasets require their own review. Existing entries are public references,
# never dates, individual users, exports or arbitrary renamed JSON and CSV files.
DATA = frozenset("""
    chinese_dishes_reference.json diet_patterns.json exercises.json foods.json
    micronutrient_reference.csv nutrition_reference.csv nutrition_reference_source.json
    performance_leaderboards.json research_dishes_reference.json
""".split())
SOURCE = {
    "backend": {"py", "md"},
    "frontend": {"js", "css", "html", "svg", "md"},
    "integrations": {"md", "mjs", "ts", "py", "json", "yaml", "yml"},
    "scripts": {"py", "ps1", "mjs", "md"},
    "tests": {"py", "js", "mjs", "ts", "json", "md", "txt"},
    "docs": {"md", "svg", "txt"},
    "skills": {"md", "py", "yaml", "yml", "json"},
    ".github": {"md", "yaml", "yml"},
}
BLOCKED = frozenset("""
    cache test-results node-modules venv pycache database storage backup backups
    user-data userdata profile-data exports uploads logs temp tmp media photos albums
    videos secrets credentials private private-site bytime-private-site training-recommender
    appdata desktop-release webview dist build drizzle sites-checkout bytime-site
    local-data diary-backup diary-export app-data
""".split())
PRIVATE_NAME = re.compile(
    r"(?:^|[._-])(?:env|credentials?|id_(?:rsa|ed25519|ecdsa|dsa)|secrets?|private[._-]?key|cookies?|"
    r"session(?:[._-]?storage)?|bytime-codex|personal|private|diary[._-]?export|sqlite3?|db|pem|"
    r"auth[._-]?token|api[._-]?key|passw(?:or)?d|token|wallet|keystore|"
    r"p12|pfx|key|kdbx|bak|log|zip|tar|gz|"
    r"mp4|mov|webm|avi|jpg|jpeg|png|gif|heic|webp|raw|psd|docx?|xlsx?|pdf)(?:[._-]|$)"
)
SYNTHETIC_HOSTS = {"synthetic.example", "sample.invalid", "sample", "example", "other", "x"}
FULLWIDTH = {n: n-0xFEE0 for n in range(0xFF01, 0xFF5F)}
FULLWIDTH[0x3000] = ord(" ")
SIGNALS = {
    "私钥或凭据": re.compile(
        r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|\b(?:sk[-_][A-Za-z0-9_-]{16,}|"
        r"gh[pours]_[A-Za-z0-9_]{16,}|github_pat_[A-Za-z0-9_]{16,}|glpat-[\w-]{15,}|"
        r"(?:AKIA|ASIA)[A-Z0-9]{16}|AIza[\w-]{30,}|xox[baprs]-[\w-]{16,}|"
        r"eyJ[\w-]{10,}\.[\w-]{8,}\.[\w-]{12,})", re.ASCII),
    "认证字段": re.compile(
        r"(?i)\b(?:bearer|basic)[ \t]+[\w+/=.~-]{12,}|"
        r"""(?ix:\b(?:\w*[_-])?(?:api[_-]?key|secret|password|passwd|private[_-]?key|"""
        r"""client[_-]?secret|secret[_-]?(?:access[_-]?)?key|(?:access[_-]?|refresh[_-]?)token|session[_-]?id)\b["']?"""
        r"""\s*[:=]\s*(?:["'][^\s'"][^'"\r\n]{7,}["']|[\w+/~-]{18,}(?![\w./~-])))|"""
        r"""\b(?:token|ticket|cookie)["']?\s*[:=]\s*["'][\w+/=.?~-]{16,}["']"""),
    "凭据值或会话头": re.compile(
        # Bound field prefixes, including camelCase service names. Bare values
        # must terminate like literals, not a function call or object lookup.
        r"""(?i)(?:\b[a-z0-9_]{0,48}(?:(?:api|session)[_-]?key|client[_-]?secret|"""
        r"""(?:access|refresh|api|id|auth|github|gitlab|bytime)[_-]?token)"""
        r"""|\btoken|密钥|秘钥|密匙|令牌)["']?[ \t]*[:=][ \t]*"""
        r"""(?:["'\x60][^\s'"\x60][^'"\x60\r\n]{7,}["'\x60]|[\w+/~-][\w+/=~-]{15,}(?=$|[\s,;}\]]))|"""
        r"""\bauthorization["']?[ \t]*:[ \t]*["']?(?:token|apikey|api-key)[ \t]+[\w+/=.~-]{8,}|"""
        r"""\b(?:set-)?cookie["']?[ \t]*:[ \t]*["']?(?:[^\r\n'"]{0,512};[ \t]*)?[\w.-]{1,128}=[^\s;"']{8,}"""),
    "网址中的凭据或临时连接": re.compile(
        # Bound the URI scheme length. A long hyphenated string otherwise
        # tries the whole remaining suffix at each word boundary.
        r"(?i)\b[a-z][a-z0-9+.-]{0,31}://[^\s/@:<>'\"]+:[^\s/@<>'\"]+@|"
        r"[?#&](?:(?:access|id|refresh|auth)[_-]?token|api[_-]?key|token|sig|x-amz-signature|"
        r"code|login|ticket|invitation)=[^\s&#'\"]{8,}|"
        r"/sync/browser#\d+\.[a-f0-9]{24,}"),
    "个人目录或联系方式": re.compile(
        r"(?i)(?:\b[a-z]:[/\\]+users|/(?:users|home))[/\\]+[\w.-]+|"
        r"(?<![a-z0-9_-])(?:\+?86[ -]?)?1[3-9]\d[ -]?\d{4}[ -]?\d{4}(?![a-z0-9_-])|"
        r"\b[\w.+-]{1,80}@(?!(?:example\.(?:com|org|net)|[\w.-]+\.invalid)\b)[\w.-]+\.[a-z]{2,}\b"),
    "媒体或大型附件": re.compile(
        r"(?i)data:(?:image|video|audio)/[^,]{1,60};base64,[a-z0-9+/=]{32,}|"
        r"^version https://git-lfs\.github\.com/spec/v1|[a-z0-9+/=]{2048,}"),
    "可能含私有站点源码或日记包": re.compile(
        r"""(?:from|require\()\s*['"](?:cloudflare:workers|drizzle-orm/)|"""
        r"""["'](?:protocol|autoVersion)["']\s*:\s*["']bytime(?:-auto)?/\d+["']"""),
}


def git(*args):
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith("GIT_TRACE")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1",
               GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    return subprocess.check_output(
        ["git", "--no-pager", "-c", "core.fsmonitor=false", *args],
        cwd=ROOT, stderr=subprocess.DEVNULL, env=env)


def versions(spec):
    if spec is None:
        yield "暂存区", git("diff", "--cached", *DIFF, "--")
        return
    ref_name = r"\w[\w/-]*(?:\.[\w/-]+)*"
    if not re.fullmatch(ref_name + r"\.\." + ref_name, spec):
        raise ValueError
    refs = [git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip()
            for ref in spec.split("..")]
    if not all(OID.fullmatch(ref) for ref in refs):
        raise ValueError
    commits = git("rev-list", "--reverse", b"..".join(refs).decode("ascii"), "--").splitlines()
    for raw in commits:
        if not OID.fullmatch(raw):
            raise ValueError
        commit = raw.decode("ascii")
        yield commit, git("diff-tree", "--root", "--no-commit-id", "-r",
                               "--diff-merges=first-parent", *DIFF, commit, "--")


def entries(raw):
    parts = raw.split(b"\0")
    if parts.pop() or len(parts) % 2:
        raise ValueError
    for header, name in zip(parts[::2], parts[1::2]):
        _, mode, _, oid, status = header.split()
        if status == b"D":
            continue
        if status not in (b"A", b"M", b"T") or not OID.fullmatch(oid):
            raise ValueError
        yield mode, oid.decode("ascii"), name.decode("utf-8")


def allowed(path):
    if not re.fullmatch(r"[\w./-]+", path) or unicodedata.normalize("NFKC", path) != path:
        return False
    parts = path.casefold().split("/")
    if len(parts) == 1:
        return parts[0] in ROOT_FILES
    if parts[0] == "data":
        return len(parts) == 2 and parts[1] in DATA
    if any(not p or p.endswith(".") or (p.startswith(".") and p != ".github")
           or p.strip("_").replace("_", "-") in BLOCKED or PRIVATE_NAME.search(p) for p in parts):
        return False
    if re.search(r"个人|私密|密钥|备份|日记包|饮食库|相册|任务书|已粘贴", path):
        return False
    return "." in parts[-1] and parts[-1].rsplit(".", 1)[-1] in SOURCE.get(parts[0], ())


def inspect_blob(path, blob):
    if b"\0" in blob or blob.startswith((b"SQLite format ", b"%PDF-", b"GIF8", b"PK\x03\x04")):
        return "非文本数据", 0
    try:
        content = blob.decode("utf-8-sig").translate(FULLWIDTH)
    except UnicodeDecodeError:
        return "非文本数据", 0
    for reason, pattern in SIGNALS.items():
        # The exact invalid sentinel is part of an existing negative contract
        # fixture. It is not a wildcard for token fields or for test files.
        scan = content
        if path == "tests/test_diary_assistant.py" and reason == "凭据值或会话头":
            scan = scan.replace('token=' + '"not-a-token"', 'token=""')
        hit = pattern.search(scan)
        if hit:
            return reason, scan.count("\n", 0, hit.start()) + 1
    if "chatgpt.site" not in content.lower():
        return None
    for match in re.finditer(r"(?ai)\b([\w.-]{1,253})\.chatgpt\.site\b", content):
        if not (path.startswith("tests/") and match[1].lower() in SYNTHETIC_HOSTS):
            return "私有站点地址", content.count("\n", 0, match.start()) + 1
    return None


def inspect_commit(raw):
    """Check raw Git bytes, without mailmap rewriting or printing identities."""
    headers, boundary, message = raw.partition(b"\n\n")
    if not boundary or b"\0" in raw:
        return "提交格式异常"
    try:
        lines = headers.decode("utf-8").split("\n")
        body = message.decode("utf-8")
    except UnicodeDecodeError:
        return "提交编码异常"
    seen = set()
    for line in lines:
        if not line.startswith(("author ", "committer ")):
            # A signed tag merged into a branch can embed an extra identity,
            # a tag message or a private link in continuation headers.
            body += "\n" + line
            continue
        match = IDENTITY.fullmatch(line)
        if not match or match[1] in seen or not NOREPLY.fullmatch(match[3]):
            return "提交身份未脱敏"
        seen.add(match[1])
        body += "\n" + match[2] + "\n" + match[3].split("@")[0].split("+")[-1]
    if seen != {"author", "committer"}:
        return "缺少提交身份"
    # Accept public noreply trailers. Check even message-only and merge commits.
    body = NOREPLY.sub(lambda m: m[0].split("@")[0].split("+")[-1], unicodedata.normalize("NFKC", body))
    if EMAIL.search(body) or PARAMETER_LINK.search(body) or inspect_blob("", body.encode()):
        return "提交说明或身份含敏感内容"
    return None


def check(spec=None):
    blocked = count = commits = 0
    for version, raw in versions(spec):
        if spec is not None:
            commits += 1
            if int(git("cat-file", "-s", version)) > MAX_COMMIT_BYTES:
                problem = "提交说明超出检查上限"
            else:
                problem = inspect_commit(git("cat-file", "commit", version))
            if problem:
                print(f"提交 #{commits} 已拦截，{problem}")
                blocked += 1
        for mode, oid, path in entries(raw):
            count += 1
            label = f"{version[:10]} 文件 #{count}"
            if mode not in (b"100644", b"100755") or not allowed(path) or inspect_blob("", path.encode()):
                print(f"{label} 已拦截，路径、文件类型或链接需核对")
                blocked += 1
                continue
            if int(git("cat-file", "-s", oid)) > MAX_BYTES:
                print(f"{label} 已拦截，文件超出检查上限")
                blocked += 1
                continue
            finding = inspect_blob(path, git("cat-file", "blob", oid))
            if finding:
                reason, line = finding
                where = f"第 {line} 行" if line else ""
                print(f"{label} {where}已拦截，{reason}")
                blocked += 1
    scope = f"{commits} 个提交、" if spec is not None else ""
    print(f"检查 {scope}{count} 个文件版本，拦截 {blocked} 项。请另行人工核对差异和数据来源。")
    return int(bool(blocked))


if __name__ == "__main__":
    try:
        if len(sys.argv) != 1 and not (len(sys.argv) == 3 and sys.argv[1] == "--range"):
            raise ValueError
        sys.exit(check(sys.argv[2] if len(sys.argv) > 1 else None))
    except (ValueError, OSError, subprocess.SubprocessError):
        print("检查未完成。请核对仓库、文件编码及参数，可使用 --range origin/main..HEAD。")
        sys.exit(2)
