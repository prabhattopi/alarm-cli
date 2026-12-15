import alarm_cli


def test_package_version_exists() -> None:
    assert isinstance(alarm_cli.__version__, str)
    assert alarm_cli.__version__ == "0.1.0"