"""Check metadata and Markdown file links in each distributable skill."""

from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
import yaml
from markdown_it import MarkdownIt


ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
NAMES = (
    "atomic-bond-coordination-analysis",
    "evidence-bounded-research-loop",
    "lammps-npt-avgbox-nvt-prep",
    "molecular-render-tachyon",
    "select-structures-soap-pca-fps",
    "slurm-job-guardian",
)


def test_catalog_inventory():
    assert {entry.name for entry in SKILLS.iterdir() if entry.is_dir()} == set(NAMES)


@pytest.mark.parametrize("name", NAMES)
def test_metadata(name):
    directory = SKILLS / name
    lines = (directory / "SKILL.md").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---" and "---" in lines[1:], "Missing YAML frontmatter"
    metadata = yaml.safe_load("\n".join(lines[1:lines.index("---", 1)]))
    assert metadata["name"] == name
    assert isinstance(metadata["description"], str) and metadata["description"].strip()

    agent = yaml.safe_load((directory / "agents/openai.yaml").read_text(encoding="utf-8"))
    assert agent["name"] == name
    for key in ("display_name", "short_description", "default_prompt"):
        field = agent["interface"][key]
        assert isinstance(field, str) and field.strip()
    assert f"${name}" in agent["interface"]["default_prompt"]


def link_targets(tokens):
    for token in tokens:
        if token.type == "link_open":
            yield token.attrGet("href")
        elif token.type == "image":
            yield token.attrGet("src")
        if token.children:
            yield from link_targets(token.children)


@pytest.mark.parametrize("name", NAMES)
def test_relative_file_links(name):
    directory = SKILLS / name
    documents = [directory / "SKILL.md", *(directory / "references").rglob("*.md")]
    for document in documents:
        tokens = MarkdownIt().parse(document.read_text(encoding="utf-8"))
        for target in link_targets(tokens):
            link = urlsplit(target)
            if link.scheme in {"https", "http", "mailto"} or not link.path:
                continue
            assert not link.scheme and not link.netloc, f"{document.name}: {target}"
            path = (document.parent / unquote(link.path)).resolve()
            assert path.is_relative_to(directory), f"Link leaves installed skill: {target}"
            assert path.exists(), f"{document.relative_to(ROOT)}: missing {target}"
