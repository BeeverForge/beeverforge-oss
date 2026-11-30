"""#229: the board view says which stage each column is, and which are the queue and the backlog.

WHAT THE ROWS BREAK:
  1. the view (rows 1-9): the stage read from the platform's names instead of the board's row, or
     out of the columns' order; `pickup_status` ignored, the queue guessed, a backlog invented on
     a board without one, an unread board answered as an empty one, a row that cannot name its queue
     answered with a 500, and the three fields left out of either answer;
  2. the product role (rows 10-11): the fields never read, or never written to its board file;
  3. the default panel (rows 12-17): columns matched by name again, in the painted board or at the
     move; a view without keys left with no meaning; and a meaning filed under the wrong key.
"""

TEST = "tests/test_the_board_view_says_which_stage_each_column_is.py"
MEANINGS = "tests/test_the_panel_says_what_every_platform_column_means.py"

BASE = "beeverforge/adapters/board/base.py"
APP = "beeverforge/api/app.py"
MODEL = "beeverforge/product/model.py"
PANEL = "beeverforge/api/panel.html"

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
     # RE-PINNED (#689): a board with no columns answers as one that could not be read
     "        **column_view(proj, board, None if columnless else names),\n",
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

    # ── 3. the default panel ────────────────────────────────────────────────────────────────────
    ("the panel matches a column by its name again", PANEL,
     "  return _BCOL.find(c => keys ? c.key===key : c.name===name) || {tone:\"\", note:\"\"};\n",
     "  return _BCOL.find(c => c.name===name) || {tone:\"\", note:\"\"};\n"),

    ("a view with no keys is drawn with no meaning at all", PANEL,
     "  return _BCOL.find(c => keys ? c.key===key : c.name===name) || {tone:\"\", note:\"\"};\n",
     "  return _BCOL.find(c => c.key===key) || {tone:\"\", note:\"\"};\n"),

    ("a column mapped to no stage borrows a meaning from its name", PANEL,
     "  return _BCOL.find(c => keys ? c.key===key : c.name===name) || {tone:\"\", note:\"\"};\n",
     "  return _BCOL.find(c => c.key===key || c.name===name) || {tone:\"\", note:\"\"};\n"),

    ("the painted board stops handing the keys to the column it draws", PANEL,
     "    const meta = _bmeta(name, d), cards = placed[name] || [];\n",
     "    const meta = _bmeta(name), cards = placed[name] || [];\n"),

    ("a move into a renamed queue is not said to queue the card", PANEL,
     "  else if(_bmeta(column, _bd.data).pickup){\n",
     "  else if(_bmeta(column).pickup){\n"),

    ("a meaning is filed under a key the platform does not have", PANEL,
     'note:"machine-owned: review, CI, merge, staging", key:"in_review"},\n',
     'note:"machine-owned: review, CI, merge, staging", key:"review"},\n', MEANINGS),
]
