# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import uuid

PROJECT_ID = "0d1f6c2e-3a54-4a0e-9a47-5b6f0c1e2d33"


REPO = {"id": "5e0a7e55-6a5e-4d1b-8a4b-3f7a4d1c9e21", "name": "example-repo",
        "project": {"id": PROJECT_ID, "name": "example-project"}}


PR_DATA = {"pullRequestId": 7, "status": "active", "mergeStatus": "succeeded",
           "sourceRefName": "refs/heads/feature/x", "targetRefName": "refs/heads/main",
           "repository": REPO}


BUILD = "0609b952-1397-4640-95ec-e00a01b2c241"


def _evaluation(type_id, status, *, name, blocking=True, evaluation_id="auto"):
    """One `policy/evaluations` record, as Microsoft documents it."""
    record = {
        "artifactId": f"vstfs:///CodeReview/CodeReviewId/{PROJECT_ID}/7",
        "status": status,
        "configuration": {"isBlocking": blocking, "isEnabled": True,
                          "type": {"id": type_id, "displayName": "x"},
                          "settings": {"displayName": name}},
    }
    if evaluation_id == "auto":
        evaluation_id = str(uuid.uuid5(uuid.NAMESPACE_URL, name))
    if evaluation_id:
        record["evaluationId"] = evaluation_id
    return record


def _id(name):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, name))


class _Service:
    """One blocking build policy whose status moves as the service's would."""

    def __init__(self, *, refuse=None):
        self.status = "rejected"
        self.build_id = 100
        self.requeues = 0
        self.refuse = refuse

    def evaluations(self, _params):
        ev = _evaluation(BUILD, self.status, name="unit-tests")
        ev["context"] = {"buildId": self.build_id}
        return {"value": [ev]}

    def requeue(self, _params):
        if self.refuse:
            raise self.refuse
        self.requeues += 1
        self.status = "queued"
        return {"status": "queued"}

    def finishes(self, status):
        self.status = status
        self.build_id += 1
