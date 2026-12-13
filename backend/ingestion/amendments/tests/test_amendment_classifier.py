from backend.ingestion.amendments.amendment_classifier import classify_amendment


def test_simple_insertion():
    assert classify_amendment("Inserted vide Finance Act, 2023.")[0] == "INSERT"


def test_substitution():
    assert classify_amendment("Substituted vide Finance Act, 2023.")[0] == "SUBSTITUTE"


def test_omission():
    assert classify_amendment("Omitted vide Notification No. 10/2023.")[0] == "OMIT"


def test_amendment_form():
    assert classify_amendment(
        "The following words shall be inserted before clause (a)."
    )[0] == "AMEND"


def test_repeal():
    assert classify_amendment("The provision shall stand repealed.")[0] == "REPEAL"


def test_unknown_operation():
    assert classify_amendment("Modified under the relevant provisions.") == (
        "UNKNOWN",
        [],
    )


def test_multiple_operations_are_ambiguous():
    operation, possible = classify_amendment("Inserted and substituted vide ...")
    assert operation == "UNKNOWN"
    assert set(possible) == {"INSERT", "SUBSTITUTE"}
