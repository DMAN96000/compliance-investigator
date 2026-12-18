import json

from compliance_investigator.cli import main


def test_help_lists_commands(capsys):
    try:
        main(["--help"])
    except SystemExit as e:
        assert e.code == 0
    out = capsys.readouterr().out
    for cmd in ("ingest", "datasets", "rules", "investigate", "show", "export", "demo", "convert", "mapping-suggest"):
        assert cmd in out


def test_offline_demo_end_to_end(tmp_path, capsys, monkeypatch):
    home = str(tmp_path / "home")
    assert main(["--home", home, "demo"]) == 0
    out = capsys.readouterr().out
    assert "RULE_01025 -> POSSIBLE_RESOLUTION" in out and "RULE_01070 -> NEEDS_INFORMATION" in out
    assert main(["--home", home, "investigations"]) == 0
    listing = capsys.readouterr().out.strip().splitlines()
    assert len(listing) == 2
    inv_id = listing[0].split()[0]
    assert main(["--home", home, "show", inv_id, "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["investigation_id"] == inv_id and data["model"]["mode"] == "offline"
    out_file = tmp_path / "exported.md"
    assert main(["--home", home, "export", inv_id, str(out_file)]) == 0
    assert out_file.read_text().startswith("# Investigation")


def test_ingest_and_query_commands(tmp_path, capsys, synthetic_dir):
    home = str(tmp_path / "h")
    assert main(["--home", home, "ingest", str(synthetic_dir / "manifest.json"), "--manifest"]) == 0
    assert main(["--home", home, "rules", "--status", "BLOCKED", "--json"]) == 0
    capsys.readouterr()
    assert main(["--home", home, "show-rule", "RULE_00000"]) == 2
    assert main(["--home", home, "investigate", "RULE_01050"]) == 0
    assert "POSSIBLE_RESOLUTION" in capsys.readouterr().out


def test_ingest_failure_exit_code(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("{")
    assert main(["--home", str(tmp_path / "h"), "ingest", str(bad)]) == 1
