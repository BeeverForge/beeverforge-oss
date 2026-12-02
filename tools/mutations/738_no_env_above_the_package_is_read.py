"""#738: the command line and the panel read only the working directory's `.env` and the operator
file, never a `.env` in a directory above the installed package or above the working directory.

The defect was a bare `load_dotenv()`, which walks up from the package's directory to the root and
read another project's `.env`. Each row undoes one part: the named working-directory file in either
entry (back to the walk-up from the package, to a walk-up from the working directory, or gone), and
the operator file the command line reads after it.

THE WALK FROM THE WORKING DIRECTORY IMPORTS ITS OWN NAME. Neither module imports `find_dotenv`, so
a cut to a bare `load_dotenv(find_dotenv(usecwd=True))` would go red on a `NameError` whatever the
test asserted. `FROM_CWD` carries the import with it: its rows go red only on the token that was
read from the `.env` above the working directory.
"""

CLI = "beeverforge/cli.py"
APP = "beeverforge/api/app.py"

TEST = "tests/test_738_no_env_above_the_package_is_read.py"
ABOVE = TEST + "::test_a_env_above_the_package_is_never_read"
CWD = TEST + "::test_the_working_directorys_env_is_read_and_wins_over_the_operator_file"
OPERATOR = TEST + "::test_the_operator_file_is_still_read"
PANEL_ABOVE = TEST + "::test_the_panel_reads_no_env_above_the_package"
PANEL_CWD = TEST + "::test_the_panel_reads_the_working_directorys_env"
ABOVE_CWD = TEST + "::test_a_env_above_the_working_directory_is_never_read"
PANEL_ABOVE_CWD = TEST + "::test_the_panel_reads_no_env_above_the_working_directory"

NAMED = '    load_dotenv(Path.cwd() / ".env")\n'
FROM_CWD = ("    from dotenv import find_dotenv\n"
            "    load_dotenv(find_dotenv(usecwd=True))\n")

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

    ("the command line walks up from the working directory for `.env`", CLI,
     NAMED, FROM_CWD, ABOVE_CWD),

    ("the panel walks up from the working directory for `.env`", APP,
     NAMED, FROM_CWD, PANEL_ABOVE_CWD),
]
