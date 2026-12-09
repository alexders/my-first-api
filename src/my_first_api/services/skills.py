from pathlib import Path

# services/skills.py -> services -> my_first_api -> src -> 项目根目录
SKILLS_DIR = Path(__file__).resolve().parents[3] / "skills"

def _parse_frontmatter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    _, fm, body = text.split("---", 2)
    meta = {}
    for line in fm.strip().splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            meta[key.strip()] = value.strip()
    return meta, body.strip()

def list_skills() -> list[dict]:
    result = []
    for path in sorted(SKILLS_DIR.glob("*/SKILL.md")):
        meta, _ = _parse_frontmatter(path.read_text(encoding="utf-8"))
        if meta.get("name") and meta.get("description"):
            result.append(
                {"name": meta["name"], "description": meta["description"]}
            )
    return result

def _skill_names() -> set[str]:
    return {p.parent.name for p in SKILLS_DIR.glob("*/SKILL.md")}

def read_skill(name: str) -> str:
    if name not in _skill_names():
        return f"技能不存在：{name}"
    path = SKILLS_DIR / name / "SKILL.md"
    text = path.read_text(encoding="utf-8")
    _, body = _parse_frontmatter(text)
    return body