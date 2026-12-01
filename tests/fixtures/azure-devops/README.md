# Azure DevOps samples (#743)

`build_log_failed_record.json` is NOT a recording. It was written by hand, and it is a wrapper
the tests unpack, not one API response: `record` is the shape of one failed record of
`GET {org}/{project}/_apis/build/builds/{buildId}/timeline` (`name`, `result`, `log.id`), and
`log` the shape of `GET {org}/{project}/_apis/build/builds/{buildId}/logs/{logId}` as a JSON
list (`count`, `value`, one string per line). No tool or API version produced it. The timestamps and the agent path
are placeholders.

What the tests rely on is only that a failing step's log line carries `##[error]` after its
timestamp. Replace this file with recorded responses, naming the API version and the requests,
when they are at hand.
