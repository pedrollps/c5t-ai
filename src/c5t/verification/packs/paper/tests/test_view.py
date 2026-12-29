"""The equation view: paper | formula as parsed | symbol mapping | tagged code (the owner, 13/12).

Built on a corpus in ``tmp_path`` (synthetic PDF, test key from conftest). No window is ever
opened: ``open_view`` is replaced wherever a test lets the command believe a person watches.
"""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest
import sympy
from paper_fakes import FakeTTY, confirming_tty

from c5t.verification.packs.paper import cli, compare, pdf, view
from c5t.verification.packs.paper.cli import EXIT_ERROR, EXIT_OK, main
from c5t.verification.packs.paper.equations import SymbolTable
from c5t.verification.packs.paper.sources import SourceStore

PNG = b"\x89PNG\r\n\x1a\n"
LATEX = r"V_{C} = \varepsilon \left(1 - e^{-\frac{t}{R C}}\right)"
SOURCE, LABEL = "pdf:rc", "eq:charge"
EQUATION = f"{SOURCE}#{LABEL}"
ROWS = (
    ("V_C", "V_C", "V", "[0.001, 1000]"),
    ("varepsilon", "V_s", "V", "[0.1, 100]"),
    ("t", "t", "s", "[0.001, 10]"),
    ("R", "R", "ohm", "[100, 1e6]"),
    ("C", "C", "F", "[1e-6, 0.01]"),
)
CODE = '''import math


def tau(r, c):
    return r * c


# EQ: sources.toml#pdf:rc#eq:charge
def v_charge(t, r, c, v_source):
    """Capacitor voltage; costs $0 to run."""
    return v_source * (1 - math.exp(-t / tau(r, c)))
'''


def _table_text() -> str:
    return "\n".join(
        f'[[symbol]]\nname = "{n}"\nunit = "{u}"\ndescription = "d"\n'
        f'ident = "{i}"\ndomain = {d}\nassumptions = ["positive"]\n'
        for n, i, u, d in ROWS
    )


def _pending(tmp_path: Path, bbox: str | None = None) -> tuple[Path, list[str]]:
    root, paper = tmp_path / "corpus", tmp_path / "paper.pdf"
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "V = emf (1 - exp(-t/RC))")
    paper.write_bytes(document.tobytes())
    document.close()
    ids = ["--root", str(root), "--id", SOURCE]
    assert main(["add", *ids, "--pdf", str(paper), "--page", "1"]) == EXIT_OK
    (root / "papers" / "pdf_rc" / "symbols.toml").write_text(_table_text(), encoding="utf-8")
    eq = [*ids, "--label", LABEL]
    crop = [] if bbox is None else ["--bbox", bbox]
    assert main(["equation", *eq, "--latex", LATEX, "--page", "1", *crop]) == EXIT_OK
    return root, eq


def _bindings(tmp_path: Path, *, args: str = '["t", "R", "C", "V_s"]', extra: str = "") -> Path:
    fixture = tmp_path / "fixture"
    (fixture / "src").mkdir(parents=True)
    (fixture / "src" / "rc.py").write_text(CODE, encoding="utf-8")
    path = fixture / ".c5t" / "eq-bindings.toml"
    path.parent.mkdir()
    path.write_text(
        f'[[binding]]\nequation = "{EQUATION}"\ncode = "src/rc.py"\n'
        f'function = "v_charge"\nargs = {args}\n' + extra,
        encoding="utf-8",
    )
    return path


@pytest.fixture
def locked(tmp_path: Path) -> Path:
    root, eq = _pending(tmp_path)
    assert main(["approve", *eq, "--approver", "Owner"], stdin=confirming_tty(LATEX)) == EXIT_OK
    return root


@pytest.fixture
def table(locked: Path) -> SymbolTable:
    return cli._load_symbols(locked, SOURCE)[0]


class TestApprove:
    def test_the_view_is_written_before_the_prompt(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        root, eq = _pending(tmp_path)
        stdin = confirming_tty(LATEX)
        assert main(["approve", *eq, "--approver", "Owner"], stdin=stdin) == EXIT_OK
        out = capsys.readouterr().out
        assert "view:" in out and out.index("view:") < out.index("type the first")
        assert (root / ".pending" / "pdf_rc_eq_charge.view.png").read_bytes().startswith(PNG)

    def test_an_undrawable_formula_approves_nothing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        root, eq = _pending(tmp_path)

        def refuse(**_kwargs: object) -> bytes:
            raise view.ViewError("the formula cannot be drawn (test)")

        monkeypatch.setattr(view, "equation_view", refuse)
        stdin = confirming_tty(LATEX)
        assert main(["approve", *eq, "--approver", "Owner"], stdin=stdin) == EXIT_ERROR
        assert "nothing was approved" in capsys.readouterr().err
        assert stdin.reads == 0
        assert SourceStore(root).read_equations() == []

    def test_a_watching_person_clicks_on_the_comparison_screen(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        root, eq = _pending(tmp_path)
        screens: list[dict[str, object]] = []
        monkeypatch.setattr(cli, "_is_tty", lambda _stream: True)
        monkeypatch.setattr(compare, "ask", lambda **screen: screens.append(screen) or True)
        monkeypatch.setattr(view, "open_view", lambda _path: pytest.fail("opened a window"))
        bindings = ["--bindings", str(_bindings(tmp_path))]
        argv = ["approve", *eq, "--approver", "Owner", *bindings]
        terminal = FakeTTY("")
        assert main(argv, stdin=terminal) == EXIT_OK
        assert len(screens) == 1 and screens[0]["parsed_latex"] and terminal.reads == 0
        assert (root / ".pending" / "pdf_rc_eq_charge.view.png").read_bytes().startswith(PNG)

    def test_no_window_without_a_terminal_on_stdout(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _root, eq = _pending(tmp_path)
        monkeypatch.setattr(view, "open_view", lambda _path: pytest.fail("opened a window"))
        assert main(["approve", *eq, "--approver", "Owner"], stdin=confirming_tty(LATEX)) == 0


class TestReview:
    def test_review_writes_the_view_of_a_locked_equation(
        self, locked: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        out = tmp_path / "view.png"
        args = ["--id", SOURCE, "--label", LABEL, "--bindings", str(_bindings(tmp_path))]
        assert main(["review", "--root", str(locked), *args, "--out", str(out)]) == EXIT_OK
        assert out.read_bytes().startswith(PNG)
        assert f"wrote {out}" in capsys.readouterr().out

    def test_review_defaults_under_views_and_opens_for_a_person(
        self, locked: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        opened: list[Path] = []
        monkeypatch.setattr(cli, "_is_tty", lambda _stream: True)
        monkeypatch.setattr(view, "open_view", opened.append)
        assert main(["review", "--root", str(locked), "--id", SOURCE, "--label", LABEL]) == 0
        assert opened == [locked / ".views" / "pdf_rc_eq_charge.view.png"]

    def test_no_open_writes_without_opening(
        self, locked: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(cli, "_is_tty", lambda _stream: True)
        monkeypatch.setattr(view, "open_view", lambda _path: pytest.fail("opened a window"))
        argv = ["review", "--root", str(locked), "--id", SOURCE, "--label", LABEL, "--no-open"]
        assert main(argv) == EXIT_OK

    def test_review_of_an_unlocked_equation_fails(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        root, _eq = _pending(tmp_path)
        assert main(["review", "--root", str(root), "--id", SOURCE, "--label", LABEL]) == EXIT_ERROR
        assert "is not locked" in capsys.readouterr().err

    def test_review_refuses_a_table_changed_after_approval(self, locked: Path) -> None:
        table = locked / "papers" / "pdf_rc" / "symbols.toml"
        table.write_text(_table_text().replace("[0.1, 100]", "[0.1, 1e9]"), encoding="utf-8")
        assert (
            main(["review", "--root", str(locked), "--id", SOURCE, "--label", LABEL]) == EXIT_ERROR
        )

    def test_review_shows_the_crop_when_the_approval_had_one(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        root, eq = _pending(tmp_path, bbox="50,50,300,100")
        raw = (root / "papers" / "pdf_rc" / "source.pdf").read_bytes()
        crop_sha = pdf.render_region(raw, 1, bbox=(50, 50, 300, 100)).sha256
        stdin = confirming_tty(LATEX, crop_sha256=crop_sha)
        assert main(["approve", *eq, "--approver", "Owner"], stdin=stdin) == EXIT_OK
        seen: dict[str, object] = {}
        real = view.equation_view

        def spy(**kwargs: object) -> bytes:
            seen.update(kwargs)
            return real(**kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(view, "equation_view", spy)
        assert main(["review", "--root", str(root), "--id", SOURCE, "--label", LABEL]) == 0
        assert seen["image_caption"] == "paper: page 1 (crop)"


class TestMapping:
    def test_each_symbol_shows_its_code_name(self, table: SymbolTable) -> None:
        rows = view.mapping_rows(table, (["t", "r", "c", "v_source"], ("t", "R", "C", "V_s")))
        assert rows == [
            ("-", "V_{C}", "V", "[0.001, 1000.0]"),
            ("v_source", r"\varepsilon", "V", "[0.1, 100.0]"),
            ("t", "t", "s", "[0.001, 10.0]"),
            ("r", "R", "ohm", "[100.0, 1000000.0]"),
            ("c", "C", "F", "[1e-06, 0.01]"),
        ]

    def test_without_a_binding_no_code_name_is_invented(self, table: SymbolTable) -> None:
        assert {row[0] for row in view.mapping_rows(table, None)} == {"-"}

    def test_the_solved_symbol_is_the_return_value(self, table: SymbolTable) -> None:
        binding = (["t", "r", "c", "v_source"], ("t", "R", "C", "V_s"))
        assert view.mapping_rows(table, binding, "V_C")[0][0] == "return value"
        assert view.mapping_rows(table, None, "V_C")[0][0] == "-"

    def test_the_target_is_the_lone_symbol_side(self) -> None:
        x, y = sympy.symbols("x y")
        assert view.solved_symbol(sympy.Eq(x + 1, y)) == "y"
        assert view.solved_symbol(sympy.Eq(x + 1, y + 1)) is None
        assert view.solved_symbol(x + 1) is None

    def test_an_ident_outside_the_table_is_refused(self, table: SymbolTable) -> None:
        with pytest.raises(view.ViewError, match="not in the symbol table: Q"):
            view.mapping_rows(table, (["t", "r", "c", "q"], ("t", "R", "C", "Q")))


class TestCode:
    def test_the_block_starts_at_the_eq_line(self, tmp_path: Path) -> None:
        binding = view.load_bindings(_bindings(tmp_path))[0]
        params, lines = view.code_block(binding)
        assert params == ["t", "r", "c", "v_source"]
        assert lines[0] == "   8  # EQ: sources.toml#pdf:rc#eq:charge"
        assert lines[3].endswith("return v_source * (1 - math.exp(-t / tau(r, c)))")
        assert lines[4:] == ["", "      (called above: tau)", "   4  def tau(r, c):",
                             "   5      return r * c"]  # fmt: skip

    def test_helpers_are_followed_through_each_other_once(self, tmp_path: Path) -> None:
        path = _bindings(tmp_path)
        code = path.parents[1] / "src" / "rc.py"
        code.write_text(CODE.replace("return r * c", "return gain(r) * c") + (
            "\n\ndef gain(r):\n    return tau(r, 1) and r\n"), encoding="utf-8")  # fmt: skip
        _params, lines = view.code_block(view.load_bindings(path)[0])
        called = [line for line in lines if "called above" in line]
        assert called == ["      (called above: tau)", "      (called above: gain)"]

    def test_an_argument_count_mismatch_is_refused(self, tmp_path: Path) -> None:
        binding = view.load_bindings(_bindings(tmp_path, args='["t", "R"]'))[0]
        with pytest.raises(view.ViewError, match="takes 4 argument"):
            view.code_block(binding)

    def test_a_missing_function_is_refused(self, tmp_path: Path) -> None:
        path = _bindings(tmp_path)
        path.write_text(path.read_text("utf-8").replace("v_charge", "v_gone"), "utf-8")
        with pytest.raises(view.ViewError, match="no top-level function 'v_gone'"):
            view.code_block(view.load_bindings(path)[0])

    def test_unreadable_code_is_refused(self, tmp_path: Path) -> None:
        path = _bindings(tmp_path)
        (path.parents[1] / "src" / "rc.py").write_text("def (:\n", encoding="utf-8")
        with pytest.raises(view.ViewError, match="cannot read the code"):
            view.code_block(view.load_bindings(path)[0])

    @pytest.mark.parametrize(
        ("text", "words"),
        [
            ("", "no [[binding]] entries"),
            ("[[binding]]\nequation = 'x'\n", "args must be a list"),
            ("[[binding]]\nargs = ['t']\n", "equation must be a non-empty string"),
            ("not toml = = 1", "cannot read the bindings file"),
        ],
    )
    def test_a_bad_bindings_file_is_refused(self, tmp_path: Path, text: str, words: str) -> None:
        path = tmp_path / "eq-bindings.toml"
        path.write_text(text, encoding="utf-8")
        with pytest.raises(view.ViewError, match=words.replace("[", r"\[").replace("]", r"\]")):
            view.load_bindings(path)


class TestRender:
    def test_two_functions_on_one_equation_are_refused(
        self, table: SymbolTable, tmp_path: Path
    ) -> None:
        again = f'\n[[binding]]\nequation = "{EQUATION}"\ncode = "src/rc.py"\n'
        again += 'function = "tau"\nargs = ["R", "C"]\n'
        with pytest.raises(view.ViewError, match="more than one function"):
            view.equation_view(
                identifier=EQUATION,
                image_png=b"",
                image_caption="",
                parsed_latex="x",
                typed_latex="x",
                table=table,
                bindings=_bindings(tmp_path, extra=again),
            )

    def test_an_undrawable_formula_raises(self) -> None:
        with pytest.raises(view.ViewError, match="cannot be drawn"):
            view.render_view(
                identifier=EQUATION,
                image_png=b"",
                image_caption="",
                parsed_latex=r"\begin{cases} x \end{cases}",
                typed_latex="x",
                rows=[],
                code_title="",
                code_lines=[],
            )

    def test_long_code_is_cut_and_dollar_signs_stay_text(self, locked: Path) -> None:
        image = (locked / "papers" / "pdf_rc" / "page-1.png").read_bytes()
        picture = view.render_view(
            identifier=EQUATION,
            image_png=image,
            image_caption="paper",
            parsed_latex="x",
            typed_latex="costs $5",
            rows=[("price", "x", "$", "[0, 1]")],
            code_title="code",
            code_lines=[f"{n:4d}  x = '$'" for n in range(view.MAX_CODE_LINES + 5)],
        )
        assert picture.startswith(PNG)


@pytest.mark.parametrize(
    ("platform", "argv"),
    [("darwin", ["/usr/bin/open"]), ("linux", ["/usr/bin/xdg-open"])],
)
def test_open_view_uses_the_platform_viewer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform: str, argv: list[str]
) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(view.marker, "trusted_which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(view.sys, "platform", platform)
    monkeypatch.setattr(view.subprocess, "run", lambda args, check: calls.append(args))
    (tmp_path / "v.png").write_bytes(PNG)
    view.open_view(tmp_path / "v.png")
    assert calls == [[*argv, str(tmp_path / "v.png")]]


def test_open_view_on_windows_uses_startfile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    opened: list[Path] = []
    monkeypatch.setattr(view.sys, "platform", "win32")
    monkeypatch.setattr(view.os, "startfile", opened.append, raising=False)
    (tmp_path / "v.png").write_bytes(PNG)
    view.open_view(tmp_path / "v.png")
    assert opened == [tmp_path / "v.png"]


def test_viewer_refuses_disguised_executable(tmp_path):
    path = tmp_path / "v.png"
    path.write_bytes(b"MZ")
    with pytest.raises(view.ViewError, match="PNG"):
        view.open_view(path)


class TestFiles:
    def test_an_unwritable_view_is_a_view_error(self, tmp_path: Path) -> None:
        blocker = tmp_path / "a-file"
        blocker.write_text("x", encoding="utf-8")
        with pytest.raises(view.ViewError, match="cannot write the equation view"):
            view.write_view(blocker, EQUATION, PNG)

    def test_a_missing_page_render_is_a_view_error(self, locked: Path) -> None:
        record = SourceStore(locked).read_equations()[0]
        (locked / "papers" / "pdf_rc" / "page-1.png").unlink()
        with pytest.raises(view.ViewError, match="cannot read the paper image"):
            view.paper_image(locked, record)

    def test_an_unrecorded_source_is_a_view_error(self, locked: Path) -> None:
        record = SourceStore(locked).read_equations()[0]
        with pytest.raises(view.ViewError, match="is not recorded"):
            view.paper_image(locked / "elsewhere", record)
