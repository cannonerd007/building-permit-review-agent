"""Pluggable Municipal Code Pack loader, section parser, and citation validator."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from permit_agent.schemas import CodePackManifest, CodeRule

SECTION_HEADER_RE = re.compile(r"^##\s+\[SECTION:\s*(.+?)\]\s*(.+)$", re.MULTILINE)


@dataclass(frozen=True)
class CorpusSection:
    """Single authoritative municipal code section parsed from the Markdown corpus."""

    section_id: str
    title: str
    body: str
    corpus_file: str


class CodePack:
    """In-memory representation of a jurisdiction + permit-type Code Pack."""

    def __init__(
        self,
        root_dir: Path,
        manifest: CodePackManifest,
        rules: list[CodeRule],
        sections: dict[str, CorpusSection],
    ) -> None:
        self.root_dir = root_dir
        self.manifest = manifest
        self.rules = rules
        self.rules_by_id: dict[str, CodeRule] = {r.rule_id: r for r in rules}
        self.sections: dict[str, CorpusSection] = sections

    @classmethod
    def load(cls, pack_dir: str | Path) -> "CodePack":
        root = Path(pack_dir).resolve()
        manifest_path = root / "manifest.json"
        rules_path = root / "rules.json"

        if not manifest_path.exists():
            raise FileNotFoundError(f"Missing Code Pack manifest: {manifest_path}")
        if not rules_path.exists():
            raise FileNotFoundError(f"Missing Code Pack rules: {rules_path}")

        manifest = CodePackManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
        raw_rules = json.loads(rules_path.read_text(encoding="utf-8"))
        rules = [CodeRule.model_validate(item) for item in raw_rules]

        if len(rules) != manifest.rule_count:
            raise ValueError(
                f"Manifest declares rule_count={manifest.rule_count}, found {len(rules)} rules"
            )

        sections: dict[str, CorpusSection] = {}
        for rel_file in manifest.corpus_files:
            file_path = root / rel_file
            if not file_path.exists():
                raise FileNotFoundError(f"Missing corpus file declared in manifest: {file_path}")
            text = file_path.read_text(encoding="utf-8")
            matches = list(SECTION_HEADER_RE.finditer(text))
            for idx, match in enumerate(matches):
                sec_id = match.group(1).strip()
                sec_title = match.group(2).strip()
                start = match.end()
                end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
                body = text[start:end].strip()
                if sec_id in sections:
                    raise ValueError(f"Duplicate section_id '{sec_id}' in corpus")
                sections[sec_id] = CorpusSection(
                    section_id=sec_id,
                    title=sec_title,
                    body=body,
                    corpus_file=rel_file,
                )

        # Strict citation grounding check: every rule MUST reference a valid corpus section_id
        for rule in rules:
            if rule.section_id not in sections:
                raise ValueError(
                    f"Rule '{rule.rule_id}' cites section_id '{rule.section_id}' "
                    f"which is not present in {manifest.pack_id} corpus."
                )

        return cls(root_dir=root, manifest=manifest, rules=rules, sections=sections)

    def is_valid_citation(self, section_id: str) -> bool:
        """Return True iff section_id is an indexed, verified section in this Code Pack."""
        return section_id.strip() in self.sections


def get_code_packs_root() -> Path:
    repo_root = Path(__file__).resolve().parents[2]
    return repo_root / "code_packs"


def get_default_code_pack_dir() -> Path:
    """Locate the default Seattle WA Detached ADU 2026 Code Pack directory."""
    return get_code_packs_root() / "seattle_wa_dadu_2026"


def discover_code_packs(code_packs_root: str | Path | None = None) -> dict[str, CodePack]:
    """Auto-discover and load all valid pluggable Code Packs under `code_packs/`."""
    root = Path(code_packs_root) if code_packs_root else get_code_packs_root()
    packs: dict[str, CodePack] = {}
    if not root.exists():
        return packs
    for manifest_file in sorted(root.glob("*/manifest.json")):
        pack = CodePack.load(manifest_file.parent)
        packs[pack.manifest.pack_id] = pack
    return packs


def get_code_pack_by_id(
    pack_id: str,
    code_packs_root: str | Path | None = None,
) -> CodePack:
    """Resolve an active CodePack directly by its `pack_id`."""
    packs = discover_code_packs(code_packs_root)
    if pack_id not in packs:
        raise KeyError(
            f"Unknown code_pack_id '{pack_id}'. Available: {sorted(packs.keys())}"
        )
    return packs[pack_id]


def get_code_pack_for_permit_type(
    permit_type: str = "detached_adu",
    jurisdiction: str = "seattle_wa",
    code_packs_root: str | Path | None = None,
) -> CodePack:
    """Resolve the active CodePack matching `(jurisdiction, permit_type)`."""
    packs = discover_code_packs(code_packs_root)
    for pack in packs.values():
        if (
            pack.manifest.permit_type == permit_type
            and pack.manifest.jurisdiction == jurisdiction
        ):
            return pack
    available = [(p.manifest.jurisdiction, p.manifest.permit_type) for p in packs.values()]
    raise KeyError(
        f"No CodePack registered for jurisdiction='{jurisdiction}', permit_type='{permit_type}'. "
        f"Available: {available}"
    )
