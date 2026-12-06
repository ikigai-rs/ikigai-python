from importlib.metadata import metadata


def test_installed_distribution_name_and_extras():
    package = metadata("ikigai-python")
    assert package["Name"] == "ikigai-python"
    assert set(package.get_all("Provides-Extra")) == {"dev", "examples", "quic"}
