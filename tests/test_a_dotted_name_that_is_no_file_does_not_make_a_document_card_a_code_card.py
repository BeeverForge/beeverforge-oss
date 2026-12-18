"""A DOTTED NAME IS NOT A FILE UNLESS IT ENDS AS A FILE'S NAME DOES (`delivery._PATH`).

A card that only has to deliver a design record named, in its text, a permission of the shape
`orders.approve`. `_code_signs` read it as a file called `approve` in the code repository and
relabelled the card as one that delivers code AND documents, so the card went down the code path:
a commit, the gates, a pull request. The sister card, without that name, took minutes.

What is pinned:

  1. a name with dots that is a permission, a setting key, a method or a package is no path, bare
     or with a folder in front of it;
  2. the files the rule has always protected are still paths: a file with a folder, a bare file
     name in backticks, every common extension, in any case;
  3. a card that names such a name and asks for a record delivers documents only, and one that
     names a real code file still delivers both.
"""

from __future__ import annotations

import pytest

from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
from beeverforge.product import delivery
from beeverforge.product.delivery import BOTH, DOCUMENTS, delivery_of

RECORDS = "design-records"


def _card(objective: str, *, title: str = "ADR proposal: who may approve an order",
          criteria=("The record says who may approve.",), context: str = "") -> Ticket:
    return Ticket(id="#7", title=title, objective=objective, context=context, repo="acme/shop",
                  acceptance_criteria=[AcceptanceCriterion(text=c) for c in criteria])


NOT_FILES = [
    "orders.approve",             # a permission
    "billing.invoices.read",      # a permission with a namespace
    "feature.flags.enabled",      # a setting key
    "app.settings.timeout",       # a setting key
    "OrderService.approve",       # a method
    "Cart.total_price",           # a method or attribute
    "com.acme.shop",              # a package
    "user.profile",               # a resource and an action
    "payments.refund",
    "v2.4.1",                     # a version number
    "api.example.com",            # a host name
    "shop.example.org",           # a host name
    "v10.0.2-rc.1",               # a version number with a pre-release
    "Cart.addItem",               # a method call
    "settings.max_retries",       # a setting key
]


@pytest.mark.parametrize("name", NOT_FILES)
def test_a_dotted_name_in_backticks_that_is_no_file_is_no_path(name):
    card = _card(f"Write the record. Only holders of `{name}` may do it.")
    assert delivery.paths_named(card) == []
    assert delivery._code_signs(card, RECORDS) == ""


@pytest.mark.parametrize("name", NOT_FILES)
def test_a_dotted_name_after_a_folder_that_is_no_file_is_no_path(name):
    card = _card(f"Write the record. The scope is checked at api/{name} on the way in.")
    assert delivery.paths_named(card) == []
    assert delivery._code_signs(card, RECORDS) == ""


@pytest.mark.parametrize("name", NOT_FILES)
def test_a_record_card_naming_a_permission_delivers_documents_only(name):
    card = _card(f"Write the design record. Approving needs `{name}`.",
                 criteria=(f"The record says `{name}` is required.",))
    decided = delivery_of(card, context=True, records_dir=RECORDS)
    assert decided.kind == DOCUMENTS and "code" not in decided.why


@pytest.mark.parametrize("path", [
    "src/jobs/run.py", "web/app/page.tsx", "docs/adr/0003-x.md", "config/app.yaml",
    "config/app.YML", "db/schema.sql", "infra/main.tf", "src/Shop/Cart.cs", "ui/styles.scss",
    "tools/build.sh", "api/openapi.json", "pkg/go.mod", "app/models/user.rb",
])
def test_a_file_with_a_folder_is_still_a_path(path):
    card = _card(f"Write the record and change {path}.")
    assert delivery.paths_named(card) == [path]


@pytest.mark.parametrize("name", ["setup.py", "package.json", "main.go", "pom.xml", "Cargo.toml",
                                  "README.md", "tox.ini", "Setup.PY"])
def test_a_bare_file_name_in_backticks_is_still_a_path(name):
    card = _card(f"Write the record and change `{name}`.")
    assert delivery.paths_named(card) == [name]


@pytest.mark.parametrize("path", [
    "Views/Home/Index.cshtml", "Pages/Orders.razor", "src/Shop/Shop.fsproj", "build/Common.props",
    "build/Common.targets", "src/Web/Web.config", "ui/MainWindow.xaml", "Resources/Texts.resx",
    "lib/shop/cart.ex", "web/views/cart.ejs", "docs/guide.mdx", "features/checkout.feature",
    "policy/merge.rego", "db/schema.prisma", "data/events.jsonl", "tests/orders.http",
])
def test_a_file_of_a_stack_whose_endings_are_less_common_is_still_a_path(path):
    """THE LIST IS WIDE ON PURPOSE: a file read as no file can take the code out of a card that
    asked for code and a record, which costs more than a name read as a file."""
    card = _card(f"Write the record and change {path}.")
    assert delivery.paths_named(card) == [path]
    decided = delivery_of(card, context=True, records_dir=RECORDS)
    assert decided.kind == BOTH and path in decided.why


def test_a_bare_name_in_prose_is_still_no_path():
    assert delivery.paths_named(_card("Write the record about Node.js and appsettings.json.")) == []


def test_a_record_card_that_names_a_code_file_still_delivers_both():
    card = _card("Write the record and cache the answer in `src/orders.py`.")
    decided = delivery_of(card, context=True, records_dir=RECORDS)
    assert decided.kind == BOTH and "src/orders.py" in decided.why


def test_a_real_file_beside_a_permission_is_the_only_thing_named():
    card = _card("Write the record: `orders.approve` is checked in `src/orders.py`.")
    assert delivery.paths_named(card) == ["src/orders.py"]


# ── what ends like a file stays a file, on purpose ──────────────────────────────────────────────

LOOKS_LIKE_A_FILE = ["response.json", "app.config", "mutex.lock", "session.cmd"]


@pytest.mark.parametrize("name", LOOKS_LIKE_A_FILE)
def test_a_name_that_ends_like_a_file_is_read_as_one_and_the_card_is_both(name):
    """THE TWO MISTAKES DO NOT COST THE SAME. A setting key, a method or a host whose last label is
    also an ending cannot be told from a file by its text, and it is read as one: the record card
    goes down the longer path and, its pass having written only the document, still delivers it
    (`test_a_card_of_code_and_a_record_whose_pass_wrote_only_the_record_hands_the_record_back`),
    where a file read as no file would take the code out of a card that asked for it."""
    card = _card(f"Write the record. It reads `{name}`.")
    assert delivery.paths_named(card) == [name]
    assert delivery_of(card, context=True, records_dir=RECORDS).kind == BOTH


@pytest.mark.parametrize("path", [
    "contracts/Token.sol", "build/plugins.sbt", "pkg/shop.cabal", "web/module.wasm",
    "libs/shop.jar", "dist/site.zip", "lib/shop.gemspec", "src/Shop.vhd", "dist/app.whl",
    "Pods/Shop.podspec", "firmware/main.ino", "src/boot.asm", "certs/ca.pem", "app/x.pyc",
])
def test_the_endings_the_old_pattern_took_are_still_paths(path):
    """The old pattern took any letter ending up to seven characters; a card that names only such a
    file beside a record was code and a document, and still is."""
    card = _card(f"Write the record and change {path}.")
    assert delivery.paths_named(card) == [path]
    assert delivery_of(card, context=True, records_dir=RECORDS).kind == BOTH
