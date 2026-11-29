from zipfile import ZipFile

import pytest

from backend.app.services.reference_archive import EVALUATION, SECTIONS, SOURCE, build_index, load_archive, parse_draft


def sample():
    return ('---\nid: smp_01\ntitle: "Fixture"\nstatus: educational_mvp\nhuman_review_required: true\n---\n'
            '# Fixture\n\n' + '\n'.join(f'## {section}\n\n'
            + ('PRIVATE_EVALUATION_EXAMPLE' if section == EVALUATION else 'Fixture section') + '\n'
            for section in SECTIONS)).encode()


def test_archive_import_keeps_review_data_separate(tmp_path):
    path = tmp_path / "drafts.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr("drafts/01_fixture.md", sample())
        archive.writestr("drafts/reference.pdf", b"not imported")
    drafts = load_archive(path)
    assert len(drafts) == 1
    assert EVALUATION in drafts[0].sections
    texts = []
    def encode(text):
        texts.append(text)
        return [1.0] + [0.0] * 383
    data = build_index(drafts, encode)
    assert data.source_url == SOURCE
    assert data.chunks[0].section == "smp_01"
    assert "PRIVATE_EVALUATION_EXAMPLE" not in data.chunks[0].content
    assert "human_review_required" in data.chunks[0].content
    assert texts == ["passage: Fixture\nFixture section"]


@pytest.mark.parametrize("old,new", [
    (b"educational_mvp", b"approved"),
    (b"human_review_required: true", b"human_review_required: false"),
    (b"## " + EVALUATION.encode(), b"## Wrong section"),
])
def test_rejects_unexpected_or_promoted_metadata(old, new):
    with pytest.raises(ValueError):
        parse_draft("01_fixture.md", sample().replace(old, new))
