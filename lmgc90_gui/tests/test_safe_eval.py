from lmgc90_gui.utils.safe_eval import (
    safe_eval,
    validate_gui_identifier,
    validate_literal_dict,
)


def test_arithmetic():
    assert safe_eval("1 + 2 * 3") == 7
    assert safe_eval("sqrt(4)", {}) == 2.0
    assert abs(safe_eval("pi") - 3.1415) < 0.01


def test_context():
    assert safe_eval("n_bodies * 2", {"n_bodies": 5}) == 10


def test_rejects_import():
    import pytest
    with pytest.raises(Exception):
        safe_eval("__import__('os').system('echo x')")


def test_rejects_private_and_special_attributes():
    import pytest

    context = {"obj": object()}
    with pytest.raises(Exception):
        safe_eval("obj.__class__", context)
    with pytest.raises(Exception):
        safe_eval("obj._private", context)


def test_gui_identifier_and_literal_dict_validation():
    import pytest

    assert validate_gui_identifier(
        "factory_1", field_name="Factory name", max_length=32,
    ) == "factory_1"
    with pytest.raises(ValueError):
        validate_gui_identifier(
            "factory; __import__('os')",
            field_name="Factory name",
            max_length=32,
        )
    assert validate_literal_dict(
        "{'E': 1e9}", field_name="Properties",
    ) == {"E": 1e9}
    with pytest.raises(ValueError):
        validate_literal_dict(
            "__import__('os').system('echo x')",
            field_name="Properties",
        )
