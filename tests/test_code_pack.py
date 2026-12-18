"""Tests for the Seattle WA Detached ADU 2026 Code Pack."""

from permit_agent.code_pack import CodePack, get_default_code_pack_dir


def test_seattle_code_pack_loads_and_grounds_all_citations() -> None:
    pack = CodePack.load(get_default_code_pack_dir())
    assert pack.manifest.pack_id == "seattle_wa_dadu_2026"
    assert pack.manifest.jurisdiction == "seattle_wa"
    assert pack.manifest.permit_type == "detached_adu"
    assert len(pack.rules) == 18

    for rule in pack.rules:
        assert pack.is_valid_citation(rule.section_id)
        sec = pack.sections[rule.section_id]
        assert len(sec.body) > 40
        assert sec.corpus_file == rule.corpus_file


def test_citation_validator_rejects_hallucinated_or_superseded_sections() -> None:
    pack = CodePack.load(get_default_code_pack_dir())
    assert not pack.is_valid_citation("SMC 23.99.999")
    assert not pack.is_valid_citation("SMC 23.44.041")  # Superseded pre-2025 ADU section
    assert pack.is_valid_citation("SMC 23.42.022.B.1")
