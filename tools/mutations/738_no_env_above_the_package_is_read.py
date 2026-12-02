"""#738: the command line and the panel read only the working directory's `.env` and the operator
file, never a `.env` in a directory above the installed package.

The defect was a bare `load_dotenv()`, which walks up from the package's directory to the root and
read another project's `.env`. Each row undoes one part: the named working-directory file in either
entry (back to the walk-up, or gone), and the operator file the command line reads after it.
"""

CLI = "beeverforge/cli.py"
APP = "beeverforge/api/app.py"

TEST = "tests/test_738_no_env_above_the_package_is_read.py"
ABOVE = TEST + "::test_a_env_above_the_package_is_never_read"
CWD = TEST + "::test_the_working_directorys_env_is_read_and_wins_over_the_operator_file"
OPERATOR = TEST + "::test_the_operator_file_is_still_read"
PANEL_ABOVE = TEST + "::test_the_panel_reads_no_env_above_the_package"
PANEL_CWD = TEST + "::test_the_panel_reads_the_working_directorys_env"

NAMED = '    load_dotenv(Path.cwd() / ".env")\n'

MUTATIONS = [
    ("THE FINDING: the command line walks up from the package for `.env`", CLI,
     NAMED, "    load_dotenv()\n", ABOVE),

    ("the command line does not read the working directory's `.env`", CLI,
     NAMED, "", CWD),

    ("the command line does not read the operator file", CLI,
     "    load_dotenv(_host_env())\n", "", OPERATOR),

    ("the panel walks up from the package for `.env`", APP,
     NAMED, "    load_dotenv()\n", PANEL_ABOVE),

    ("the panel does not read the working directory's `.env`", APP,
     NAMED, "", PANEL_CWD),
]
