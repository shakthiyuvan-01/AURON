"""The documentation points at things that exist."""
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
APP = REPO / "Application"
PAGES = [REPO / "README.md", REPO / "CONTRIBUTING.md", REPO / "NOTICE.md", APP / "README.md",
         *sorted((REPO / "docs").glob("*.md"))]
LINK = re.compile(r'\]\(([^)\s]+)\)|(?:src|href)="([^"]+)"')
FENCE = re.compile(r"```.*?```", re.S)


def text_of(page: Path) -> str:
    return FENCE.sub("", page.read_text(encoding="utf-8"))


def anchors(page: Path) -> set[str]:
    """The names GitHub gives a page's headings."""
    found: set[str] = set()
    for heading in re.findall(r"^#+ (.+)$", text_of(page), re.M):
        slug = re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")
        name, n = slug, 0
        while name in found:
            n += 1
            name = f"{slug}-{n}"
        found.add(name)
    return found


@unittest.skipUnless((REPO / "README.md").exists() and (REPO / "docs").is_dir(),
                     "the repository's documents are not part of this copy")
class DocsTests(unittest.TestCase):
    def test_links_lead_somewhere(self):
        for page in PAGES:
            for match in LINK.finditer(text_of(page)):
                link = match.group(1) or match.group(2)
                if re.match(r"[a-z]+:", link):
                    continue
                path, _, anchor = link.partition("#")
                target = (page.parent / path).resolve() if path else page
                with self.subTest(page=page.name, link=link):
                    self.assertTrue(target.exists(), "missing file")
                    if anchor and target.suffix == ".md":
                        self.assertIn(anchor, anchors(target))

    def test_files_named_in_the_developer_docs_exist(self):
        for page in (REPO / "docs" / "ARCHITECTURE.md", APP / "README.md"):
            for name in re.findall(r"`((?:core|actions|smart_home|dashboard|plugins)/[\w./]*)`",
                                   text_of(page)):
                with self.subTest(page=page.name, file=name):
                    # Made on the user's computer, so not in the repository.
                    if name in ("actions/ingested", "core/persona/user_profile.json",
                                "core/config/api_keys.json"):
                        continue
                    self.assertTrue((APP / name).exists())

    def test_tools_named_in_the_developer_readme_exist(self):
        from core.assistant.tool_declarations import TOOL_DECLARATIONS
        known = {tool["name"] for tool in TOOL_DECLARATIONS}
        text = text_of(APP / "README.md")
        table = text[text.index("## Tools"):text.index("Short commands")]
        for row in re.findall(r"^\| \*\*.+$", table, re.M):
            for name in re.findall(r"`(\w+)`", row):
                with self.subTest(tool=name):
                    self.assertIn(name, known)


if __name__ == "__main__":
    unittest.main()
