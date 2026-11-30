"""Source history declarations in the authoring API and normalized contracts."""

import pytest

from ikigai.contract import contract_iri
from ikigai.serve import action_specs, endpoint, family, to_turtle


@pytest.mark.parametrize("flat", [True, False])
@pytest.mark.parametrize("append_only", [True, False])
def test_authoring_source_history(flat, append_only):
    if flat:

        @endpoint("urn:test:history", id="history", append_only=append_only)
        def read():
            return ""

        door = read.ikigai_endpoint
    else:
        door = family("urn:test:history", id="history")

        @door.source(append_only=append_only)
        def read():
            return ""

    description = door.description_json()
    declaration = description if flat else description["actions"][0]
    assert declaration.get("append_only") is (True if append_only else None)
    assert door.description_text().splitlines()[1:] == [
        "verbs: Source, Meta",
        *(["source history: append-only"] if append_only else []),
        *(["outputs: text/plain;charset=utf-8"] if flat else []),
    ]
    assert door.description_turtle().count("ik:sourceAppendOnly true") == int(append_only)


@pytest.mark.parametrize("verb", ["Sink", "Exists", "Delete", "Meta"])
@pytest.mark.parametrize("shape", [{}, {"resend": "safe"}])
def test_non_source_flag_never_changes_a_contract(verb, shape):
    action = {"verb": verb, **shape}
    assert contract_iri("history", {**action, "append_only": True}) == contract_iri(
        "history", action
    )


@pytest.mark.parametrize("shape", [{}, {"resend": "safe"}])
def test_false_source_flag_preserves_an_undeclared_contract(shape):
    action = {"verb": "Source", **shape}
    assert contract_iri("history", {**action, "append_only": False}) == contract_iri(
        "history", action
    )


@pytest.mark.parametrize("override", [{}, {"append_only": False}])
def test_explicit_source_replaces_flat_flag_and_other_verbs_do_not_inherit_it(override):
    description = {
        "id": "history",
        "title": "",
        "summary": "",
        "inputs": [],
        "outputs": [],
        "verbs": ["Source", "Sink", "Exists", "Delete", "Meta"],
        "append_only": True,
        "actions": [{"verb": "Source", **override}, {"verb": "Sink", "append_only": True}],
    }
    assert all("append_only" not in spec for spec in action_specs(description))
    assert "ik:sourceAppendOnly" not in to_turtle(description)

    description["actions"].pop(0)
    assert [spec["verb"] for spec in action_specs(description) if spec.get("append_only")] == [
        "Source"
    ]
    assert to_turtle(description).count("ik:sourceAppendOnly true") == 1
