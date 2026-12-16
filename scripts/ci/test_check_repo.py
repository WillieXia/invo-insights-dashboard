import unittest
from pathlib import Path

from check_repo import FORBIDDEN, comments_in


def blocked(path):
    return any(pattern.search(path) for pattern, _ in FORBIDDEN)


class CommentDetection(unittest.TestCase):
    def test_typescript(self):
        text = 'const u = "http://x";\nconst r = `a//b`;\nlet y = 1; // note\n/* block */\n'
        self.assertEqual(comments_in(Path("a.ts"), text), [3, 4])

    def test_css_custom_properties_are_not_comments(self):
        self.assertEqual(comments_in(Path("a.css"), ":root { --bg: #fff; }\n/* c */\n"), [2])

    def test_sql(self):
        text = "SELECT '--x' AS a;\n-- note\nSELECT 1; /* d */\n"
        self.assertEqual(comments_in(Path("a.sql"), text), [2, 3])

    def test_powershell(self):
        self.assertEqual(comments_in(Path("a.ps1"), '$a = "#x"\n# note\n'), [2])

    def test_python(self):
        self.assertEqual(comments_in(Path("a.py"), 'x = "#no"\n# note\n'), [2])


class ForbiddenFiles(unittest.TestCase):
    def test_blocks_data_and_secrets(self):
        for path in [
            "data/calls.csv",
            "fixtures/calls.csv",
            ".env",
            "backend/.env",
            ".env.local",
            "deploy/key.pem",
            "x/node_modules/a.js",
            "app/__pycache__/m.pyc",
        ]:
            self.assertTrue(blocked(path), path)

    def test_allows_fixtures_and_examples(self):
        for path in [".env.example", "backend/.env.example", "sql/01_schema.sql"]:
            self.assertFalse(blocked(path), path)


if __name__ == "__main__":
    unittest.main()
