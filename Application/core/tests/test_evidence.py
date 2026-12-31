"""Where a figure came from, and which objections can be true."""
import pytest

from core.tasks.evidence import known_values, sources, standing, unsourced

SALES = "region,amount\nNorth,1200.50\nSouth,800\n"


@pytest.mark.parametrize("text, stray", [
    ("Total: 2,000.50", ["2,000.50"]), ("North: $1,200.50", []), ("North: 1.200,50 €", []),
    ("South,800,1200.50", []),                                   # cells side by side
    ("About 1,201", []), ("About 1,300", ["1,300"]),             # rounded, and wrong
    ("Up 25%", ["25%"]), ("$5 each", ["$5"]),                    # small, but money and shares count
    ("Three of 12 rows, in 2027", []),                           # counts and years do not
    ("On 2027-02-06 at 14:30, 6/2/2027 or 06.02.2027", []), ("Part A1200 of v2.14.3", [])])
def test_a_figure_needs_a_source(text, stray):
    assert unsourced(text, known_values(SALES)) == stray


@pytest.mark.parametrize("worked_out, written", [("91.325", "91.33"), ("91.325", "91.32"), ("0.25", "25%"), ("-10", "10.0%")])
def test_a_rounded_figure_follows_from_the_exact_one(worked_out, written):
    assert unsourced(written, known_values(worked_out)) == []


def test_what_counts_as_a_source():
    def call(name, **args):
        return {"name": name, "args": args}
    found = sources([
        (call("calculate", expression="1200 + 800"), "1200 + 800 = 2000"),
        (call("calculate", expression="9999"), "9999 = 9999"),                                # vouches for itself
        (call("calculate", expression="9999 + 0"), "9999 + 0 = 9999"),
        (call("table_query", path="inputs/a.csv"), "sum of x: 5"),
        (call("table_query", path="files/mine.csv"), "sum of x: 6"), (call("table_query", path="mine.csv"), "sum of x: 6"),
        (call("read_file", path="files/mine.csv"), "7"), (call("notes", action="read"), "8"),
        (call("table_query", path="inputs/a.csv"), "status=failed reason=\"no column 9\"")], ["files/mine.csv"])
    assert found == ["2000", "sum of x: 5"]


def test_only_corrections_that_can_be_true_stand():
    work = "# Move\nThe date is **16 March 2027**.\nTotal: 1,500"
    kept, objection = standing([
        {"found": "16 March 2027", "should_be": "16 march 2027"}, {"found": "Total: 1500", "should_be": "Total: 1600"},
        {"found": "18,830", "should_be": "18,530"}, {"should_be": "the address"}, {"found": "", "should_be": "Total: 1500"}, {}],
        work)
    assert kept == ["'Total: 1500' is wrong. It should be: Total: 1600", "Missing: the address"]
    assert "are the same" in objection
