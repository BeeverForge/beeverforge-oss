"""A product admin asked the role for the link of a delivered card's pull request and was told the card
had none: the engine's last row of a delivered job (`done`) carries no `pr_url`, while the job's own
record kept it at `pr_open` and at the merge (#999, measured on a real deployment on
2026-12-09). The card the role reads names the pull request its job opened."""
from beeverforge.product import model as m

PR = "https://forge.example/acme/web/pullrequest/2805"


def _records(project, kind, **_):
    assert (project, kind) == ("web", "job")
    # THE RECORD'S OWN SHAPE, read on a real deployment: the card is `ticket`, there is no `issue`
    return [{"kind": "job", "ticket": "58", "state": "pr_open", "pr_url": PR},
            {"kind": "job", "ticket": "58", "state": "merged", "pr_url": PR},
            {"kind": "job", "ticket": "58", "state": "done", "pr_url": ""},
            {"kind": "job", "ticket": "61", "state": "done", "pr_url": ""}]


def _card(ref: str) -> dict:
    return {"ref": ref, "title": "A card", "state": "closed", "column": "Done", "body": "x",
            "comments": []}


def _names():
    return type("Names", (), {"requester": staticmethod(lambda who: who or "(nobody)")})()


def test_the_model_of_a_product_names_the_pull_request_of_a_delivered_card(monkeypatch):
    """THE CALL in `_one_member`, which the helper's own tests cannot see: the model built for the
    role names the pull request on the card file it renders."""
    from types import SimpleNamespace

    from beeverforge.observability import query

    monkeypatch.setattr(query, "records_of_kind", _records)
    for name in ("_threads", "_pulls"):
        monkeypatch.setattr(m, name, lambda *a, **k: {})
    monkeypatch.setattr(m, "_board_of", lambda *a, **k: {"cards": [_card("58")]})
    monkeypatch.setattr(m, "_release_of", lambda *a, **k: None)
    monkeypatch.setattr(m, "_loops_of", lambda *a, **k: [])
    model = m.ProductModel(key="web", members=["web"])
    member = SimpleNamespace(name="web", product=None, people={})
    jobs = [{"project": "web", "issue": "58", "status": "completed", "state": "done"}]

    m._one_member(model, member, {"jobs": jobs})

    card = m._card_files(model, "web", _names())[f"{m.CARDS_DIR}/web-{m._card_file('58')}.md"]
    assert f"- pull requests: {PR}" in card, card


def test_the_card_number_is_the_same_with_or_without_the_hash(monkeypatch):
    from beeverforge.observability import query

    monkeypatch.setattr(query, "records_of_kind", _records)
    finished = [{"issue": "#58", "status": "completed", "state": "done", "detail": {}}]

    m._pull_requests_of_finished("web", finished)

    assert finished[0].get("pr_urls") == [PR]


def test_a_delivered_job_names_the_pull_request_its_record_kept(monkeypatch):
    from beeverforge.observability import query

    monkeypatch.setattr(query, "records_of_kind", _records)
    finished = [{"issue": "58", "status": "completed", "state": "done", "detail": {}},
                {"issue": "61", "status": "completed", "state": "done", "detail": {}}]

    m._pull_requests_of_finished("web", finished)

    card = m._render_card("web", _card("58"), [finished[0]], [], _names())
    assert f"- pull requests: {PR}" in card, card
    other = m._render_card("web", _card("61"), [finished[1]], [], _names())
    assert "- pull requests: (none linked)" in other, "a job that opened no pull request got one"


def test_a_record_that_cannot_be_read_leaves_the_card_as_it_was(monkeypatch, caplog):
    from beeverforge.observability import query

    def unreadable(*_, **__):
        raise query.StoreUnreadable("the store did not answer")

    monkeypatch.setattr(query, "records_of_kind", unreadable)
    finished = [{"issue": "58", "status": "completed", "state": "done", "detail": {}}]

    with caplog.at_level("INFO", logger="beeverforge.product"):
        m._pull_requests_of_finished("web", finished)

    assert "pr_urls" not in finished[0]
    assert "BEEVERFORGE_PRODUCT_PULLS_UNREAD" in caplog.text


def test_a_job_that_kept_its_pull_request_is_not_read_again(monkeypatch):
    from beeverforge.observability import query

    read: list[tuple] = []

    def counted(*args, **kwargs):
        read.append(args)
        return []

    monkeypatch.setattr(query, "records_of_kind", counted)
    finished = [{"issue": "58", "status": "completed", "detail": {"pr_url": PR}}]

    m._pull_requests_of_finished("web", finished)

    assert read == [], "the record was read for a job that already names its pull request"

    assert f"- pull requests: {PR}" in m._render_card("web", _card("58"), finished, [], _names())


def test_a_card_with_several_pull_requests_names_every_one_in_order(monkeypatch):
    from beeverforge.observability import query

    second = "https://forge.example/acme/web/pullrequest/2811"
    monkeypatch.setattr(query, "records_of_kind", lambda *a, **k: [
        {"kind": "job", "ticket": "58", "state": "pr_open", "pr_url": PR},
        {"kind": "job", "ticket": "58", "state": "merged", "pr_url": PR},
        {"kind": "job", "ticket": "58", "state": "pr_open", "pr_url": second},
        {"kind": "job", "ticket": "58", "state": "done", "pr_url": ""}])
    finished = [{"issue": "58", "status": "completed", "state": "done", "detail": {}}]

    m._pull_requests_of_finished("web", finished)

    card = m._render_card("web", _card("58"), finished, [], _names())
    assert f"- pull requests: {PR}, {second}\n" in card, card
