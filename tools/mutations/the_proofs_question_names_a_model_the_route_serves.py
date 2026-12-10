"""`beeverforge box prove` asks its one question with a model the project's route serves (#919).

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/the_proofs_question_names_a_model_the_route_serves.py

Row 1 is the defect as it shipped on claude: the proof's harness was the executor build, whose
planner slot is empty, so with no `BEEVERFORGE_PLANNER_MODEL` the question went out with no
`--model`. Row 2 is the fill that overrides a planner tier the deployment DID set. Row 3 invents a
model for a project that chose none. Row 4 fills the slot from a judging role's model instead of
the one the tickets run. Row 5 builds the proof's harness from some other role than the one that
writes the code. Row 6 is the proof asking through the plain executor again. Row 7 is the fix made
in the wrong place: the claude `ask` itself falling back to the executor's slot, which moves every
judging role that chose no model.
"""

TEST = "tests/test_740_box_prove_asks_the_harness_in_an_image_box.py"

REGISTRY = "beeverforge/adapters/agent/registry.py"
PROOF = "beeverforge/box_prove.py"
CLAUDE = "beeverforge/adapters/agent/claude_code.py"

MUTATIONS = [
    ("TODAY'S DEFECT on claude: the planner slot stays empty, so the question has no --model",
     REGISTRY,
     "        agent.planner_model = agent.executor_model\n",
     "        pass\n"),

    ("the fill overrides a planner tier the deployment set", REGISTRY,
     '    if not getattr(agent, "planner_model", None) and getattr(agent, "executor_model", None):',
     '    if getattr(agent, "executor_model", None):'),

    ("a project that chose no model is asked with one this code made up", REGISTRY,
     '    if not getattr(agent, "planner_model", None) and getattr(agent, "executor_model", None):\n'
     "        agent.planner_model = agent.executor_model",
     '    if not getattr(agent, "planner_model", None):\n'
     '        agent.planner_model = agent.executor_model or "made-up-1"'),

    ("the slot is filled from the reviewer's model, not the one the tickets run", REGISTRY,
     "        agent.planner_model = agent.executor_model",
     '        agent.planner_model = model_for(project, "reviewer") or agent.executor_model'),

    ("the proof's harness is not built from the one that writes the code", REGISTRY,
     "    agent = build_executor(project, log_dir=log_dir)",
     "    agent = build_reviewer(project)",
     "tests/test_the_proof_on_the_host.py"),

    ("the proof asks through the plain executor again", PROOF,
     "        from beeverforge.adapters.agent.registry import build_prover",
     "        from beeverforge.adapters.agent.registry import build_executor as build_prover"),

    ("THE WRONG PLACE: the claude `ask` itself falls back to the executor's slot", CLAUDE,
     '        ctx = AgentContext(ticket=Ticket(id=phase, title=phase, objective=phase, repo=""))\n'
     "        return self._invoke(sandbox, workspace, prompt, phase,\n"
     "                            tools=_READONLY_TOOLS, model=self.planner_model, context=ctx,",
     '        ctx = AgentContext(ticket=Ticket(id=phase, title=phase, objective=phase, repo=""))\n'
     "        return self._invoke(sandbox, workspace, prompt, phase,\n"
     "                            tools=_READONLY_TOOLS,\n"
     "                            model=self.planner_model or self.executor_model, context=ctx,"),
]
