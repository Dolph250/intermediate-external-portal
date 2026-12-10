"""Big modules are split into sections (public_api -> public_*.py, access_api -> access_*.py, data_package ->
data_package_*.py ...), each holding the names it uses. A test that replaces one of those names must replace it
wherever it is used."""


def patch_everywhere(monkeypatch, module, name, value):
    for m in [module] + list(getattr(module, "_SECTIONS", [])):
        if hasattr(m, name):
            monkeypatch.setattr(m, name, value)


def patch_access(monkeypatch, name, value):
    import access_api
    patch_everywhere(monkeypatch, access_api, name, value)
