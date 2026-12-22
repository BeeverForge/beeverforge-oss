"""OpenTelemetry export row cuts."""
TEST = "tests/test_otel_export.py"
MUTATIONS = [
    ("no event row", "beeverforge/observability/registry.py",
     '    "memory": _memory_event,\n    "otel": _otel_event,\n}',
     '    "memory": _memory_event,\n}'),
    ("no metrics row", "beeverforge/observability/registry.py",
     '    "memory": _memory_metrics,\n    "otel": _otel_metrics,\n}',
     '    "memory": _memory_metrics,\n}'),
    ("default otel", "beeverforge/observability/registry.py",
     'DEFAULT_EVENT_SINK = "file"', 'DEFAULT_EVENT_SINK = "otel"'),
    ("headers not via store", "beeverforge/observability/otel.py",
     '        found = credential_store.look(reference, quiet=True)',
     '        found = type("_Found", (), {"value": os.environ.get(reference), "refused": ""})()'),
    ("headers dropped", "beeverforge/observability/otel.py",
     '        out[name] = value', '        out[name] = ""'),
    ("5xx accepted", "beeverforge/observability/otel.py",
     '        if not 200 <= response.status < 300:\n            raise OtelExportError(f"HTTP {response.status}")',
     '        if False:\n            raise OtelExportError(f"HTTP {response.status}")'),
    ("endpoint unchecked", "beeverforge/observability/otel.py",
     '    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:\n        raise ValueError(f"{ENDPOINT_ENV} carries userinfo, a query or a fragment")',
     '    if False:\n        raise ValueError(f"{ENDPOINT_ENV} carries userinfo, a query or a fragment")'),
    ("empty log body", "beeverforge/observability/otel.py",
     '            "body": {"stringValue": str(event.message)}, "attributes": attributes,',
     '            "body": {"stringValue": ""}, "attributes": attributes,'),
    ("no dimensions", "beeverforge/observability/otel.py",
     '            out.append({"key": f"beeverforge.{field}", "value": {"stringValue": str(value)}})',
     '            pass'),
    ("metrics row cannot forget", "beeverforge/observability/otel.py",
     '    def forget(self, project: str, *, kind: str) -> int:\n'
     '        """This sink keeps no rows, so nothing of the client\'s is held to delete."""\n'
     '        return 0\n',
     ''),
]
