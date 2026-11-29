"""#229: the board view says which stage each column is, and which are the queue and the backlog.

WHAT THE ROWS BREAK:
  1. the view (rows 1-9): the stage read from the platform's names instead of the board's row, or
     out of the columns' order; `pickup_status` ignored, the queue guessed, a backlog invented on
     a board without one, an unread board answered as an empty one, a row that cannot name its queue
     answered with a 500, and the three fields left out of either answer;
  2. the product role (rows 10-11): the fields never read, or never written to its board file.
"""

TEST = "tests/test_the_board_view_says_which_stage_each_column_is.py"

BASE = "beeverforge/adapters/board/base.py"
APP = "beeverforge/api/app.py"
MODEL = "beeverforge/product/model.py"

MUTATIONS = [
    # ── 1. the view ─────────────────────────────────────────────────────────────────────────────
    ("a column's stage is read from the platform's names, so a renamed column has none", BASE,
     '        "column_keys": [stage_key(board, name) for name in names],\n',
     '        "column_keys": [stage_key(None, name) for name in names],\n'),

    ("the keys stop being in the order of the columns", BASE,
     '        "column_keys": [stage_key(board, name) for name in names],\n',
     '        "column_keys": [stage_key(board, name) for name in sorted(names)],\n'),

    ("the queue the poller reads first, `pickup_status`, is not asked", BASE,
     '    declared = project.tracker.options.get("pickup_status")\n',
     '    declared = None\n'),

    ("the queue is guessed as the platform's own word", BASE,
     "    return said if isinstance(said, str) and said else None\n",
     '    return "TO-DO"\n'),

    ("a board with no backlog is given the platform's word for one", BASE,
     '        "backlog_column": stage_column(board, "backlog", existing=True, names=names) or None,\n',
     '        "backlog_column": stage_column(board, "backlog", names=names) or None,\n'),

    ("a board that could not be read is answered as one with no columns", BASE,
     '        return {"column_keys": None, "pickup_column": None, "backlog_column": None}\n',
     '        return {"column_keys": [], "pickup_column": None, "backlog_column": None}\n'),

    ("a row that cannot name its queue is a traceback on the board's read", BASE,
     '    except Exception as exc:  # noqa: BLE001 — a board that cannot say is not a traceback\n'
     '        log.warning("could not ask %s which column work is picked up from (%s)",\n',
     '    except TypeError as exc:\n'
     '        log.warning("could not ask %s which column work is picked up from (%s)",\n'),

    ("the board's read leaves the three fields out", APP,
     "        **column_view(proj, board, names),\n",
     ""),

    ("a project with no board is answered without the three fields", APP,
     '"board": False, "card": None, **column_view(proj, None, None)}\n',
     '"board": False, "card": None}\n'),

    # ── 2. the product role ─────────────────────────────────────────────────────────────────────
    ("the role never reads which stage a column is", MODEL,
     '            out.update(column_view(member, made, out["columns"]))\n',
     ""),

    ("the role's board file does not say it", MODEL,
     '                      *_stage_lines(board), ""]\n',
     '                      ""]\n'),
]
