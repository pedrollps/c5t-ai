"""Marker candidate path: local fixtures only, no network, no monkeypatch."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pymupdf
import pytest
from paper_fakes import FakeTTY

from c5t.verification.packs.paper import marker
from c5t.verification.packs.paper.cli import EXIT_ERROR, EXIT_INDETERMINATE, EXIT_OK, main

MD = (
    "intro\n\n$$ P = "
    + r"\frac{1}{2} \rho A v^{3}"
    + ' $$\n\ntext\n\n<math display="block">x &lt; y</math>\n'
)
JSON_OUT = json.dumps(
    {
        "children": [
            {"block_type": "Equation", "id": "/page/0/Equation/1", "html": "<math>a=b</math>"},
            {"block_type": "Equation", "id": "/page/1/Equation/2", "html": "<math>c=d</math>"},
        ]
    }
)


@pytest.fixture
def pdf_path(tmp_path: Path) -> Path:
    document = pymupdf.open()
    document.new_page(width=200, height=100)
    path = tmp_path / "p.pdf"
    path.write_bytes(document.tobytes())
    document.close()
    return path


def _run(capsys, *argv: str):
    code = main(["marker", *argv])
    return code, capsys.readouterr()


def test_markdown_candidates_and_provenance(tmp_path, pdf_path, capsys):
    art = tmp_path / "o.md"
    art.write_text(MD, encoding="utf-8")
    code, out = _run(
        capsys,
        "--pdf",
        str(pdf_path),
        "--page",
        "1",
        "--artifact",
        str(art),
        "--marker-version",
        "1.2.3",
    )
    record = json.loads(out.out)
    assert code == EXIT_OK
    assert [c["text"] for c in record["candidates"]] == [r"P = \frac{1}{2} \rho A v^{3}", "x < y"]
    assert record["pdf_sha256"] == hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    assert record["output_sha256"] == hashlib.sha256(art.read_bytes()).hexdigest()
    assert record["marker_version"] == "1.2.3"
    assert record["page"] == 1
    assert all(c["page"] is None for c in record["candidates"])
    assert all(c["page_source"] == "unverified" for c in record["candidates"])
    assert record["approval"] == "required"


def test_json_filters_to_page():
    got = marker.parse_output(JSON_OUT.encode(), page=1)
    assert [c["text"] for c in got] == ["a=b"]
    assert got[0]["page"] == 1
    assert got[0]["page_source"] == "marker_json"


def test_json_page_range_uses_zero_based_page_ids():
    raw = json.dumps(
        {
            "children": [
                {"block_type": "Equation", "id": "/page/0/Equation/1", "html": "<math>a=b</math>"},
                {"block_type": "Equation", "id": "/page/2/Equation/2", "html": "<math>c=d</math>"},
            ]
        }
    )
    got = marker.parse_output(raw.encode(), page=1)
    assert [c["text"] for c in got] == ["a=b"]
    assert got[0]["page"] == 1


def test_markdown_does_not_corrupt_latex():
    got = marker.parse_output(b"$$p<q, r>s$$", page=1)
    assert [c["text"] for c in got] == ["p<q, r>s"]
    assert got[0]["page"] is None


@pytest.mark.parametrize("raw", [b"", b"  \n", b"{not json", b"just prose", b"\xff\xfe"])
def test_empty_or_malformed_refused(tmp_path, pdf_path, capsys, raw):
    art = tmp_path / "o.md"
    art.write_bytes(raw)
    code, out = _run(capsys, "--pdf", str(pdf_path), "--page", "1", "--artifact", str(art))
    assert code == EXIT_INDETERMINATE
    assert "Marker" in out.err


def test_missing_executable_is_indeterminate(pdf_path, capsys):
    code, out = _run(
        capsys, "--pdf", str(pdf_path), "--page", "1", "--marker-cmd", "definitely-no-such-marker"
    )
    assert code == EXIT_INDETERMINATE
    assert "not found" in out.err


def test_run_path_with_local_fake_marker(tmp_path, pdf_path, capsys):
    fake = tmp_path / "fake_marker.py"
    fake.write_text(
        "import sys, pathlib\n"
        "out = pathlib.Path(sys.argv[sys.argv.index('--output_dir') + 1])\n"
        "(out / 'p').mkdir()\n"
        '(out / \'p\' / \'p.json\').write_text(\'{"children": [{"block_type": "Equation", '
        '"id": "/page/0/Equation/1", "html": "<math>E = m c^{2}</math>"}]}\')\n'
        "(out / 'p' / 'p_meta.json').write_text('{}')\n",
        encoding="utf-8",
    )
    cmd = f'"{sys.executable}" "{fake}"'
    code, out = _run(capsys, "--pdf", str(pdf_path), "--page", "1", "--marker-cmd", cmd)
    assert code == EXIT_OK
    assert json.loads(out.out)["candidates"][0]["text"] == "E = m c^{2}"


def test_bad_page_and_non_pdf(tmp_path, pdf_path, capsys):
    art = tmp_path / "o.md"
    art.write_text(MD, encoding="utf-8")
    code, _ = _run(capsys, "--pdf", str(pdf_path), "--page", "9", "--artifact", str(art))
    assert code == EXIT_INDETERMINATE
    bad = tmp_path / "x.pdf"
    bad.write_bytes(b"nope")
    code, _ = _run(capsys, "--pdf", str(bad), "--page", "1", "--artifact", str(art))
    assert code == EXIT_INDETERMINATE
    code, _ = _run(
        capsys, "--pdf", str(tmp_path / "missing.pdf"), "--page", "1", "--artifact", str(art)
    )
    assert code == EXIT_ERROR


def test_marker_does_not_approve_and_approval_still_required(tmp_path, pdf_path, capsys):
    root = tmp_path / "corpus"
    assert (
        main(["add", "--root", str(root), "--id", "pdf:t", "--pdf", str(pdf_path), "--page", "1"])
        == EXIT_OK
    )
    ledger = (root / "sources.toml").read_bytes()
    art = tmp_path / "o.md"
    art.write_text("$$ P = A $$", encoding="utf-8")
    assert (
        main(["marker", "--pdf", str(pdf_path), "--page", "1", "--artifact", str(art)]) == EXIT_OK
    )
    assert (root / "sources.toml").read_bytes() == ledger  # ledger untouched
    (root / "papers" / "pdf_t" / "symbols.toml").write_text(
        '[[symbol]]\nname = "P"\nunit = "W"\ndescription = "p"\n\n'
        '[[symbol]]\nname = "A"\nunit = "W"\ndescription = "a"\n',
        encoding="utf-8",
    )
    assert (
        main(
            [
                "equation",
                "--root",
                str(root),
                "--id",
                "pdf:t",
                "--label",
                "eq:a",
                "--latex",
                "P = A",
                "--page",
                "1",
            ]
        )
        == EXIT_OK
    )
    # a non-TTY stdin (an agent) cannot approve a Marker-derived candidate
    code = main(
        ["approve", "--root", str(root), "--id", "pdf:t", "--label", "eq:a", "--approver", "x"],
        stdin=FakeTTY("", tty=False),
    )
    assert code == EXIT_ERROR
    assert (root / "sources.toml").read_bytes() == ledger


def test_json_with_no_matching_page_is_refused():
    raw = json.dumps(
        {
            "children": [
                {"block_type": "Equation", "id": "/page/2/Equation/1", "html": "<math>a=b</math>"}
            ]
        }
    )
    with pytest.raises(marker.MarkerError, match="no equation candidates"):
        marker.parse_output(raw.encode(), page=1)


def test_html_math_keeps_dollar_signs():
    got = marker.parse_output(b"<math>$$a<b$$</math>", page=1)
    assert [c["text"] for c in got] == ["$$a<b$$"]


def test_run_marker_refuses_multiple_json_outputs(tmp_path, pdf_path):
    fake = tmp_path / "fake_multi.py"
    fake.write_text(
        "import sys, pathlib\n"
        "out = pathlib.Path(sys.argv[sys.argv.index('--output_dir') + 1])\n"
        "(out / 'a.json').write_text('{}')\n"
        "(out / 'b.json').write_text('{}')\n",
        encoding="utf-8",
    )
    with pytest.raises(marker.MarkerError, match="exactly one"):
        marker.run_marker(pdf_path, 1, (sys.executable, str(fake)))


def test_run_marker_refuses_only_meta_json(tmp_path, pdf_path):
    fake = tmp_path / "fake_meta.py"
    fake.write_text(
        "import sys, pathlib\n"
        "out = pathlib.Path(sys.argv[sys.argv.index('--output_dir') + 1])\n"
        "(out / 'a_meta.json').write_text('{}')\n",
        encoding="utf-8",
    )
    with pytest.raises(marker.MarkerError, match="exactly one"):
        marker.run_marker(pdf_path, 1, (sys.executable, str(fake)))


def test_json_mixed_ids_and_unaddressed_blocks_drop_the_unaddressed():
    raw = json.dumps(
        {
            "children": [
                {"block_type": "Equation", "id": "/page/0/Equation/1", "html": "<math>a=b</math>"},
                {"block_type": "Equation", "id": "/page/2/Equation/2", "html": "<math>c=d</math>"},
                {"block_type": "Equation", "html": "<math>e=f</math>"},
            ]
        }
    )
    got = marker.parse_output(raw.encode(), page=1)
    assert [c["text"] for c in got] == ["a=b"]
    assert got[0]["page"] == 1
    assert got[0]["page_source"] == "marker_json"


def test_json_without_any_page_ids_is_unverified():
    raw = json.dumps({"children": [{"block_type": "Equation", "html": "<math>a=b</math>"}]})
    got = marker.parse_output(raw.encode(), page=1)
    assert got[0]["page"] is None
    assert got[0]["page_source"] == "unverified"
