"""The research questions are defined once (analysis/rqs.py): three, in the paper's order, and every table a
question names has a description in the summary. Detection and RaQuN stand next to them, with tables of their own."""

from analysis import summary
from analysis.rqs import DETECTION, DETECTION_TABLES, RAQUN_TABLES, RQS


def test_the_three_questions_name_described_tables():
    assert [rq.id for rq in RQS] == ["RQ1", "RQ2", "RQ3"]  # the id is the place in RQS
    assert [rq.slug for rq in RQS] == ["content", "normalization", "agreement"]
    for rq in RQS:
        assert rq.question and rq.heading() == f"## {rq.id} {rq.title}"
        for table in rq.tables:
            assert table in summary.FILES, (rq.id, table)
    assert all(table in summary.FILES and "raqun" in table for table in RAQUN_TABLES)  # RaQuN's files are marked
    assert not [t for rq in RQS for t in rq.tables if "raqun" in t]  # and no question rests on one
    assert all(table in summary.FILES for table in DETECTION_TABLES)  # Detection's files are described too
    assert DETECTION not in [rq.title for rq in RQS]  # and it is no numbered question
    assert not set(DETECTION_TABLES) & {t for rq in RQS for t in rq.tables}
