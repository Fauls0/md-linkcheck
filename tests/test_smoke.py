import md_linkcheck


def test_package_import_and_version() -> None:
    """确认核心包可以被正常导入且包含版本号。"""
    assert isinstance(md_linkcheck.__version__, str)
    assert md_linkcheck.__version__ != ""
