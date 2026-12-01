"""#692, proven by breaking it — the stopped banner says its command once.

The guard under test is `tests/test_the_stopped_banner_says_its_command_once.py`.
"""

TEST = "tests/test_the_stopped_banner_says_its_command_once.py"
PANEL = "beeverforge/api/panel.html"

MUTATIONS = [
    ("the chip is drawn even when the sentence already carries the command", PANEL,
     "  if(fs.cmd && !String(line).includes(fs.cmd)) html+=",
     "  if(fs.cmd) html+="),

    ("the chip is never drawn, so a command the sentence lacks is lost", PANEL,
     "  if(fs.cmd && !String(line).includes(fs.cmd)) html+=",
     "  if(false) html+="),
]
