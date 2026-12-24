"""The trigger axis: how a deployment learns that a project changed (#273).

`poll` is the default and today's schedule; `http` adds an authenticated receiver for the
platform's own `project P changed` notification and leaves polling in place as the fallback.
"""
