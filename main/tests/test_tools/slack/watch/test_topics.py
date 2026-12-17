import pytest

from tools.slack.watch import topics


def test_parse_leaves_out_suggestions() -> None:
    text = "# Topics\n\n## Boats\nrole: owner\ncovers: hulls\n\n## Suggestions\n\n## Planes\nrole: active\n"

    note = topics.parse(text)

    assert note == topics.TopicsNote("# Topics\n\n## Boats\nrole: owner\ncovers: hulls", {"Boats": "owner"})


@pytest.mark.parametrize("body", ["covers: hulls", "role: captain"])
def test_parse_names_the_topic_whose_role_is_missing_or_unknown(body: str) -> None:
    with pytest.raises(ValueError, match="Boats"):
        topics.parse(f"## Boats\n{body}\n")
