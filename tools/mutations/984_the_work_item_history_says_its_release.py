"""#984: published work-item history says which release each item is planned for, proven red.

The guard is `tests/test_every_tracker_yields_the_same_work_item_fields.py` for the four adapters
(GitHub's milestone, Jira's first fix version, Azure Boards' iteration path, absent on the file
board, blank folded to None) and `tests/test_a_projects_work_item_history_is_published_through_its_sink.py`
for the republish rule: moving an item to another release republishes it, and an update that
changes no published field publishes nothing.
"""

TEST = "tests/test_every_tracker_yields_the_same_work_item_fields.py"
PUBLISHED = "tests/test_a_projects_work_item_history_is_published_through_its_sink.py"
BASE = "beeverforge/adapters/tracker/base.py"
GITHUB = "beeverforge/adapters/tracker/github.py"
JIRA = "beeverforge/adapters/tracker/jira.py"
AZURE = "beeverforge/adapters/tracker/azure_devops.py"
LOCAL = "beeverforge/adapters/tracker/local.py"
HISTORY = "beeverforge/observability/work_history.py"

MUTATIONS = [
    ("a blank release is published as an empty string", BASE,
     '    @field_validator("type", "parent", "column", "opened_at", "closed_at", "closing_reason",\n'
     '                     "release", mode="before")\n',
     '    @field_validator("type", "parent", "column", "opened_at", "closed_at", "closing_reason",\n'
     '                     mode="before")\n'),

    ("the release is not published, even when the tracker gave it", BASE,
     '        return self.model_dump(exclude_none=True, exclude={"updated_at"})\n',
     '        return self.model_dump(exclude_none=True, exclude={"updated_at", "release"})\n'),

    ("GitHub's history query asks for no milestone", GITHUB,
     '            " milestone { title }"\n',
     ''),

    ("GitHub's history item reads no milestone", GITHUB,
     '            release=((node.get("milestone") or {}).get("title") or None),\n',
     '            release=None,\n'),

    ("Jira's history fields ask for no fix versions", JIRA,
     '                       "resolution", "updated", "fixVersions"]\n',
     '                       "resolution", "updated"]\n'),

    ("Jira publishes the last fix version instead of the first", JIRA,
     '            release=((((fields.get("fixVersions") or [None])[0] or {}).get("name")) or None),\n',
     '            release=((((fields.get("fixVersions") or [None])[-1] or {}).get("name")) or None),\n'),

    ("Azure Boards' history fields ask for no iteration path", AZURE,
     '                   "System.ChangedDate,System.IterationPath")\n',
     '                   "System.ChangedDate")\n'),

    ("Azure Boards' history item reads no iteration path", AZURE,
     '            release=fields.get("System.IterationPath") or None,\n',
     '            release=None,\n'),

    ("the file board invents a release it does not keep", LOCAL,
     '                          closing_reason=(reasons.get(r["closed_reason"] or "")\n'
     '                                          if r["state"] == "closed" else None),\n'
     '                          updated_at=r["updated_at"] or "")\n',
     '                          closing_reason=(reasons.get(r["closed_reason"] or "")\n'
     '                                          if r["state"] == "closed" else None),\n'
     '                          release="Backlog", updated_at=r["updated_at"] or "")\n'),

    ("the published work-item history leaves the release out", HISTORY,
     "    body = item.published()\n",
     '    body = {k: v for k, v in item.published().items() if k != "release"}\n',
     PUBLISHED),
]
