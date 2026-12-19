"""An unfinished pass's stream is read in time linear in its size, and its question is found (#871).

`parse_decision` and the three readers beside it looked for a block with patterns that searched to
the end of the text from every `{` and from every opening fence. Each of the first two rows puts one
of them back, and the guard, which measures how each reader's processor time grows from n to 4n,
must go red. The others take away what the one linear reader still has to do, and where a stopped
builder's question is looked for.
"""

TEST = "tests/test_an_unfinished_stream_is_read_in_time_linear_in_its_size.py"

GROWTH = TEST + "::test_a_stream_of_three_megabytes_is_read_linearly"

_DECISION = "beeverforge/contracts/decision.py"
_MACHINE = "beeverforge/orchestrator/machine.py"

MUTATIONS = [
    ("a bare object is searched for from every `{` again", _DECISION,
     '    if not blocks and (first := text.find("{")) >= 0:  # maybe a bare object\n'
     '        blocks = [text[first:text.rfind("}") + 1]]\n',
     '    if not blocks:\n'
     '        bare = re.search(r"\\{[\\s\\S]*\\"options\\"[\\s\\S]*\\}", text)\n'
     '        blocks = [bare.group(0)] if bare else []\n', GROWTH),

    ("a closing fence is searched for from every opening one again", _DECISION,
     '    opened = _FENCE_OPENS.search(text)\n'
     '    while opened and (closed := _FENCE_CLOSES.search(text, opened.end() + 1)):\n'
     '        blocks.append(text[opened.end():closed.start() + 1])\n'
     '        opened = _FENCE_OPENS.search(text, closed.end())\n',
     '    blocks = re.findall(r"```(?:json)?\\s*(\\{.*?\\})\\s*```", text, re.DOTALL)\n', GROWTH),

    ("a bare object ends at the first `}`, inside it", _DECISION,
     'text.rfind("}") + 1]]', 'text.find("}") + 1]]'),

    ("a bare object is not looked for", _DECISION,
     '    if not blocks and (first := text.find("{")) >= 0:',
     '    if False and (first := 0) >= 0:'),

    ("a text nested past what json reads ends the job's pass", _DECISION,
     "        except (ValueError, RecursionError):", "        except ValueError:"),

    ("a stopped builder's question is looked for in its stream alone", _MACHINE,
     "                dr = _decision_of(agent_result)\n",
     "                dr = parse_decision(agent_result.raw_output or agent_result.summary)\n"),
]
