"""#863: the worker, the starter and the schedule read only the working directory's `.env` and the
operator file, never a `.env` in a directory above the installed package.

The defect was a bare `load_dotenv()` in each `main`, which walks up from the package's directory to
the root and read another project's `.env`. For each entry point, three rows undo one part each:
the named working-directory file back to the walk-up from the package, the named file gone, and the
operator file gone. Each row targets the one test that proves that part.
"""

WORKER = "beeverforge/runtime/temporal/worker.py"
STARTER = "beeverforge/runtime/temporal/starter.py"
SCHEDULE = "beeverforge/runtime/temporal/schedule.py"

TEST = "tests/test_863_the_temporal_entry_points_read_no_env_above_the_package.py"

# The worker's first load keeps its comment, so the line stays unique in the file.
WORKER_NAMED = '    load_dotenv(Path.cwd() / ".env")  # bot credentials + Claude token for the activities\n'
WORKER_BARE = "    load_dotenv()  # bot credentials + Claude token for the activities\n"
NAMED = '    load_dotenv(Path.cwd() / ".env")\n'
OPERATOR = '    load_dotenv(operator_path("env"))\n'

MUTATIONS = [
    ("THE FINDING: the worker walks up from the package for `.env`", WORKER,
     WORKER_NAMED, WORKER_BARE, TEST + "::test_the_worker_reads_no_env_above_the_package"),

    ("the worker does not read the working directory's `.env`", WORKER,
     WORKER_NAMED, "", TEST + "::test_the_worker_reads_the_working_directorys_env_and_it_wins"),

    ("the worker does not read the operator file", WORKER,
     OPERATOR, "", TEST + "::test_the_worker_reads_the_operator_file"),

    ("the starter walks up from the package for `.env`", STARTER,
     NAMED, "    load_dotenv()\n", TEST + "::test_the_starter_reads_no_env_above_the_package"),

    ("the starter does not read the working directory's `.env`", STARTER,
     NAMED, "", TEST + "::test_the_starter_reads_the_working_directorys_env_and_it_wins"),

    ("the starter does not read the operator file", STARTER,
     OPERATOR, "", TEST + "::test_the_starter_reads_the_operator_file"),

    ("the schedule walks up from the package for `.env`", SCHEDULE,
     NAMED, "    load_dotenv()\n", TEST + "::test_the_schedule_reads_no_env_above_the_package"),

    ("the schedule does not read the working directory's `.env`", SCHEDULE,
     NAMED, "", TEST + "::test_the_schedule_reads_the_working_directorys_env_and_it_wins"),

    ("the schedule does not read the operator file", SCHEDULE,
     OPERATOR, "", TEST + "::test_the_schedule_reads_the_operator_file"),
]
