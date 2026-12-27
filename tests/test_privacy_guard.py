"""Synthetic blobs only. Never stage files, touch a repository, or print samples."""
import contextlib
import io
import subprocess
import unittest
from unittest.mock import patch

from scripts import check_privacy as guard


OLD = b"1" * 40
NEW = b"2" * 40
TIP = b"3" * 40


def raw(path, mode=b"100644", status=b"M", oid=NEW):
    return b" ".join((b":100644", mode, OLD, oid, status)) + b"\0" + path.encode() + b"\0"


class PrivacyGuard(unittest.TestCase):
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
        replies = [OLD, TIP, NEW + b"\n" + TIP, first, str(len(blob)), blob, last]
        out = io.StringIO()
        with patch.object(guard, "git", side_effect=replies) as git, contextlib.redirect_stdout(out):
            self.assertEqual(guard.check("origin/main..HEAD"), 1)
        self.assertEqual(git.call_count, len(replies))
        self.assertIn("rev-list", git.call_args_list[2].args)
        self.assertIn(NEW.decode()[:10], out.getvalue())
        self.assertNotIn(blob.decode(), out.getvalue())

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
