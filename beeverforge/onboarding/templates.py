"""The repositories a pipeline's templates are read from: those the product declares (#1289).

An Azure pipeline that only `extends` a template kept in another repository says nothing on its own,
and `infer` reads one checkout. This is the reader the onboarding hands it. It clones a template's
repository when it is one THE PRODUCT DECLARES: the repositories of this run, the project's own, its
context repository, and the `sources:` of the context repository's declaration. Any other is
refused in a sentence, because a pipeline is a file of the repository being onboarded, and what it
names is not a reason for this deployment's credential to go and read it.
"""

from __future__ import annotations

import re
import shutil
from collections.abc import Iterable
from pathlib import Path

from beeverforge.onboarding.infer import TemplateRepository

#: What a pipeline calls a repository (`resources: repositories: type:`) that each forge serves.
_TYPE_OF = {"azure_devops": "git", "github": "github"}


class ProductTemplates:
    """`infer`'s `templates` for one project. Each repository is cloned once for each ref, and
    `close()` removes them."""

    def __init__(self, project, *, declared: Iterable[str] = ()) -> None:
        self.project = project
        product = getattr(project, "product", None)
        self.docs_repo = (getattr(product, "docs_repo", "") or "").strip()
        self.forge = getattr(project, "forge", None)
        own = (getattr(self.forge, "repo", "") or "").strip()
        self.declared = [r for r in dict.fromkeys([*declared, own, self.docs_repo]) if r]
        self._clones: dict[tuple[str, str], tuple[Path | None, str]] = {}
        self._sources_read = False
        self._sources_why = ""

    def __call__(self, wanted: TemplateRepository) -> tuple[Path | None, str]:
        kind = str(getattr(self.forge, "kind", "") or "")
        serves = _TYPE_OF.get(kind, "")
        if wanted.kind and serves and wanted.kind.lower() != serves:
            return None, (f"`{wanted.name}` is a repository of type `{wanted.kind}`, and this "
                          f"product's repositories are on `{kind}`")
        repo = self._declared_as(wanted.name)
        if not repo and not self._sources_read:
            self._read_the_sources()
            repo = self._declared_as(wanted.name)
        if not repo:
            return None, (f"`{wanted.name}` is not a repository this product declares (it declares "
                          f"{', '.join(f'`{r}`' for r in self.declared)}"
                          + (f"; {self._sources_why}" if self._sources_why else "")
                          + "). Name it in the product's `sources:` to have it read")
        # with no `ref:` Azure reads `main`, whatever the repository's default branch is
        return self._checkout(repo, wanted.ref or "refs/heads/main")

    def _declared_as(self, name: str) -> str:
        """The declared repository `name` is, or "". A BARE NAME IS IN THIS DEPLOYMENT'S AZURE
        PROJECT, whichever side writes it, as Azure reads it: the project has to agree, and where
        nobody can tell it, a bare name is only the same bare name."""
        _, home = self._azure()

        def whole(repo: str) -> str:
            known = self._without_organisation(repo)
            return f"{home}/{known}" if home and known and "/" not in known else known

        wanted = whole(name)
        return next((r for r in self.declared if wanted and whole(r) == wanted), "")

    def _azure(self) -> tuple[str, str]:
        """The organisation and the project of this deployment's forge, where it is Azure's."""
        from beeverforge.adapters.azure_devops import coordinates

        if getattr(self.forge, "kind", "") != "azure_devops":
            return "", ""
        organization, home = coordinates(self.project, ref=self.forge)
        return organization.lower(), home.lower()

    def _without_organisation(self, repo: str) -> str:
        """`repo` in its one spelling, less this deployment's own organisation: the forge puts
        that in every address itself, and cloned `acme/acme/shop/…` for `acme/shop/templates`."""
        from beeverforge.product.config import normalize_repo

        known, (organization, _) = normalize_repo(repo), self._azure()
        return known.removeprefix(f"{organization}/") if known.count("/") == 2 else known

    def _read_the_sources(self) -> None:
        """Adds the `sources:` the context repository declares: a run asked for one repository
        knows no other. Read only when a template asks for it, and once."""
        from beeverforge.product.sources import declared

        self._sources_read = True
        if not self.docs_repo:
            return
        docs, why = self._checkout(self.docs_repo, "")
        if docs is None:
            self._sources_why = f"its context repository could not be read: {why}"
            return
        said = declared(docs)
        self.declared = list(dict.fromkeys([*self.declared, *(s for _, s in said.sources)]))
        if said.error:
            self._sources_why = f"its context repository's declaration was not read: {said.error}"

    def _checkout(self, repo: str, ref: str) -> tuple[Path | None, str]:
        from beeverforge.adapters.forge.registry import clone_url_for
        from beeverforge.credentials import deployment_forge_token, forge_token_for
        from beeverforge.onboarding.propose_manifest import clone_for_proposal

        # a branch or a tag, which is what `git clone --branch` takes; none is the default branch
        base = ref.removeprefix("refs/heads/").removeprefix("refs/tags/")
        if base.startswith("refs/") or re.fullmatch(r"[0-9a-f]{40}", base):
            return None, f"its `ref: {ref}` is neither a branch nor a tag, which is what this reads"
        if (repo, base) not in self._clones:
            token = forge_token_for(self.project) or deployment_forge_token(self.project)
            at = self._without_organisation(repo) if self._azure()[0] else repo
            checkout, why = clone_for_proposal(
                clone_url=clone_url_for(self.project, at, token=token), base=base)
            self._clones[repo, base] = (checkout, "" if checkout else
                                        f"`{repo}`{f' at `{base}`' if base else ''} could not be "
                                        f"cloned: {why}")
        return self._clones[repo, base]

    def close(self) -> None:
        for checkout, _ in self._clones.values():
            if checkout is not None:
                shutil.rmtree(checkout, ignore_errors=True)
        self._clones.clear()
