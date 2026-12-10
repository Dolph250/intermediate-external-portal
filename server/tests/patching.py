"""access_api.py is split into access_*.py sections, each holding the names it uses. A test that replaces
one of those names (find_token, log_use, COLUMN_RULE ...) must replace it wherever it is used."""


def patch_access(monkeypatch, name, value):
    import access_api
    for module in [access_api] + list(access_api._SECTIONS):
        if hasattr(module, name):
            monkeypatch.setattr(module, name, value)
