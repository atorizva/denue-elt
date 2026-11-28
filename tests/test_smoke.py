import denue_elt


def test_version() -> None:
    assert denue_elt.__version__ == "0.2.0"


def test_main(capsys) -> None:
    denue_elt.main()
    assert "Hello" in capsys.readouterr().out
