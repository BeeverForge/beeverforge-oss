"""What a forge, a tracker and a board may do beside their ports: one table, asked one way.

THE PORTS (`forge/base.py`, `tracker/base.py`, `board/base.py`) SAY WHAT EVERY ROW HAS. The rest is
optional, and was asked for by name where it was needed: `getattr(forge, "rerun_failed", None)`. A
row without the name degraded in silence, nobody could say what was lost on which vendor, and the
first to learn it was the person a card stopped for.

SO EACH OPTIONAL NAME HAS ONE ROW HERE:

  lost       what people lose without it, in their words. None for a FACT a row states about itself
             (a limit, a cost, a spelling): a row that does not state it loses nobody anything.
  instead    what the platform does where the name is missing.
  lacks      the shipped adapters that do not have it, each with the reason.
  needless   the shipped adapters that do not have it and lose nothing by it, each with the reason.

An adapter in neither list has it. `tests/test_what_each_forge_can_do_is_declared_and_true.py` holds
the table to the adapters in both directions, and the core to the table: a name asked for anywhere
that is not here fails, and so does a bare `getattr` for one.

THE CORE ASKS `FORGE.ask(forge, "rerun_failed")`: what the row has under the name, or the default.
A row from outside this repository is asked the same way, and `missing` reads what it lacks off the
row itself. Nothing here imports a vendor, reads a setting or makes a call."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field

from beeverforge.contracts.forge_capabilities import undeclared

#: Text a person reads, by language.
Words = Mapping[str, str]


@dataclass(frozen=True)
class Ability:
    """One optional name: see the module's docstring for what each field says."""

    name: str
    instead: Words
    lost: Words | None = None
    lacks: Mapping[str, str] = field(default_factory=dict)
    needless: Mapping[str, str] = field(default_factory=dict)

    def on(self, kind: str) -> bool:
        """Whether the shipped adapter `kind` says it has this."""
        return kind not in self.lacks and kind not in self.needless


class Abilities:
    """The optional names of one axis, and the one way they are asked for."""

    def __init__(self, axis: str, kinds: tuple[str, ...], *rows: Ability) -> None:
        self.axis = axis
        #: the adapters this repository ships on the axis, by the kind a project names them with
        self.kinds = kinds
        self._rows = {row.name: row for row in rows}
        if len(self._rows) != len(rows):
            raise ValueError(f"the {axis} table names one ability twice")

    def __iter__(self) -> Iterator[Ability]:
        return iter(self._rows.values())

    def __contains__(self, name: object) -> bool:
        return name in self._rows

    def __getitem__(self, name: str) -> Ability:
        return self._rows[name]

    def ask(self, row: object, name: str, default: object = None):
        """What `row` has under `name`, or `default`. A name the table does not hold is the
        caller's mistake, and a `KeyError`: an ability nobody declared is one nobody can explain.

        A FORGE THAT DECLARES WHAT IT CAN DO (`contracts/forge_capabilities.py`, #1299) is asked for
        nothing it did not declare."""
        self._rows[name]
        if self.axis == "forge" and undeclared(row, name):
            return default
        return getattr(row, name, default)

    def missing(self, row: object, kind: str = "") -> list[Ability]:
        """What people lose on `row`: the abilities it does not have that somebody misses. `kind`
        is the shipped adapter it is, if it is one, for the ones it does not need."""
        return [a for a in self if a.lost is not None and kind not in a.needless
                and getattr(row, a.name, None) is None]


def ask_either(row: object, name: str, default: object = None):
    """`ask` for a name a forge and a tracker both state, where the caller holds either."""
    return (FORGE if name in FORGE else TRACKER).ask(row, name, default)


_NO_PIPELINES = "the repository is a folder on one machine: no pipeline runs on its pull requests"
_ONLY_LOCAL_PAGE = "its own page shows the pull request's whole story"
_NO_SLICE = "the whole board is the project's, so there is no other project's card on it"
_WRAPPER = "only the platform's own wrapper has it, which holds writes back during a rate limit"
_ITS_OWN_NUMBERS = "its cards are numbered by itself, apart from any forge"

FORGE = Abilities(
    "forge", ("github", "azure_devops", "local"),

    # ── the checks of a pull request ────────────────────────────────────────────────────────────
    Ability(
        "checks_are_typed",
        lost={"en": "tell a broken build from a rule only a person settles",
              "pt-BR": "distinguir um build quebrado de uma regra que só uma pessoa resolve"},
        instead={"en": "it repairs a red check only when there is a log to act on, and asks a "
                       "person about the others",
                 "pt-BR": "ela só repara uma verificação vermelha quando há um log para agir, e "
                          "pergunta a uma pessoa sobre as outras"}),
    Ability(
        "checks_never_run",
        instead={"en": "a pull request no check reported on is waited on",
                 "pt-BR": "um pull request sem nenhuma verificação é esperado"},
        lacks={"github": "checks run there", "azure_devops": "checks run there"}),
    Ability(
        "check_findings_why",
        lost={"en": "repair a red review check from what the review wrote",
              "pt-BR": "reparar uma verificação de revisão vermelha a partir do que a revisão "
                       "escreveu"},
        instead={"en": "it asks a person, with the link to the check",
                 "pt-BR": "ela pergunta a uma pessoa, com o link da verificação"},
        needless={"local": _NO_PIPELINES}),
    Ability(
        "check_reasons",
        lost={"en": "say why a check failed, or that it never started",
              "pt-BR": "dizer por que uma verificação falhou, ou que ela nem começou"},
        instead={"en": "the check is named, with its link",
                 "pt-BR": "a verificação é citada, com o link"},
        lacks={"azure_devops": "the evaluation read there says how a policy stands, and not why"},
        needless={"local": _NO_PIPELINES}),
    Ability(
        "declared_checks",
        instead={"en": "a row that cannot read findings is told of no declared check",
                 "pt-BR": "quem não lê o que uma verificação escreveu não é avisado de nenhuma"},
        lacks={"local": _NO_PIPELINES}),
    Ability(
        "pr_head_sha",
        lost={"en": "read which commit a pull request stands at",
              "pt-BR": "ler em que commit um pull request está"},
        instead={"en": "the check the project names as its verifier settles nothing, and a person "
                       "merges",
                 "pt-BR": "a verificação que o projeto nomeia não decide nada, e uma pessoa faz o "
                          "merge"}),
    Ability(
        "pr_head_check",
        lost={"en": "read how the check the project names stands on the latest commit",
              "pt-BR": "ler como está, no último commit, a verificação que o projeto nomeia"},
        instead={"en": "that check settles nothing, and a person merges",
                 "pt-BR": "essa verificação não decide nada, e uma pessoa faz o merge"},
        needless={"local": _NO_PIPELINES}),
    Ability(
        "failed_steps",
        lost={"en": "name the step a red build failed at",
              "pt-BR": "dizer em que passo um build vermelho falhou"},
        instead={"en": "the build is named, with its log",
                 "pt-BR": "o build é citado, com o log"},
        needless={"local": _NO_PIPELINES}),
    Ability(
        "rerun_failed",
        lost={"en": "run a build again when its failure has nothing to do with the change",
              "pt-BR": "rodar um build de novo quando a falha não tem a ver com a mudança"},
        instead={"en": "it spends a repair attempt on it",
                 "pt-BR": "ela gasta uma tentativa de reparo com ele"},
        needless={"local": _NO_PIPELINES}),
    Ability(
        "run_expired_again",
        lost={"en": "run a build again when its result expired because the main line moved",
              "pt-BR": "rodar um build de novo quando o resultado venceu porque a linha principal "
                       "andou"},
        instead={"en": "it asks a person to start the build",
                 "pt-BR": "ela pede a uma pessoa que rode o build"},
        needless={"github": "a check's result there does not expire when the base moves",
                  "local": _NO_PIPELINES}),
    Ability(
        "merge_gates",
        lost={"en": "say ahead of a card what every merge must pass",
              "pt-BR": "dizer, antes de um cartão, o que todo merge precisa passar"},
        instead={"en": "the first pull request shows it",
                 "pt-BR": "o primeiro pull request mostra"}),
    Ability(
        "required_pipelines",
        lost={"en": "say which pipeline files a merge requires",
              "pt-BR": "dizer quais arquivos de pipeline um merge exige"},
        instead={"en": "it reads which files say they run on a pull request",
                 "pt-BR": "ela lê quais arquivos dizem que rodam num pull request"},
        needless={"github": "a workflow file there says itself that it runs on a pull request",
                  "local": _NO_PIPELINES}),

    # ── the pull request and its merge ──────────────────────────────────────────────────────────
    Ability(
        "pr_for_head",
        lost={"en": "find the pull request that is already open for a card's branch",
              "pt-BR": "achar o pull request já aberto para a branch de um cartão"},
        instead={"en": "the card's work starts again",
                 "pt-BR": "o trabalho do cartão começa de novo"}),
    Ability(
        "set_pr_body",
        lost={"en": "keep a pull request's description true as the card moves",
              "pt-BR": "manter a descrição do pull request verdadeira enquanto o cartão anda"},
        instead={"en": "it says what it said when it was opened",
                 "pt-BR": "ela diz o que dizia quando foi aberta"}),
    Ability(
        "change_refs",
        lost={"en": "read a change's branch and commit together",
              "pt-BR": "ler juntos a branch e o commit de uma mudança"},
        instead={"en": "what depends on them is not done, and says so",
                 "pt-BR": "o que depende deles não é feito, e isso é dito"}),
    Ability(
        "auto_merge_armed",
        lost={"en": "see whether a pull request is set to merge by itself",
              "pt-BR": "ver se um pull request está marcado para fazer merge sozinho"},
        instead={"en": "nothing is pushed to an open pull request, and a person is asked",
                 "pt-BR": "nada é enviado a um pull request aberto, e uma pessoa é consultada"}),
    Ability(
        "repository_of_pr",
        lost={"en": "read the rules of the repository a pull request is in, when the product has "
                    "more than one",
              "pt-BR": "ler as regras do repositório em que um pull request está, quando o produto "
                       "tem mais de um"},
        instead={"en": "the project's own repository is read",
                 "pt-BR": "o repositório do próprio projeto é lido"}),
    Ability(
        "complete_named",
        lost={"en": "merge a pull request at the exact commit that was read",
              "pt-BR": "fazer merge de um pull request no commit exato que foi lido"},
        instead={"en": "the merge is armed on the forge as before, and after a correction a person "
                       "merges",
                 "pt-BR": "o merge fica armado no forge como antes, e depois de uma correção uma "
                          "pessoa faz o merge"},
        lacks={"local": "its merge takes the branch as it stands on this machine"}),
    Ability(
        "force_merge_pinned",
        lost={"en": "merge by itself, when the check the project names passed, a change its own "
                    "review could not verify",
              "pt-BR": "fazer sozinha, quando a verificação que o projeto nomeia passou, o merge "
                       "de uma mudança que a própria revisão não conseguiu verificar"},
        instead={"en": "a person merges it",
                 "pt-BR": "uma pessoa faz o merge"}),
    Ability(
        "pr_ended_by",
        lost={"en": "name who merged or closed a pull request by hand",
              "pt-BR": "dizer quem fez o merge ou fechou um pull request à mão"},
        instead={"en": "it says somebody did",
                 "pt-BR": "ela diz que alguém fez"},
        lacks={"local": "it records what happened to a pull request, and not by which account"}),
    Ability(
        "review_comments",
        lost={"en": "send what people wrote on a pull request to the next pass",
              "pt-BR": "levar o que as pessoas escreveram num pull request para a próxima passada"},
        instead={"en": "the person says what to change in the panel",
                 "pt-BR": "a pessoa diz no painel o que mudar"},
        lacks={"local": "it keeps no comment threads"}),
    Ability(
        "pr_events",
        instead={"en": "the panel's page of a pull request shows no history",
                 "pt-BR": "a página do pull request no painel não mostra histórico"},
        lacks={"github": _ONLY_LOCAL_PAGE, "azure_devops": _ONLY_LOCAL_PAGE}),
    Ability(
        "pr_refusal",
        instead={"en": "the panel's page of a pull request says no refusal",
                 "pt-BR": "a página do pull request no painel não diz recusa"},
        lacks={"github": _ONLY_LOCAL_PAGE, "azure_devops": _ONLY_LOCAL_PAGE}),
    Ability(
        "description_limit",
        instead={"en": "a description is written whole", "pt-BR": "a descrição é escrita inteira"},
        lacks={"github": "it accepts any length the platform writes",
               "local": "it accepts any length the platform writes"}),
    Ability(
        "description_length",
        instead={"en": "a description is measured in characters",
                 "pt-BR": "a descrição é medida em caracteres"},
        lacks={"github": "it has no limit to count for", "local": "it has no limit to count for"}),

    # ── the card a pull request is for ──────────────────────────────────────────────────────────
    Ability(
        "item_space",
        instead={"en": "a card is named with its link, never as `#12`",
                 "pt-BR": "o cartão é citado com o link, nunca como `#12`"},
        lacks={"local": "it numbers no cards"}),
    Ability(
        "closing_keyword",
        instead={"en": "the card is closed by its tracker when the work is done",
                 "pt-BR": "o cartão é fechado pelo próprio quadro quando o trabalho termina"},
        lacks={"local": "it numbers no cards"}),
    Ability(
        "links_work_items",
        instead={"en": "the card is named in the pull request's text",
                 "pt-BR": "o cartão é citado no texto do pull request"},
        lacks={"github": "the word that closes the card links it too",
               "local": "it numbers no cards"}),

    # ── what a change did, and where it went ────────────────────────────────────────────────────
    Ability(
        "changed_files",
        lost={"en": "list the files a change touched", "pt-BR": "listar os arquivos que uma "
                                                                "mudança tocou"},
        instead={"en": "the announcement links to the pull request",
                 "pt-BR": "o aviso leva ao pull request"}),
    Ability(
        "file_link",
        lost={"en": "link a delivered document to its page",
              "pt-BR": "dar o link da página de um documento entregue"},
        instead={"en": "it gives the file's path", "pt-BR": "ela dá o caminho do arquivo"},
        lacks={"local": "a folder on this machine has no page for a file"}),
    Ability(
        "commits",
        lost={"en": "say who made each commit a restart-cut pass may have added, or that somebody "
                    "pushed onto a card that waits for a person",
              "pt-BR": "dizer quem fez cada commit que um passo cortado por um reinício pode "
                       "ter adicionado, ou que alguém enviou um commit a um card que espera por "
                       "uma pessoa"},
        instead={"en": "a pull request this job merely finds open stays a person's, as it always "
                       "did, and a push onto a waiting card is only noted in the worker's log",
                 "pt-BR": "um pull request que este trabalho apenas encontra aberto continua "
                          "sendo de uma pessoa, como sempre foi, e um envio a um card que espera "
                          "só aparece no log do worker"}),
    Ability(
        "whoami",
        lost={"en": "ask the forge directly which identity its own credential pushes as",
              "pt-BR": "perguntar diretamente ao forge qual identidade a sua própria credencial "
                       "usa para enviar"},
        instead={"en": "a restart-cut pass is answered for only when the one commit first read "
                       "itself carries a matched account to compare the rest against; where the "
                       "forge names only who pushed a commit, a push onto a card that waits for a "
                       "person is only noted in the worker's log",
                 "pt-BR": "um passo cortado por um reinício só é respondido quando o próprio "
                          "commit lido primeiro carrega uma conta correspondida para comparar o "
                          "resto; onde o forge só diz quem enviou um commit, um envio a um card "
                          "que espera por uma pessoa só aparece no log do worker"},
        needless={"github": "it already compares against the one commit already known to be its "
                            "own, which costs no extra call"},
        lacks={"local": "a folder on this machine has no account system to ask"}),
    Ability(
        "deploy_runs",
        lost={"en": "see that a later deploy carried a change whose own deploy failed",
              "pt-BR": "ver que um deploy posterior levou uma mudança cujo deploy falhou"},
        instead={"en": "the card waits for a person to say it was delivered",
                 "pt-BR": "o cartão espera uma pessoa dizer que foi entregue"}),
    Ability(
        "runs_on",
        lost={"en": "see that the main line is red when no card is stopped by it",
              "pt-BR": "ver que a linha principal está vermelha quando nenhum cartão parou por "
                       "isso"},
        instead={"en": "it is found when a card is checked against it",
                 "pt-BR": "isso aparece quando um cartão é verificado contra ela"}),
    Ability(
        "run_again",
        lost={"en": "run a failed deploy again when its cause has passed",
              "pt-BR": "rodar de novo um deploy que falhou quando a causa já passou"},
        instead={"en": "the Tech Lead says so, and a person starts it",
                 "pt-BR": "o Tech Lead diz isso, e uma pessoa o inicia"},
        needless={"local": _NO_PIPELINES}),
    Ability(
        "contains",
        lost={"en": "tell whether a deploy carried a change",
              "pt-BR": "dizer se um deploy levou uma mudança"},
        instead={"en": "the card waits for a person to say it was delivered",
                 "pt-BR": "o cartão espera uma pessoa dizer que foi entregue"}),
    Ability(
        "tags_at",
        lost={"en": "name the version a change was published as",
              "pt-BR": "dizer com que versão uma mudança foi publicada"},
        instead={"en": "the card that waited for it is told what its run published, or that the "
                       "version is not known",
                 "pt-BR": "o cartão que esperava por ela recebe o que a execução publicou, ou lê "
                          "que a versão não é conhecida"}),
    Ability(
        "deploy_failure",
        lost={"en": "say at which stage a deploy failed, and why",
              "pt-BR": "dizer em que etapa um deploy falhou, e por quê"},
        instead={"en": "it gives the link to the run", "pt-BR": "ela dá o link da execução"}),
    Ability(
        "run_artefacts",
        lost={"en": "check that a pipeline run published what a card promised",
              "pt-BR": "conferir que uma execução publicou o que um cartão prometeu"},
        instead={"en": "a person confirms it", "pt-BR": "uma pessoa confirma"},
        needless={"local": _NO_PIPELINES}),
    Ability(
        "artefact_files",
        lost={"en": "look inside what a pipeline run published",
              "pt-BR": "olhar dentro do que uma execução publicou"},
        instead={"en": "a person confirms it", "pt-BR": "uma pessoa confirma"},
        needless={"local": _NO_PIPELINES}),
    Ability(
        "test_run",
        lost={"en": "show which tests passed in a run, by name",
              "pt-BR": "mostrar quais testes passaram numa execução, pelo nome"},
        instead={"en": "it gives the link to the run", "pt-BR": "ela dá o link da execução"},
        needless={"local": _NO_PIPELINES}),

    # ── the repository ──────────────────────────────────────────────────────────────────────────
    Ability(
        "create_repository",
        lost={"en": "create the repository where a product's documents live",
              "pt-BR": "criar o repositório onde ficam os documentos de um produto"},
        instead={"en": "it asks a person for one that exists",
                 "pt-BR": "ela pede a uma pessoa um que já exista"}),
    Ability(
        "disabled_ci_paths",
        lost={"en": "tell a pipeline somebody switched off from one that runs",
              "pt-BR": "distinguir um pipeline desligado de um que roda"},
        instead={"en": "every pipeline file is read as one that runs",
                 "pt-BR": "todo arquivo de pipeline é lido como um que roda"}),
    Ability(
        "branch_protection",
        lost={"en": "say how the main line is protected",
              "pt-BR": "dizer como a linha principal é protegida"},
        instead={"en": "the certificate says it is not known",
                 "pt-BR": "o certificado diz que não se sabe"},
        needless={"local": "nothing protects a branch in a folder on one machine"}),
    Ability(
        "credential_permissions",
        lost={"en": "say what the credential it uses is allowed to do",
              "pt-BR": "dizer o que a credencial que ela usa pode fazer"},
        instead={"en": "the certificate says it is not known",
                 "pt-BR": "o certificado diz que não se sabe"},
        lacks={"azure_devops": "a token cannot read its own scopes there, and a machine's identity "
                               "has none: what it may do is set on each repository"},
        needless={"local": "it uses no credential"}),
    Ability(
        "ci_write_permissions",
        instead={"en": "the certificate says it is not known whether the credential can change the "
                       "pipelines",
                 "pt-BR": "o certificado diz que não se sabe se a credencial pode mudar os "
                          "pipelines"},
        lacks={"azure_devops": "a pipeline is a file in the repository there: whoever can push can "
                               "change it",
               "local": "it uses no credential"}),
    Ability(
        "addresses_by_path",
        instead={"en": "a card of another repository is cloned from that repository's address",
                 "pt-BR": "o cartão de outro repositório é clonado do endereço desse repositório"},
        lacks=dict.fromkeys(("github", "azure_devops"),
                            "a repository there has an address of its own, and not a directory")),
    Ability(
        "token",
        instead={"en": "the repository is read with no credential",
                 "pt-BR": "o repositório é lido sem credencial"}),
    Ability(
        "display_name",
        instead={"en": "it is called “the forge”", "pt-BR": "ela é chamada de “the forge”"},
        lacks={"local": "it has no name of a vendor's to say"}),
    Ability(
        "budget",
        instead={"en": "its reads are bounded by the round alone",
                 "pt-BR": "as leituras são limitadas só pela rodada"},
        lacks={"local": "reading a folder costs no quota"}),

    # ── what was delivered, for who reads it outside ────────────────────────────────────────────
    Ability(
        "merged_change_requests",
        lost={"en": "publish the list of merged pull requests",
              "pt-BR": "publicar a lista de pull requests com merge"},
        instead={"en": "that part of the publication says it is not available",
                 "pt-BR": "essa parte da publicação diz que não está disponível"},
        lacks={"local": "its pull requests are read on the panel, and no paged list is kept"}),
    Ability(
        "cut_releases",
        lost={"en": "publish the list of releases", "pt-BR": "publicar a lista de versões"},
        instead={"en": "that part of the publication says it is not available",
                 "pt-BR": "essa parte da publicação diz que não está disponível"},
        lacks={"azure_devops": "it keeps tags, not releases, and says when a tag was cut only one "
                               "request at a time",
               "local": "it keeps no releases"}),
    Ability(
        "delivery_page_cost",
        instead={"en": "a page counts as one request", "pt-BR": "uma página conta como um pedido"},
        lacks={"azure_devops": "a page there is one request", "local": "it has no page to read"}),
    Ability(
        "published_releases",
        lost={"en": "say from it which versions of the platform were published",
              "pt-BR": "dizer por ele quais versões da plataforma foram publicadas"},
        instead={"en": "the certificate says it is not known",
                 "pt-BR": "o certificado diz que não se sabe"},
        lacks={"azure_devops": "it keeps no releases", "local": "it keeps no releases"}),

    # ── two deployments on one board ────────────────────────────────────────────────────────────
    Ability(
        "claim",
        lost={"en": "share one board between two installations",
              "pt-BR": "dividir um quadro entre duas instalações"},
        instead={"en": "`shared_board` is refused for the project",
                 "pt-BR": "`shared_board` é recusado para o projeto"}),
    Ability(
        "claim_holder",
        instead={"en": "as without `claim`", "pt-BR": "como sem `claim`"}),
    Ability(
        "unclaim",
        lost={"en": "free a card another installation reserved",
              "pt-BR": "liberar um cartão que outra instalação reservou"},
        instead={"en": "a person removes the reservation on the forge",
                 "pt-BR": "uma pessoa remove a reserva no servidor de código"}),
    Ability(
        "claims_held",
        instead={"en": "as without `unclaim`", "pt-BR": "como sem `unclaim`"}),
)

TRACKER = Abilities(
    "tracker", ("github", "azure_devops", "jira", "local"),

    # ── on the port, and asked for because a row written before them still runs ─────────────────
    Ability(
        "get_ticket",
        lost={"en": "read a card", "pt-BR": "ler um cartão"},
        instead={"en": "it says it could not", "pt-BR": "ela diz que não conseguiu"}),
    Ability(
        "ticket_url",
        lost={"en": "link to a card", "pt-BR": "dar o link de um cartão"},
        instead={"en": "the card is named without its link",
                 "pt-BR": "o cartão é citado sem o link"}),
    Ability(
        "children_of",
        lost={"en": "see that a card was already split into parts",
              "pt-BR": "ver que um cartão já foi dividido em partes"},
        instead={"en": "the parts are looked for by their titles",
                 "pt-BR": "as partes são procuradas pelos títulos"}),
    Ability(
        "link_child",
        lost={"en": "link a part to the card it came from",
              "pt-BR": "ligar uma parte ao cartão de onde ela veio"},
        instead={"en": "the part names the card in its text",
                 "pt-BR": "a parte cita o cartão no texto"}),
    Ability(
        "identity_of",
        lost={"en": "know which account on the board is a person's",
              "pt-BR": "saber qual conta no quadro é de uma pessoa"},
        instead={"en": "the project's list of people says it (`people`)",
                 "pt-BR": "a lista de pessoas do projeto diz (`people`)"}),
    Ability(
        "mention",
        lost={"en": "write a person's name so that the board notifies them",
              "pt-BR": "escrever o nome de uma pessoa de modo que o quadro avise"},
        instead={"en": "the plain name is written", "pt-BR": "o nome simples é escrito"}),
    Ability(
        "budget",
        instead={"en": "its reads are bounded by the round alone",
                 "pt-BR": "as leituras são limitadas só pela rodada"}),

    # ── what people write and change ────────────────────────────────────────────────────────────
    Ability(
        "update_body_over",
        instead={"en": "the card is read again just before its text is written",
                 "pt-BR": "o cartão é lido de novo logo antes de o texto ser escrito"},
        lacks={"github": "an issue's text is replaced whatever it says at that moment",
               "jira": "an issue's description is replaced whatever it says at that moment"}),
    Ability(
        "commented_since",
        lost={"en": "ask the board only for the cards people commented on",
              "pt-BR": "pedir ao quadro só os cartões em que alguém comentou"},
        instead={"en": "it opens every card that changed, so a comment is still answered, with "
                       "more reads",
                 "pt-BR": "ela abre todo cartão que mudou: o comentário é respondido do mesmo "
                          "jeito, com mais leituras"},
        lacks={"jira": "its search finds the cards that changed, and not the moment of a comment"}),
    Ability(
        "say",
        lost={"en": "write a comment in the person's own name",
              "pt-BR": "escrever um comentário no nome da própria pessoa"},
        instead={"en": "the platform's account writes it",
                 "pt-BR": "a conta da plataforma escreve"},
        lacks=dict.fromkeys(("github", "azure_devops", "jira"),
                            "a comment there is the account's whose credential sent it")),
    Ability(
        "signs_with_a_display_name",
        instead={"en": "a comment's author is read as an account",
                 "pt-BR": "o autor de um comentário é lido como uma conta"},
        lacks=dict.fromkeys(("github", "azure_devops", "local"),
                            "a comment there carries the account")),
    Ability(
        "observes",
        lost={"en": "notice a card a person closed, reopened or moved on the board itself",
              "pt-BR": "perceber um cartão que uma pessoa fechou, reabriu ou moveu no próprio "
                       "quadro"},
        instead={"en": "the card's record keeps only what the platform did",
                 "pt-BR": "o registro do cartão guarda só o que a plataforma fez"}),
    Ability(
        "update_title",
        lost={"en": "change a card's title", "pt-BR": "mudar o título de um cartão"},
        instead={"en": "it asks a person to change it on the board",
                 "pt-BR": "ela pede a uma pessoa que mude no quadro"}),
    Ability(
        "reopen_ticket",
        lost={"en": "reopen a card", "pt-BR": "reabrir um cartão"},
        instead={"en": "it asks a person to reopen it on the board",
                 "pt-BR": "ela pede a uma pessoa que reabra no quadro"}),
    Ability(
        "remove_ticket",
        lost={"en": "remove a card nobody started",
              "pt-BR": "remover um cartão que ninguém começou"},
        instead={"en": "it closes the card as not done, and the card stays in the board's history",
                 "pt-BR": "ela fecha o cartão como não feito, e ele fica no histórico do quadro"},
        lacks=dict.fromkeys(("github", "azure_devops", "jira"),
                            "deleting a card there takes a right the platform does not ask for")),
    Ability(
        "removed_refs",
        instead={"en": "the whole board is read again", "pt-BR": "o quadro é lido de novo inteiro"},
        lacks=dict.fromkeys(("github", "azure_devops", "jira"), "it removes no card")),

    # ── reading many cards ──────────────────────────────────────────────────────────────────────
    Ability(
        "work_items",
        lost={"en": "publish the history of the cards",
              "pt-BR": "publicar o histórico dos cartões"},
        instead={"en": "that part of the publication says it could not be read",
                 "pt-BR": "essa parte da publicação diz que não pôde ser lida"}),
    Ability(
        "relations_of",
        lost={"en": "see on the board what an epic holds and what a card waits for",
              "pt-BR": "ver no quadro o que um épico contém e o que um cartão espera"},
        instead={"en": "the board shows what the list of cards says",
                 "pt-BR": "o quadro mostra o que a lista de cartões diz"},
        needless={"local": "its list of cards already carries them"}),
    Ability(
        "history_page_cost",
        instead={"en": "a page counts as one request", "pt-BR": "uma página conta como um pedido"},
        lacks={"jira": "a page there is one request",
               "local": "reading its file costs no request"}),
    Ability(
        "ticket_summary",
        lost={"en": "see whether a card kept in another repository was delivered",
              "pt-BR": "ver se um cartão guardado em outro repositório foi entregue"},
        instead={"en": "the card is counted as not delivered",
                 "pt-BR": "o cartão conta como não entregue"},
        needless=dict.fromkeys(("azure_devops", "jira", "local"),
                               "its list holds every card of the product, whatever the "
                               "repository")),
    Ability(
        "closed_among",
        instead={"en": "the cards are read one by one",
                 "pt-BR": "os cartões são lidos um a um"},
        lacks=dict.fromkeys(("azure_devops", "jira", "local"),
                            "a card's state is read with the card there")),
    Ability(
        "whole_read_is_cheap",
        instead={"en": "the board is read whole once, and then only what changed",
                 "pt-BR": "o quadro é lido inteiro uma vez, e depois só o que mudou"},
        lacks=dict.fromkeys(("github", "azure_devops", "jira"),
                            "a whole read there spends a quota the jobs share")),

    # ── writing a card ──────────────────────────────────────────────────────────────────────────
    Ability(
        "body_limit",
        instead={"en": "the smallest limit of the shipped boards is used",
                 "pt-BR": "usa-se o menor limite entre os quadros conhecidos"},
        lacks={"local": "it accepts any length the platform writes"}),
    Ability(
        "intake_state",
        instead={"en": "a new card starts in the board's own first state",
                 "pt-BR": "um cartão novo começa no primeiro estado do quadro"},
        lacks={"github": "a new card there is on no column until it is placed",
               "local": "it files a new card in its backlog itself"}),
    Ability(
        "item_space",
        instead={"en": "a card is named with its link, never as `#12`",
                 "pt-BR": "o cartão é citado com o link, nunca como `#12`"},
        lacks={"jira": _ITS_OWN_NUMBERS, "local": _ITS_OWN_NUMBERS}),
    Ability(
        "repository_of",
        lost={"en": "run, from this board, a card whose change is in another repository of the "
                    "product",
              "pt-BR": "rodar, a partir deste quadro, um cartão cuja mudança é em outro "
                       "repositório do produto"},
        instead={"en": "the card waits, and says which repository it is for",
                 "pt-BR": "o cartão espera, e diz de qual repositório ele é"},
        lacks={"jira": "a card there names a project, and no repository"},
        needless=dict.fromkeys(("github", "azure_devops"),
                               "the card's own reference names its repository there")),
    Ability(
        "take_repository",
        instead={"en": "as without `repository_of`", "pt-BR": "como sem `repository_of`"},
        lacks=dict.fromkeys(("github", "azure_devops", "jira"), "as `repository_of`")),
    Ability(
        "repositories",
        instead={"en": "as without `repository_of`", "pt-BR": "como sem `repository_of`"},
        lacks=dict.fromkeys(("github", "azure_devops", "jira"), "as `repository_of`")),
    Ability(
        "holds_the_repository",
        instead={"en": "as without `repository_of`", "pt-BR": "como sem `repository_of`"},
        lacks=dict.fromkeys(("github", "azure_devops", "jira"), "as `repository_of`")),
    Ability(
        "bare_ref_resolves_to_repo",
        instead={"en": "a card's number is written as it is",
                 "pt-BR": "o número do cartão é escrito como está"},
        lacks=dict.fromkeys(("azure_devops", "jira", "local"),
                            "a card's number there is unique across repositories")),
    Ability(
        "board",
        instead={"en": "the project's board is built beside it",
                 "pt-BR": "o quadro do projeto é construído ao lado"},
        lacks=dict.fromkeys(("azure_devops", "jira", "local"),
                            "its board is an adapter of its own")),
    Ability(
        "flush",
        instead={"en": "every write went out when it was made",
                 "pt-BR": "toda escrita saiu quando foi feita"},
        lacks=dict.fromkeys(("github", "azure_devops", "jira", "local"), _WRAPPER)),
    Ability(
        "supersede",
        instead={"en": "no write is waiting to be dropped",
                 "pt-BR": "nenhuma escrita espera para ser descartada"},
        lacks=dict.fromkeys(("github", "azure_devops", "jira", "local"), _WRAPPER)),
)

BOARD = Abilities(
    "board", ("github", "azure_devops", "jira", "local"),

    # ── on the port, and asked for because a row written before them still runs ─────────────────
    Ability(
        "columns",
        lost={"en": "see which column each card is in", "pt-BR": "ver em que coluna está cada "
                                                                 "cartão"},
        instead={"en": "it says it could not read the board",
                 "pt-BR": "ela diz que não conseguiu ler o quadro"}),
    Ability(
        "column_names",
        lost={"en": "list the board's columns", "pt-BR": "listar as colunas do quadro"},
        instead={"en": "the platform's own column names are used",
                 "pt-BR": "usam-se os nomes de coluna da própria plataforma"}),

    # ── what a column means ─────────────────────────────────────────────────────────────────────
    Ability(
        "stage_key",
        lost={"en": "know what a renamed column means",
              "pt-BR": "saber o que uma coluna renomeada significa"},
        instead={"en": "a column is read by the platform's own names",
                 "pt-BR": "a coluna é lida pelos nomes da própria plataforma"}),
    Ability(
        "stage_column",
        lost={"en": "say what the board calls each stage",
              "pt-BR": "dizer como o quadro chama cada etapa"},
        instead={"en": "the platform's own name is used",
                 "pt-BR": "usa-se o nome da própria plataforma"}),
    Ability(
        "stage_option",
        instead={"en": "a refusal names no setting to change",
                 "pt-BR": "a recusa não cita a configuração a mudar"}),
    Ability(
        "rename_column",
        lost={"en": "rename a column from the panel", "pt-BR": "renomear uma coluna pelo painel"},
        instead={"en": "a person renames it on the board itself",
                 "pt-BR": "uma pessoa renomeia no próprio quadro"},
        lacks={"github": "changing one column's name there rewrites the whole list of columns",
               "jira": "a column there is a status, and other projects share it"}),

    # ── the queue ───────────────────────────────────────────────────────────────────────────────
    Ability(
        "place_after",
        lost={"en": "put the cards in order", "pt-BR": "pôr os cartões em ordem"},
        instead={"en": "a person orders them on the board",
                 "pt-BR": "uma pessoa ordena no quadro"}),
    Ability(
        "items_in_status_with_labels",
        lost={"en": "take the cards with a given label first",
              "pt-BR": "pegar primeiro os cartões com uma etiqueta"},
        instead={"en": "the queue is taken in the board's order",
                 "pt-BR": "a fila é seguida na ordem do quadro"}),
    Ability(
        "intake_column",
        lost={"en": "say whether a new card starts in the queue by itself",
              "pt-BR": "dizer se um cartão novo já nasce na fila"},
        instead={"en": "a new card is taken to start outside the queue",
                 "pt-BR": "considera-se que um cartão novo nasce fora da fila"},
        needless={"github": "a new card there is on no column until it is placed",
                  "local": "it files a new card in its backlog itself"}),
    Ability(
        "intake_remedy",
        instead={"en": "the refusal names no way out of its own",
                 "pt-BR": "a recusa não cita uma saída própria"},
        lacks={"github": "a new card there is on no column until it is placed",
               "local": "it files a new card in its backlog itself"}),

    # ── a board several projects share ──────────────────────────────────────────────────────────
    Ability(
        "holds",
        instead={"en": "every card of the board is the project's",
                 "pt-BR": "todo cartão do quadro é do projeto"},
        lacks={"github": _NO_SLICE, "local": _NO_SLICE}),
    Ability(
        "start_holds",
        instead={"en": "a card may start if the board holds it",
                 "pt-BR": "um cartão pode começar se o quadro o tem"},
        lacks={"github": _NO_SLICE, "jira": "`holds` answers the same there", "local": _NO_SLICE}),
    Ability(
        "scope_named",
        instead={"en": "a refusal does not name the slice",
                 "pt-BR": "a recusa não cita o recorte"},
        lacks={"github": _NO_SLICE, "local": _NO_SLICE}),

    Ability(
        "poll_seconds",
        instead={"en": "the panel reads the board when the page is opened or refreshed",
                 "pt-BR": "o painel lê o quadro quando a página é aberta ou atualizada"},
        lacks=dict.fromkeys(("github", "azure_devops", "jira"),
                            "a read of the board there spends a quota the jobs share")),
)
