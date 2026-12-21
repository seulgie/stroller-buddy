from stroller_buddy import envcheck


def test_this_env_imports_its_own_packages():
    # a third-party package: the standard library lives outside a venv prefix by design
    assert envcheck.foreign_packages(("psycopg",)) == {}


def test_a_module_outside_the_prefix_is_reported(monkeypatch, tmp_path):
    import sys
    import types

    fake = types.ModuleType("fake_pkg")
    fake.__file__ = str(tmp_path / "fake_pkg" / "__init__.py")
    monkeypatch.setitem(sys.modules, "fake_pkg", fake)
    assert envcheck.foreign_packages(("fake_pkg",)) == {"fake_pkg": fake.__file__}
