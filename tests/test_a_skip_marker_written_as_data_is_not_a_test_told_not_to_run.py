"""A test ABOUT skipped tests is not a test told not to run.

THE DEFECT. A skip marker handed to a test as data, inside a string, was counted as a skipped test:
the change was said to loosen the project's checks and was kept from merging by itself
(`policy/loosened.py`).

ONLY WHAT THE LINE SHOWS TO BE TEXT IS LEFT OUT: a marker inside a string or a comment that the
line itself opens. A marker in the code is counted, whatever its arguments are, and so is one on a
line that does not show where its quotes begin or end.
"""

from __future__ import annotations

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
    (CS, '    var seen = @"[Fact(Skip = ""later"")]";'),
    (CS, '    var seen = $@"{name} [Fact(Skip = ""later"")]";'),
    (CS, '    var seen = """[Fact(Skip = "later")]""";'),
    (CS, "    // [Fact(Skip = \"later\")] was here"),
    (CS, "    Run(); /* [Fact(Skip = \"later\")] */"),
    (CS, "    /* [Fact(Skip = \"later\")]"),
    (CS, '    [Fact(DisplayName = "says Skip = never")]'),
    (PY, '    source = "@pytest.mark.skip(reason=\'x\')\\ndef test_a(): pass"'),
    (PY, "    source = '@unittest.skip'"),
    (PY, '    source = """pytest.skip("later")"""'),
    (PY, "    source = '''@pytest.mark.skipif(True)'''"),
    (PY, r'    source = "say \"hi\" then pytest.skip()"'),
    (PY, "    run()  # pytest.skip() would hide this"),
    (JS, '    const source = "it.skip(\'adds\', () => {})";'),
    (JS, "    const source = 'xit(\"adds\")';"),
    (JS, "    const source = `describe.skip(\"sums\")`;"),
    (JS, "    // test.skip('adds') was here"),
    (JS, "    run(); /* xdescribe('sums') */"),
    (GO, '\tsource := "t.Skip(\\"later\\")"'),
    (GO, "\tsource := `t.SkipNow()`"),
    (GO, "\t// t.Skipf(\"later\")"),
    (JAVA, r'    String source = "@Disabled(\"later\")";'),
    (JAVA, '    String source = """@Ignore""";'),
    (JAVA, "    // @Disabled until the rates land"),
    (KT, '    val source = "@Ignore"'),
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
    (CS, 'the end */ [Fact(Skip = "later")]'),
    (CS, '// the end */ [Fact(Skip = "later")]'),
    (JS, "`); it.skip(`adds`, run)"),
    (JS, "    s.split(/'/); it.skip('adds', run)"),
    (JAVA, "     * @Disabled"),
    # code runs inside this string
    (JS, "    const x = `${it.skip('adds', run)}`;"),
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
