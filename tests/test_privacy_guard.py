"""Synthetic blobs and disposable bare Git repositories. Never print sample values."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import check_privacy as guard


OLD = b"1" * 40
NEW = b"2" * 40
TIP = b"3" * 40
PUBLIC = "42+sample@" + "users.noreply.github.com"
COMMIT = (f"tree {OLD.decode()}\nauthor Test <{PUBLIC}> 1 +0000\n"
          f"committer Test <{PUBLIC}> 2 +0000\n\nsafe message").encode()


def raw(path, mode=b"100644", status=b"M", oid=NEW):
    return b" ".join((b":100644", mode, OLD, oid, status)) + b"\0" + path.encode() + b"\0"


class PrivacyGuard(unittest.TestCase):
    def test_invalid_sentinel_does_not_mask_an_adjacent_secret(self):
        path = "tests/test_diary_assistant.py"
        invalid = b'token=' + b'"not-a-token"'
        self.assertIsNone(guard.inspect_blob(path, invalid))
        other = b'token=' + b'"' + b'x' * 24 + b'"'
        self.assertEqual(guard.inspect_blob(path, invalid + b"\n" + other)[1], 2)
        self.assertTrue(guard.inspect_blob(path, other + b", " + invalid))
        self.assertTrue(guard.inspect_blob("frontend/features.js", invalid))

    def test_project_source_and_empty_text(self):
        for path in ("README.md", "docs/交互.md", "tests/test_meal_photos.py",
                     "frontend/local-photo-media.js", "integrations/chatgpt/bytime-diary/SKILL.md",
                     "data/nutrition_reference.csv", "data/exercises.json",
                     "scripts/check_privacy.py", ".github/workflows/check.yml", ".gitignore"):
            with self.subTest(path=path):
                self.assertTrue(guard.allowed(path))
                self.assertIsNone(guard.inspect_blob(path, "示例\n".encode()))
        self.assertIsNone(guard.inspect_blob("tests/fake.py", b""))

    def test_path_rejections_happen_before_blob_reads(self):
        paths = (
            ".env", ".env.example", "docs/.ENV.local", ".CaCHe/file.txt",
            "data/dAtaBaSe/export.json", "frontend/STORAGE/a.js", "docs/原片.jpg",
            "backend/hidden.DB-wal.json", "frontend/photo.JpEG.txt", "docs/session.json",
            "frontend/.sites-checkout/app/page.ts", "data/diary-export.json",
            "backend/user_data/a.md", "docs/私人密钥.txt", "tests/test-results/output.log",
            "ByTime-Codex-6h.md", "scripts/id_rsa.py", "docs/credentials.json",
            "docs/report.pem.txt", "docs/site/export.tar.gz", "docs/nested/../backup.md",
            "docs\\..\\secret.txt", "//etc/passwd", "D:/other.txt", "docs/test:\nlog.md",
            "docs/../foo.py", "docs//path.md", "docs/\u202ephp.md", "docs/\uff0eenv.py",
            "docs/sub./x.yaml", "docs/photo.png.md", "tests/a.md:stream.txt",
            "docs/a%2fsecret.txt", "docs/\x1b[31mfile.txt", "test-results/copy.png",
            "data/2025-11-01.csv", "docs/results.json", "frontend/greeting.json",
            "tests/auth-token.json", "integrations/a/API_KEY.js", "tests/cookies.json",
        )
        rows = b"".join(raw(p) for p in paths)
        rows += raw("backend/a.py", b"120000") + raw("frontend/b.js", b"160000")
        out = io.StringIO()
        with patch.object(guard, "git", return_value=rows) as git, contextlib.redirect_stdout(out):
            self.assertEqual(guard.check(), 1)
        self.assertEqual(git.call_count, 1)
        self.assertNotIn("密钥.txt", out.getvalue())
        self.assertNotIn("\x1b", out.getvalue())

    def test_high_confidence_shapes_and_non_text(self):
        marker = "abc" * 12
        examples = [
            "sk" + "-proj-" + marker, "gh" + "p_" + marker,
            "github_" + "pat_" + marker, "AK" + "IA" + "F" * 16,
            "eyJ" + marker + "." + marker + "." + marker,
            "-----BEGIN " + "RSA PRIVATE KEY-----",
            "Authorization: " + "Bearer " + marker, "X_API_KEY" + " = '" + marker + "'",
            "AWS_SECRET_ACCESS_KEY" + "=" + marker,
            "client_secret" + ' : "' + marker + '"', "password" + "='" + marker + "'",
            "token" + "='" + marker + "'", "https" + "://u" + ":p@sample.invalid",
            "?access_" + "token=" + marker, "/sync/" + "browser#4321." + marker,
            "https://fake-test-unit." + "chatgpt.site/", "abc@" + "placeholder.test",
            "+86 139 " + "0000 " + "0000",
            "Z:/" + "Users/Synthetic", "/home/" + "synthetic/",
            "data:image/png;" + "base64," + marker, "x" * 3000,
            "from '" + "cloudflare:workers'", "require('" + "drizzle-orm/d1')",
            '{"protocol"' + ':"bytime/1"}', "version https://git-lfs." + "github.com/spec/v1"
        ]
        for index, sample in enumerate(examples):
            with self.subTest(index=index):
                finding = guard.inspect_blob("backend/entry.py", sample.encode())
                self.assertIsNotNone(finding)
        for blob in (b"\x00", b"\xff", b"SQLite format 3\0", b"GIF89a", b"%PDF-test", b"PK\x03\x04"):
            self.assertIsNotNone(guard.inspect_blob("docs/file.txt", blob))

    def test_only_explicit_test_hosts_in_tests(self):
        fake = b"https://synthetic." + b"example.chatgpt.site"
        self.assertIsNone(guard.inspect_blob("tests/browser_fixture.mjs", fake))
        self.assertIsNotNone(guard.inspect_blob("frontend/app.js", fake))
        self.assertIsNotNone(guard.inspect_blob("tests/fixture.py", b"x." + fake.split(b"//")[1]))

    def test_auth_assignments_headers_and_redirect_parameters_are_blocked_offline(self):
        value = "synthetic" * 4
        samples = (
            "openaiApiKey" + " = '" + value + "'", "modelClientSecret" + ': "' + value + '"',
            "serviceRefreshToken" + " = " + value, "token" + "=" + value,
            "API_TOKEN" + ": " + value, "密匙" + "=" + value,
            "Authorization" + ": Token " + value,
            '"Authorization"' + ': "Token ' + value + '"',
            "Cookie" + ": session=" + value, '"Set-Cookie"' + ': "sid=' + value + '; Path=/"',
            "/auth#" + "code=" + value, "/callback?state=1&" + "id_token=" + value,
            "/invite?" + "ticket=" + value, "/authorization?" + "login=" + value,
            "GITHUB_TOKEN" + "=" + value, "auth_token" + "=" + value,
            "X-Session-Key" + ": " + value, "Cookie" + ": id=x; session=" + value,
            "密钥" + "：" + value, "秘钥" + "：" + value, "ｓｋ－ｐｒｏｊ－" + value,
            "/?" + "auth_token=" + value, "api-key = " + chr(96) + value + chr(96),
            "byTimeToken" + ': "' + value + '"', "githubToken" + '="' + value + '"',
        )
        for index, sample in enumerate(samples):
            with self.subTest(index=index):
                finding = guard.inspect_blob("docs/sample.md", ("可公开示例\n" + sample).encode())
                self.assertIsNotNone(finding)
                self.assertEqual(finding[1], 2)
                self.assertNotIn(value, str(finding))
        for source in ("token = make_request_identifier()", "token = current_settings.private_value",
                       "serviceApiKey = None", "code = status", "https://example.org/api?page=2"):
            self.assertIsNone(guard.inspect_blob("backend/example.py", source.encode()))

    def test_merge_tag_and_other_commit_headers_must_not_disclose_content(self):
        value = "synthetic" * 4
        def with_header(header):
            return COMMIT.replace(b"\n\n", b"\n" + header.encode() + b"\n\n", 1)
        merged = "mergetag object " + NEW.decode() + "\n type commit\n tag demo\n tagger Test <"
        self.assertIsNone(guard.inspect_commit(with_header(merged + PUBLIC + "> 3 +0000")))
        for header in (merged + "name@" + "example.org> 3 +0000",
                       merged + PUBLIC + "> 3 +0000\n \n " + "token=" + value,
                       "custom " + "https://example.org/approval?" + "code=" + value):
            finding = guard.inspect_commit(with_header(header))
            self.assertIsNotNone(finding)
            self.assertNotIn(value, finding)

    def test_large_hyphenated_text_and_late_sensitive_value(self):
        body = b"a-" * 40_000 + b"\n" + b"sk" + b"-proj-" + b"q" * 32
        self.assertEqual(guard.inspect_blob("backend/report.py", body), ("私钥或凭据", 2))
        self.assertIsNone(guard.inspect_blob("tests/project.py", b"a-" * 40_000))

    def test_staged_uses_only_new_ids_and_suppresses_values(self):
        phrase = "not-real-" * 4
        blob = ("text\n" + "password" + "=" + repr(phrase)).encode()
        staged = raw("backend/entry.py") + raw("docs/book.md", status=b"D")
        out = io.StringIO()
        with patch.object(guard, "git", side_effect=[staged, str(len(blob)), blob]) as git, \
                contextlib.redirect_stdout(out):
            self.assertEqual(guard.check(), 1)
        self.assertIn("--cached", git.call_args_list[0].args)
        self.assertIn("--no-ext-diff", git.call_args_list[0].args)
        self.assertEqual(git.call_args_list[-1].args, ("cat-file", "blob", NEW.decode()))
        self.assertIn("第 2 行", out.getvalue())
        self.assertNotIn(phrase, out.getvalue())

    def test_already_deleted_secret_still_blocks_range(self):
        first, last = raw("README.md", oid=NEW), raw("README.md", status=b"D")
        blob = b"gh" + b"p_" + b"xyz" * 12
        replies = [OLD, TIP, NEW + b"\n" + TIP, first, len(COMMIT), COMMIT, str(len(blob)), blob,
                   last, len(COMMIT), COMMIT]
        out = io.StringIO()
        with patch.object(guard, "git", side_effect=replies) as git, contextlib.redirect_stdout(out):
            self.assertEqual(guard.check("origin/main..HEAD"), 1)
        self.assertEqual(git.call_count, len(replies))
        self.assertIn("rev-list", git.call_args_list[2].args)
        self.assertIn(NEW.decode()[:10], out.getvalue())
        self.assertNotIn(blob.decode(), out.getvalue())

    def test_identity_must_be_public_noreply_in_both_roles(self):
        for email in (PUBLIC, "noreply@" + "github.com", "build-bot[bot]@" + "users.noreply.github.com"):
            self.assertIsNone(guard.inspect_commit(COMMIT.replace(PUBLIC.encode(), email.encode())))
        for email in ("sam@"+"example.org", "noreply@"+"external.invalid", PUBLIC+".invalid",
                      PUBLIC+"@invalid", PUBLIC.replace("users.", "host.users."), PUBLIC.upper()+"."):
            for raw_commit in (COMMIT.replace(PUBLIC.encode(), email.encode(), 1),
                               COMMIT.replace(PUBLIC.encode(), email.encode()).replace(email.encode(), PUBLIC.encode(), 1)):
                self.assertEqual(guard.inspect_commit(raw_commit), "提交身份未脱敏")
        for invalid in (b"broken", COMMIT+b"\xff", COMMIT+b"\x00", COMMIT.replace(b"author ",b"committer "),
                        COMMIT.replace(b"author ", b"omitted "), COMMIT.replace(b"Test", b"1"+b"39"+b"0"*8)):
            self.assertTrue(guard.inspect_commit(invalid))

    def test_messages_trailers_and_nonprinting_bytes(self):
        self.assertIsNone(guard.inspect_commit(COMMIT+b"\n\nCo-authored-by: Example <"+PUBLIC.encode()+b">"))
        cases = ("sk"+"-proj-"+"x"*35, "更新\n\n回电 139"+"0000"+"0000",
                 "Co-authored-by: Test <a@"+"internal.test>", "Signed-off-by: Test <demo@"+"example.org>",
                 "https://example.org/permission?ticket="+"q"*20, "https://example.org/approval#abc",
                 "https://example.org/access?code=123", "https://synthetic."+"example.chatgpt.site",
                 "ｓｋ－ｐｒｏｊ－"+"d"*32)
        for message in cases:
            self.assertEqual(guard.inspect_commit(COMMIT + b"\n" + message.encode()),
                             "提交说明或身份含敏感内容")
        output = io.StringIO()
        responses = [OLD, TIP, TIP, b"", guard.MAX_COMMIT_BYTES+1]
        with patch.object(guard, "git", side_effect=responses), contextlib.redirect_stdout(output):
            self.assertEqual(guard.check("main..new"), 1)
        self.assertNotIn(TIP.decode()[:10], output.getvalue())

    def test_real_range_in_disposable_repo_no_branch_or_worktree_changes(self):
        # Use only a temporary object store under the project cache. No inherited
        # repository, signing, configuration, hook, remote or credential helper.
        base = guard.ROOT / ".cache" / "test-tmp"
        self.assertEqual(base.resolve(), base)
        base.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=base) as folder:
            env = {k:os.environ[k] for k in ("PATH","SYSTEMROOT","COMSPEC","PATHEXT") if k in os.environ}
            env.update(TEMP=folder, TMPDIR=folder, TMP=folder, HOME=folder)
            env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
                       GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_AUTHOR_NAME="Synthetic",
                       GIT_COMMITTER_NAME="Example", GIT_AUTHOR_EMAIL=PUBLIC, GIT_COMMITTER_EMAIL=PUBLIC)
            def local(*args, message="", **override):
                return subprocess.check_output(["git", *args], input=message.encode(), cwd=folder,
                                               env={**env, **override}, stderr=subprocess.DEVNULL).decode().strip()
            local("init", "--bare", "--quiet", "--template=")
            tree = local("mktree")
            root = local("commit-tree", tree, message="起点")
            first = local("commit-tree", tree, "-p", root, message="合成测试")
            marker = "gh" + "p_" + "abc"*10
            contact = "example-test@" + "users.invalid"
            second = local("commit-tree", tree, "-p", first, message="合成提交\n\n"+marker)
            third = local("commit-tree", tree, "-p", second, message="合成作者", GIT_AUTHOR_EMAIL=contact)
            fourth = local("commit-tree", tree, "-p", third, message="合成提交者", GIT_COMMITTER_EMAIL=contact)
            tip = local("commit-tree", tree, "-p", fourth, message="最终正常")
            output = io.StringIO()
            with patch.object(guard, "ROOT", Path(folder)), patch.dict(os.environ,env,clear=True), \
                    contextlib.redirect_stdout(output):
                self.assertEqual(guard.check(root+".."+first), 0)
                self.assertEqual(guard.check(root+".."+tip), 1)
            report = output.getvalue()
            self.assertIn("检查 5 个提交、0 个文件版本，拦截 3 项", report)
            for hidden in (marker, contact, PUBLIC, "合成作者", "合成提交", "Synthetic", second[:10]):
                self.assertNotIn(hidden, report)

    def test_oversize_unmerged_invalid_id_and_range_rejected(self):
        with patch.object(guard, "git", side_effect=[raw("tests/file.py"), guard.MAX_BYTES + 1]), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(guard.check(), 1)
        for value in (raw("docs/a.md", status=b"U"), raw("docs/a.md", oid=b"--filters"), b"broken"):
            with self.assertRaises(ValueError):
                list(guard.entries(value))
        with patch.object(guard, "git") as git:
            for spec in ("--all..HEAD", "A...B", "A..HEAD:path", "HEAD", "a..HEAD\nlog"):
                with self.assertRaises(ValueError):
                    list(guard.versions(spec))
            git.assert_not_called()

    def test_cli_never_requests_lazy_fetch_or_emits_git_errors(self):
        with patch.dict(guard.os.environ, {"GIT_TRACE": "2"}), \
                patch.object(guard.subprocess, "check_output", return_value=b"") as proc:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(guard.check(), 0)
        self.assertEqual(proc.call_args.kwargs["stderr"], subprocess.DEVNULL)
        self.assertEqual(proc.call_args.kwargs["env"]["GIT_NO_LAZY_FETCH"], "1")
        self.assertEqual(proc.call_args.kwargs["env"]["GIT_ALLOW_PROTOCOL"], "")
        self.assertNotIn("GIT_TRACE", proc.call_args.kwargs["env"])


if __name__ == "__main__":
    unittest.main()
