# ruff: noqa: E501
"""No field the model writes into the memory holds a name (review of #1097).

Run:  .venv/bin/python tools/mutate.py tools/mutations/what_the_model_writes_into_the_memory_names_nobody.py

Row 1 is the defect: the topic is stored as the model wrote it. Row 2 scrubs it of the speaker
alone, not of every name the product knows. Row 3 drops the topic instead of scrubbing it.
"""

TEST = "tests/test_what_the_model_writes_into_the_memory_names_nobody.py"

REMEMBER = "beeverforge/product/remember.py"

MUTATIONS = [
    ("the topic the model wrote is stored as written", REMEMBER,
     '        about = scrub(topic, span.people) if topic else ""', "        about = topic"),

    ("the topic is scrubbed of the speaker alone, not of every name the product knows", REMEMBER,
     '        about = scrub(topic, span.people) if topic else ""',
     '        about = scrub(topic, [by]) if topic else ""'),

    ("the topic is thrown away instead of scrubbed", REMEMBER,
     '        about = scrub(topic, span.people) if topic else ""', '        about = ""'),
]
