"""A test ABOUT skipped tests is not a test told not to run.

THE DEFECT. A skip marker handed to a test as data, inside a string, was counted as a skipped test:
the change was said to loosen the project's checks and was kept from merging by itself
(`policy/loosened.py`).

ONLY WHAT THE LINE SHOWS TO BE TEXT IS LEFT OUT: a marker inside a comment or a one-line string.
A marker in the code is counted, whatever its arguments are, and so is one on a line that could be
part of something that spans lines, also when the marker on it is only data.
"""

from __future__ import annotations

import signal
from contextlib import contextmanager

import pytest

from beeverforge.policy import loosened


def _diff(path: str, removed: list[str], added: list[str]) -> str:
    lines = "".join(f"-{x}\n" for x in removed) + "".join(f"+{x}\n" for x in added)
    return (f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n"
            f"@@ -1,{len(removed)} +1,{len(added)} @@\n{lines}")


def _counted(path: str, added: str) -> bool:
    return bool(loosened.of_diff(_diff(path, [], [added])))


CS, PY, JS = "tests/LedgerTests.cs", "tests/test_ledger.py", "tests/ledger.test.ts"
GO, JAVA, KT = "ledger_test.go", "src/test/LedgerTest.java", "src/test/LedgerTest.kt"


@pytest.mark.parametrize(("path", "line"), [
    (CS, r'    [InlineData("[Fact(Skip = \"later\")] public void Adds() {}")]'),
    (CS, r'    [InlineData("[Theory(Skip = \"later\")]", 1)]'),
    (CS, "    // [Fact(Skip = \"later\")] was here"),
    (CS, "    Run(); /* [Fact(Skip = \"later\")] */"),
    (CS, "    /* [Fact(Skip = \"later\")]"),
    (CS, '    [Fact(DisplayName = "says Skip = never")]'),
    (PY, '    source = "@pytest.mark.skip(reason=\'x\')\\ndef test_a(): pass"'),
    (PY, "    source = '@unittest.skip'"),
    (PY, r'    source = "say \"hi\" then pytest.skip()"'),
    (PY, "    run()  # pytest.skip() would hide this"),
    (JS, '    const source = "it.skip(\'adds\', () => {})";'),
    (JS, "    const source = 'xit(\"adds\")';"),
    (JS, "    // test.skip('adds') was here"),
    (JS, "    run(); /* xdescribe('sums') */"),
    (GO, '\tsource := "t.Skip(\\"later\\")"'),
    (GO, "\t// t.Skipf(\"later\")"),
    (JAVA, r'    String source = "@Disabled(\"later\")";'),
    (JAVA, "    // @Disabled until the rates land"),
    (KT, '    val source = "@Ignore"'),
    (KT, "    // @Ignore until the rates land"),
])
def test_a_marker_inside_a_string_or_a_comment_is_not_counted(path, line):
    assert not _counted(path, line)


@pytest.mark.parametrize(("path", "line"), [
    (CS, '    [Fact(Skip = "later")]'),
    (CS, '    [Theory(DisplayName = "sums [all]", Skip = "later")]'),
    (CS, r'    [InlineData("[Fact(Skip = \"x\")]")] [Fact(Skip = "later")]'),
    (CS, "    var quote = '\"'; [Fact(Skip = \"later\")]"),
    (CS, r'    var root = @"C:\"; [Fact(Skip = "later")]'),
    (CS, '    /* why */ [Fact(Skip = "later")] // "soon"'),
    (PY, '@pytest.mark.skip(reason="later")'),
    (PY, '@pytest.mark.skipif(sys.platform == "x", reason="# later")'),
    (PY, "@unittest.skip('later')"),
    (PY, '    pytest.skip("later")  # "@pytest.mark.skip"'),
    (PY, '    x = """a"""; pytest.skip(\'later\')'),
    (JS, "it.skip('adds', () => {})"),
    (JS, 'describe.skip("sums", () => {})'),
    (JS, "xtest(`adds`, run)"),
    (JS, "    const url = 'http://x'; it.skip('adds', run)"),
    (JS, "    s.split(/\\//); test.skip('adds', run)"),
    (GO, '\tt.Skip("later")'),
    (GO, "\tpath := `C:\\`; t.SkipNow()"),
    (JAVA, '    @Disabled("later")'),
    (JAVA, "    @Ignore // flaky"),
    (KT, "    @Disabled"),
])
def test_a_marker_in_the_code_is_counted_whatever_its_arguments_are(path, line):
    assert _counted(path, line)


@pytest.mark.parametrize(("path", "line"), [
    # the string or comment was opened on an earlier line, or closes on a later one
    (PY, "@pytest.mark.skip"),
    (PY, '    source = """@pytest.mark.skip'),
    (PY, '""" + pytest.skip("later")'),
    (PY, '# the end"""; pytest.skip()'),
    (CS, 'end of text"; [Fact(Skip = "later")]'),
    (CS, '// end of text"; [Fact(Skip = "later")]'),
    (CS, 'see http://ledger"; [Fact(Skip = Reason)]'),
    (CS, 'the end */ [Fact(Skip = "later")]'),
    (CS, '// the end */ [Fact(Skip = "later")]'),
    (CS, '/*/ [Fact(Skip = "later")]'),
    (JS, "`); it.skip(`adds`, run)"),
    (JS, "    s.split(/'/); it.skip('adds', run)"),
    (JAVA, "     * @Disabled"),
    # a comment's mark inside a regular expression opens no comment
    (JS, "    s.split(/[/*]/); it.skip('adds', run)"),
    (JS, "    s.split(/[//]/); it.skip('adds', run)"),
    # one text closes and the next one opens, with the skipped test between them
    (JS, "`); it.skip('adds', () => { run(`"),
    (PY, '"""); pytest.skip("later"); run("""'),
    (CS, '"; [Fact(Skip = Reason)] void Adds() {} var s = @"'),
    (CS, '"; [Fact(Skip = Reason)] void Adds() {} var s = @$"'),
    (CS, '"; [Fact(Skip = Reason)] void Adds() {} var s = """'),
    (PY, "'\"\"\"; pytest.skip(); x = \"\"\"'"),
    (JS, '"*/ it.skip() /*"'),
    (CS, '"*/ [Fact(Skip = Reason)] /*"'),
    (PY, '    # """ pytest.skip() """'),
    (JS, "    // ` it.skip('adds') `"),
    (CS, '    // @" [Fact(Skip = Reason)] @"'),
    # a backslash carries the string on
    (PY, '    x = "a"  # pytest.skip() \\'),
    (JS, "    // it.skip('adds') \\"),
    # a string that can span lines is not read, also when the line shows both its ends
    (PY, '    source = """pytest.skip("later")"""'),
    (PY, "    source = \'\'\'@pytest.mark.skipif(True)\'\'\'"),
    (JAVA, '    String source = """@Ignore""";'),
    (KT, '    val source = """@Ignore"""'),
    (CS, '    var seen = """[Fact(Skip = "later")]""";'),
    (CS, '    var seen = @"[Fact(Skip = ""later"")]";'),
    (CS, '    var seen = $@"{name} [Fact(Skip = ""later"")]";'),
    (JS, "    const source = `describe.skip(\"sums\")`;"),
    (GO, "\tsource := `t.SkipNow()`"),
    # code runs inside this string
    (JS, "    const x = `${it.skip('adds', run)}`;"),
    (PY, "    x = f\"{pytest.skip('later')}\""),
    (PY, "    x = rf\"{pytest.skip('later')}\""),
    (PY, "    x = F'{pytest.skip(1)}'"),
    (CS, '    var x = $"{Mark("[Fact(Skip = 1)]")}";'),
    (KT, '    val x = "$name @Ignore"'),
    # a language whose strings are not read
    ("spec/ledger_spec.rb", '    source = "xit(1)"'),
])
def test_a_line_that_does_not_show_where_its_text_begins_is_counted(path, line):
    assert _counted(path, line)


def test_the_line_quoted_is_the_skipped_one_and_not_the_data_beside_it():
    [one] = loosened.said(_diff(CS, [], [r'    [InlineData("[Fact(Skip = \"x\")]")]',
                                         '    [Fact(Skip = "later")]']))
    assert one.startswith(f"`{CS}`: 1 test(s) told not to run (`[Fact(Skip = \"later\")]")


def test_removed_data_does_not_pay_for_a_test_newly_skipped():
    assert loosened.of_diff(_diff(PY, ['    source = "@pytest.mark.skip"'],
                                  ['@pytest.mark.skip(reason="later")']))


@contextmanager
def _within(seconds: int):
    """Fails the test, instead of hanging the suite, where the platform has an alarm."""
    if not hasattr(signal, "SIGALRM"):
        yield
        return

    def late(*_):
        raise AssertionError("the line was not read in time")

    before = signal.signal(signal.SIGALRM, late)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


_ESCAPES = r"\x00" * 5000


@pytest.mark.parametrize(("path", "opener", "marker", "counted"), [
    (PY, 'data = b"""', "pytest.skip()", True),
    (PY, "data = b\'\'\'", "pytest.skip()", True),
    (PY, 'data = "', "pytest.skip()", True),
    (PY, "# ", "pytest.skip()", False),
    (JAVA, 'String data = """', "@Ignore", True),
    (KT, 'val data = """', "@Ignore", True),
    (CS, 'var data = """', "[Fact(Skip = 1)]", True),
    (CS, 'var data = @"', "[Fact(Skip = 1)]", True),
    (CS, "var data = '", "[Fact(Skip = 1)]", True),
    (JS, "const data = `", "it.skip(1)", True),
    (JS, "/* ", "it.skip(1)", False),
    (GO, 'data := "', "t.SkipNow()", True),
])
def test_a_hostile_line_is_read_at_once(path, opener, marker, counted):
    with _within(5):
        assert _counted(path, f"{opener}{_ESCAPES} {marker}") is counted


@pytest.mark.parametrize(("path", "marker"), [
    (PY, "pytest.skip()"), (CS, "[Fact(Skip = 1)]"), (JS, "it.skip(1)"), (GO, "t.SkipNow()"),
    (JAVA, "@Ignore"), (KT, "@Ignore")])
def test_a_very_long_line_of_quotes_is_read_at_once(path, marker):
    paired = "\"a'\" 'b\"' " * 5000
    with _within(5):
        assert _counted(path, f"{paired}{marker}")
        assert _counted(path, f"{paired}\" {marker}")
        assert not _counted(path, f"{paired}\"{marker}\"")
