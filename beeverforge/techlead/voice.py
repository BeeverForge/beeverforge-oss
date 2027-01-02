"""What the tech-lead says to an OPERATOR, in the language that operator's project speaks (#124).

`product/voice.py` is the client's phrasebook and has worked for months; this is its counterpart
for the other audience, and it is the same shape on purpose — a per-language table plus `_pick`,
so a language nobody has translated for degrades to English rather than raising in a channel
listener.

THE RULE IT IMPLEMENTS, set by the product owner on 2026-08-16:

    a message the project sends FIRST — a park alert, a scheduled round, a remedy, a comment on a
    ticket nobody asked for — is written in the project's configured `language`;

    a REPLY follows the language of the question. Somebody who writes in English gets English,
    whatever the project is configured for.

Everything in this file is the FIRST kind. The second is the agents' own, and they already obey
it: `adapters/agent/roles.py::language_directive` states exactly that rule and is prepended to
every harness prompt, so a model answering a question sees the question. Canned replies are the
one stated exception — there is no language detector in this codebase, so they use the configured
language too.

WHY KEYS AND NOT SENTENCES IN THE CALLERS. `Verdict.detail` is authored in `classify.py`,
`Remedy.say` in the same file, `Finding.action` in `watch.py`, and all three are rendered in a
fourth place that is the only one holding a language. A sentence cannot survive that trip; a key
can. It is also what stopped the classifier reading its own output back as evidence (#124 step 1).

AND EVERYTHING HERE IS PROSE — never an identity, never a key somebody matches on. That line was
paid for four times over: the exhaustion regex, the impediment dedup title, the operator grammar's
verbs, and a workflow line that substring-matched the very sentence it was about to render. If a
value in this file is ever compared to something rather than shown to somebody, it is in the wrong
file.
"""

from __future__ import annotations

import re

from beeverforge.language import variant

#: English, because a deployment that never says otherwise is not a Brazilian one — the same
#: default `product/voice.py` settled on.
DEFAULT_LANGUAGE = "en"


def pick(catalogue: dict[str, str], language: str | None) -> str:
    """The text for a language, falling back to the default and then to English.

    A language nobody has translated for gets understandable English rather than a KeyError in a
    channel listener — the failure mode matters more here than in a test: this runs on the path
    that reports that the factory is stuck.

    THE CODE IS RESOLVED BY ITS VARIANT (#491), by the resolver the client's phrasebook uses: an
    exact key answered a `pt` or `pt_BR` project's operators in English."""
    key = variant.serving(catalogue, language or DEFAULT_LANGUAGE)
    found = catalogue.get(key)
    if found and _for_portugal(language, key):
        # READ IN PORTUGAL, the Brazilian entry is rendered as Portugal reads it, as the product
        # role's tables are (#1028): a needs-action conversation answered "Registrei" and
        # "aceito" to a person writing European Portuguese. An entry of its own wins.
        from beeverforge.language.pt_pt import to_pt_pt

        return to_pt_pt(found)
    return found or catalogue.get(DEFAULT_LANGUAGE) or catalogue["en"]


def _for_portugal(language: str | None, key: str) -> bool:
    """Whether an entry is Brazilian Portuguese served to somebody who reads `pt-PT`."""
    return variant.spelled(language) == "pt-pt" and variant.spelled(key).startswith("pt") \
        and variant.spelled(key) != "pt-pt"


def say(table: dict[str, dict[str, str]], key: str, language: str | None, **params: object) -> str:
    """One catalogue entry, rendered.

    An UNKNOWN KEY RETURNS THE KEY, deliberately. The alternative — raising — takes down the
    message that was reporting a problem, and the alternative to that — returning "" — is the
    silence this platform's whole invariant is written against. A reader seeing `park.stuck`
    where a sentence should be knows exactly what to report; a reader seeing nothing does not
    know there was anything to see."""
    entry = table.get(key)
    if entry is None:
        return key
    try:
        return pick(entry, language).format(**params)
    except (KeyError, IndexError):
        # A template asking for a value the caller did not pass. Better the raw template than a
        # crash inside a park announcement — and the shape is obvious to whoever reads it.
        return pick(entry, language)



def why_it_stopped(note: str, language: str | None) -> str:
    """`note` as a card says it. The note of a job whose own code raised opens with the exception's
    class (`workflow._the_park_of_a_failed_run_job`), which tells a person nothing: the cause is
    said in words, from the class the platform gives it, and the note stays in the log (#1575).
    Any other note is already a sentence."""
    if not note.startswith("job errored after retries"):
        return note
    from beeverforge.techlead.classify import classify

    # the engine's own words, where it writes them: a message that only quotes them is another stop
    engine = re.match(r"job errored after retries: (\w+: )?(activity task timed out"
                      r"|(activity )?heartbeat timed? ?out)\b", note, re.I)
    if engine and engine[2].lower().startswith("activity task"):
        return say(NARRATION, "park.passed.out-of-time", language)
    detail = classify(note).detail
    if detail == "engine-interrupted" and not engine:
        detail = ""
    return say(DETAIL if detail in DETAIL else NARRATION,
               detail if detail in DETAIL else "park.passed.a-step", language)


def hold_verbs() -> frozenset[str]:
    """Every verb the job's hold comment opens its frame with (`job.hold`, `job.on-hold`), in every
    language (#482) — read by whoever tells the platform's comments from people's."""
    return frozenset(said for key, by_lang in NARRATION.items() if key.startswith("job.verb.")
                     for said in by_lang.values())

# ── what a failure IS, in the taxonomy's own terms (`Verdict.detail`) ────────────────────────────
#
# Short noun phrases: they are interpolated into a sentence ("Isso é {detail} e passa sozinho"),
# so each has to read as a thing rather than as a clause.

DETAIL: dict[str, dict[str, str]] = {
    "throttled": {"en": "throttling", "pt-BR": "limite de taxa"},
    "network": {"en": "a network hiccup", "pt-BR": "uma falha de rede"},
    "cloud-capacity": {"en": "cloud capacity", "pt-BR": "capacidade da nuvem"},
    "race": {"en": "a race with another change, or something still running",
             "pt-BR": "uma corrida com outra mudança, ou algo que ainda estava rodando"},
    "engine-interrupted": {
        "en": "the machine under the job being interrupted (a worker restart or an "
              "infrastructure kill) — the work itself is untouched",
        "pt-BR": "a máquina sob o job foi interrompida (um restart do worker ou um corte de "
                 "infraestrutura) — o trabalho em si está intacto"},
    "credential": {"en": "a credential", "pt-BR": "uma credencial"},
    "policy-rule": {"en": "an organisation rule, working",
                    "pt-BR": "uma regra da organização, funcionando"},
    "project-config": {"en": "the project's own configuration",
                       "pt-BR": "a configuração do próprio repo"},
    "permission-or-infra": {"en": "permission or infrastructure",
                            "pt-BR": "permissão ou infraestrutura"},
    "the-ticket": {"en": "the ticket itself", "pt-BR": "o próprio ticket"},
    "the-forge-gate": {
        "en": "a check on the pull request that only a person can settle",
        "pt-BR": "uma verificação no pull request que só uma pessoa resolve"},
    "the-change": {"en": "the change", "pt-BR": "a mudança"},
    "empty-branch": {"en": "a branch with no change in it",
                     "pt-BR": "um branch sem nenhuma mudança"},
    "forge-repo-or-credential": {"en": "the repository or the forge credential",
                                 "pt-BR": "o repositório ou a credencial do forge"},
    "undecided-pr": {"en": "a pull request nobody decided in time",
                     "pt-BR": "um PR que ninguém decidiu no prazo"},
    "ticket-too-big": {"en": "a ticket bigger than one pass",
                       "pt-BR": "um ticket maior do que uma passada"},
}


# ── what the factory intends to do about it (`Remedy.reason` / `Remedy.say`) ─────────────────────
#
# `reason` is the short WHY, quoted inside a longer escalation line. `say` is the whole sentence a
# channel receives. Both are proactive by definition: nobody asked.

#: The two verbs a channel reply may carry. Interpolated rather than written into each sentence so
#: the grammar in `contracts/commands.py` and the words a message teaches cannot drift apart —
#: a guard feeds every rendered sentence's backticked verbs to that parser.
WAYS_OUT: dict[str, str] = {
    "en": "Reply `resume` and I will try again once you have adjusted it, or `skip` to set "
          "the card aside.",
    "pt-BR": "Responda `resume` para eu tentar de novo depois de ajustar, ou `skip` para "
             "deixar o cartão de lado.",
}

REMEDY: dict[str, dict[str, str]] = {
    "transient.reason": {
        "en": "{detail} — it passes on its own; the window just has to close",
        "pt-BR": "{detail} — passa sozinho, é esperar a janela"},
    "transient.say": {
        "en": "This is {detail} and it passes on its own. Trying again in {minutes} min.",
        "pt-BR": "Isso é {detail} e passa sozinho. Tento de novo em {minutes} min."},
    "credential.reason": {
        "en": "every credential failed this pass; some recover on their own",
        "pt-BR": "todas as credenciais falharam nesta passada; algumas se recuperam"},
    "credential.say": {
        "en": "The credentials failed this pass. Trying again in {minutes} min.",
        "pt-BR": "As credenciais falharam nesta passada. Tento de novo em {minutes} min."},
    "requirement.reason": {
        "en": "the problem is in the ticket, not in the run",
        "pt-BR": "o problema está no ticket, não na execução"},
    "requirement.say": {
        "en": "This is the requirement, not the execution: the ticket needs rewriting by whoever "
              "asked for it. Running it again would land in the same place — `skip` sets the "
              "card aside meanwhile.",
        "pt-BR": "Isto é do requisito, não da execução: o ticket precisa ser reescrito por quem o "
                 "pediu. Repetir a execução daria no mesmo — `skip` põe o cartão de lado "
                 "enquanto isso."},
    "policy.say": {
        "en": "The organisation refused that write on purpose (CI/CD is a human responsibility). "
              "Do not ask for permission for the bot — the way through is to take those files out "
              "of scope: edit the ticket to say not to touch `.github/workflows/**` and reply "
              "`resume`; the CI part goes into a comment for a person to apply. Or `skip` to set "
              "the card aside.",
        "pt-BR": "A organização recusou essa escrita de propósito (CI/CD é responsabilidade "
                 "humana). Não peça permissão para o bot — o caminho é tirar esses arquivos do "
                 "escopo: edite o ticket dizendo para não tocar em `.github/workflows/**` e "
                 "responda `resume`; a parte de CI vai num comentário para uma pessoa aplicar. "
                 "Ou `skip` para pôr o cartão de lado."},
    "project.say": {
        "en": "The project's own command failed (the command and its exit code are in the note "
              "above — `setup:`/`validate:` in `{manifest}`, or the manifest). Fix it in the "
              "project's repository and reply `resume`; `skip` sets the card aside.",
        "pt-BR": "O comando do próprio projeto falhou (veja o comando e o código de saída na "
                 "nota acima — `setup:`/`validate:` em `{manifest}`, ou o manifest). Conserte no "
                 "repositório do projeto e responda `resume`; `skip` põe o cartão de lado."},
    "policy.reason": {
        "en": "an organisation rule refused the write — and the rule is right",
        "pt-BR": "uma regra da organização recusou a escrita — e a regra está certa"},
    "project.reason": {
        "en": "the project's own configuration failed — the fix is there, not here",
        "pt-BR": "a configuração do próprio repositório falhou — o conserto é lá, não aqui"},
    "why.code": {
        "en": "the change itself is wrong — repeating it does not change that",
        "pt-BR": "a mudança em si está errada — repetir não muda isso"},
    "why.conflict": {
        "en": "what was merged to the base meanwhile conflicts with this change, and the conflict "
              "could not be finished here — a person finishes it on the pull request's branch, and "
              "a person merges it",
        "pt-BR": "o que entrou na base enquanto isso conflita com esta mudança, e o conflito não "
                 "pôde ser concluído aqui — uma pessoa o conclui na branch do pull request, e uma "
                 "pessoa faz o merge"},
    "why.environment": {
        "en": "this is infrastructure configuration; no attempt fixes it",
        "pt-BR": "é configuração de infraestrutura; nenhuma tentativa conserta"},
    "why.tree": {
        "en": "your own working copy is in the way — commit or stash what is there, or finish the "
              "merge you have open, and nothing of yours is lost either way",
        "pt-BR": "sua própria cópia de trabalho está no caminho — faça commit ou stash do que está "
                 "lá, ou termine o merge aberto; nada do que é seu se perde de qualquer forma"},
    "why.tree-held": {
        "en": "the card's branch is checked out in another working tree, and git lets it be out "
              "in only one: the note above names that tree and the command that frees it, and "
              "nothing in it was touched",
        "pt-BR": "a branch do card está em uso em outra árvore de trabalho, e o git só permite "
                 "uma: a nota acima diz qual é essa árvore e o comando que a libera, e nada nela "
                 "foi tocado"},
    "why.gate": {
        "en": "the pull request is held by a check no change to the code settles — the note above "
              "names it and says what to do on the forge; running the job again lands in the same "
              "place",
        "pt-BR": "o pull request está travado por uma verificação que nenhuma mudança no código "
                 "resolve — a nota acima diz qual é e o que fazer no forge; rodar o job de novo "
                 "dá no mesmo"},
    "why.unknown": {
        "en": "I could not identify the cause from the error alone, so I will not retry "
              "blindly — my full diagnosis is on its way to the ticket and this channel",
        "pt-BR": "não consegui identificar a causa só pelo erro, então não vou tentar às cegas — "
                 "meu diagnóstico completo está a caminho do ticket e deste canal"},
    "escalate.say": {
        "en": "I need you: {why}. {ways_out}",
        "pt-BR": "Preciso de vocês: {why}. {ways_out}"},
    #: a service that did not answer for as long as the factory tries (`classify.given_up`)
    "service.over": {
        "en": "Still stopped on {detail}: the factory tried again {tries} times over {hours} "
              "hours. It is with the people who run the factory now.",
        "pt-BR": "Continua parado por {detail}: a fábrica tentou de novo {tries} vezes em {hours} "
                 "horas. Agora está com quem opera a fábrica."},
    "exhausted.reason": {
        "en": "the message itself says the automatic attempts are already spent",
        "pt-BR": "a própria mensagem diz que as tentativas automáticas já se esgotaram"},
    "exhausted.say": {
        "en": "This has already been tried automatically and it continues. {ways_out}",
        "pt-BR": "Isso já foi tentado automaticamente e continua. {ways_out}"},
    "spent.reason": {
        "en": "I have already tried {spent} and the problem continues",
        "pt-BR": "já tentei {spent} e o problema continua"},
    "spent.say": {
        "en": "I have already tried {spent} and it continues — this needs you now.",
        "pt-BR": "Já tentei {spent} e continua — agora precisa de vocês."},
}

#: How many attempts, in words, because the sentence reads "I have already tried ONE ATTEMPT".
ATTEMPTS: dict[str, dict[str, str]] = {
    "one": {"en": "one attempt", "pt-BR": "uma tentativa"},
    "many": {"en": "{n} attempts", "pt-BR": "{n} tentativas"},
}


# ── what a ROUND says about the floor (`Finding.detail` / `Finding.action`) ──────────────────────
#
# Every one of these is the factory speaking first, on a schedule nobody asked for — the purest
# case of the rule this file implements.

FINDING: dict[str, dict[str, str]] = {
    "park.self-healing": {
        "en": "stopped {hours:.0f}h ago on something that passes by itself",
        "pt-BR": "parado há {hours:.0f}h por algo que passa sozinho"},
    "park.retrying": {
        "en": "trying again now — {detail}",
        "pt-BR": "vou tentar de novo agora — {detail}"},
    "park.needs-you": {
        "en": "stopped {hours:.0f}h ago, waiting on a decision from you",
        "pt-BR": "parado há {hours:.0f}h esperando uma decisão de vocês"},

    "park.cut-again": {
        "en": "its run was cut by a restart and run again once, and was cut again, {hours:.0f}h in",
        "pt-BR": "a execução foi cortada por um reinício, rodou de novo uma vez e foi cortada "
                 "outra vez, com {hours:.0f}h de job"},
    "park.cut-again.action": {
        "en": "the factory does not run it a third time by itself: look at what keeps taking the "
              "worker down, then reply *resume #{ticket}*, or *skip #{ticket}* to set it aside",
        "pt-BR": "a fábrica não a roda uma terceira vez sozinha: veja o que derruba o worker e "
                 "responda *resume #{ticket}*, ou *skip #{ticket}* para pô-la de lado"},

    "gate.ci.detail": {
        "en": "open {hours:.0f}h, to be merged by the factory once its checks pass, and CI "
              "still not finished",
        "pt-BR": "aberto há {hours:.0f}h, para a fábrica fazer o merge quando os testes "
                 "passarem, e o CI sem fechar"},
    "gate.ci.action": {
        "en": "nobody needs to do anything: it lands by itself when CI passes. If CI is never "
              "going to pass, discarding the pull request on the panel frees the queue",
        "pt-BR": "ninguém precisa fazer nada: ele entra sozinho quando o CI passar. Se o CI não "
                 "vai passar, descartar o PR no painel libera a fila"},
    "gate.deaf.detail": {
        "en": "open {hours:.0f}h with the pull request waiting, and this gate cannot hear",
        "pt-BR": "aberto há {hours:.0f}h com o PR esperando, e este portão não escuta"},
    "gate.approval.detail": {
        "en": "waiting {hours:.0f}h for a production approval from you",
        "pt-BR": "esperando uma aprovação de produção há {hours:.0f}h"},
    "gate.approval.action": {
        "en": "the approval is on the panel, by somebody allowed to give it — nothing goes out "
              "until then, and the other cards go on meanwhile",
        "pt-BR": "a aprovação é no painel, por quem tem permissão para aprovar — nada sai até lá, "
                 "e os outros cartões seguem enquanto isso"},
    "gate.merge.detail": {
        "en": "waiting {hours:.0f}h on you — the pull request is ready and the gate is yours",
        "pt-BR": "esperando vocês há {hours:.0f}h — o PR está pronto e o portão é de vocês"},
    "gate.merge.action": {
        "en": "nothing is broken: on the panel the card carries *Merge*, *Adjust…* and "
              "*Discard* — or just ask here in the chat",
        "pt-BR": "nada quebrou: no painel, o cartão tem *Merge*, *Ajustar…* e *Descartar* — ou é "
                 "só pedir aqui pelo chat"},

    "wedged.detail": {
        "en": "running {hours:.0f}h without stopping or finishing — longer than any real pass "
              "takes",
        "pt-BR": "rodando há {hours:.0f}h sem parar nem terminar — mais do que qualquer passada "
                 "real leva"},
    # #127 REPLACED THE HONEST SENTENCE WITH A USABLE ONE. This read "the way out is in the
    # engine: open Temporal and terminate the workflow" — true, and a raw-engine operation being
    # asked of an operator on the one surface this product promises they will never need. There is
    # a row now, and it says what stopping costs, because `stop` does not resume.
    "wedged.action": {
        "en": "the job is not parked (it asked for nothing) and it is not advancing either, so "
              "nothing else here reaches it. `stop #{ticket}` ends it and frees the queue — it "
              "does NOT resume: the ticket goes back to the board and a fresh job starts from the "
              "beginning, so whatever this run had in flight is lost. The panel offers it on the "
              "floor card",
        "pt-BR": "o job não está parado (não pediu nada) e também não avança, então nada mais "
                 "aqui alcança ele. `stop #{ticket}` encerra e libera a fila — ele NÃO retoma: o "
                 "ticket volta para o board e um job novo começa do zero, então o que esta "
                 "passada tinha em andamento se perde. O painel oferece isso no cartão do chão"},

    "idle.detail": {
        "en": "nothing running for {minutes:.0f} min with {queued} in the queue",
        "pt-BR": "nada rodando há {minutes:.0f} min com {queued} na fila"},
    "idle.action": {
        "en": "this should not happen — the queue should be being pulled",
        "pt-BR": "isso não deveria acontecer — a fila deveria estar sendo puxada"},
    "held.detail": {
        "en": "stopped, and {n} cards wait behind it{cards}",
        "pt-BR": "parado, e {n} cartões esperam atrás dele{cards}"},
    "held.action": {
        "en": "they do not start until it is answered — reply `resume #{ticket}` to run it "
              "again, or `skip #{ticket}` to set it aside",
        "pt-BR": "eles não começam até ele ser respondido — responda `resume #{ticket}` para "
                 "rodar de novo, ou `skip #{ticket}` para deixá-lo de lado"},
    "willstop.detail": {
        "en": "is in the queue{title} and will stop when it starts: {reason}",
        "pt-BR": "está na fila{title} e vai parar quando começar: {reason}"},
    "willstop.action": {
        "en": "correct the card before it is picked up, or say `requeue #{ticket}` once it is "
              "fixed",
        "pt-BR": "corrija o cartão antes de ele ser pego, ou diga `requeue #{ticket}` quando "
                 "estiver corrigido"},
    "recurring.detail": {
        "en": "{times} different tickets failed for {cause}",
        "pt-BR": "{times} tickets diferentes falharam por {cause}"},
    "recurring.action": {
        "en": "this is one problem, not three — the common cause is worth a look",
        "pt-BR": "isso é um problema só, não três — vale olhar a causa comum"},
}

#: What the round says it ACTUALLY DID, filled in after acting — never what it meant to do.
OUTCOME: dict[str, dict[str, str]] = {
    "resumed": {
        "en": "it was something that passes by itself, so I resumed it — I will say so if it "
              "stops again",
        "pt-BR": "era algo que passa sozinho, então retomei — se parar de novo eu aviso"},
    "resume-failed": {
        "en": "I tried to resume it and could not — this needs somebody; reply `resume {ticket}` "
              "or `skip {ticket}`",
        "pt-BR": "tentei retomar e não consegui — precisa de alguém, responda `resume {ticket}` "
                 "ou `skip {ticket}`"},
    "still-holding": {
        "en": "it goes on waiting until somebody answers; only the cards that depend on it wait "
              "with it",
        "pt-BR": "segue esperando até alguém responder; só os cartões que dependem dele esperam "
                 "junto"},
}

# ── what the LIFECYCLE says, unprompted, as a job moves (#160) ───────────────────────────────────
#
# Every sentence here was welded into the code that emits it — eleven of them in `workflow.py`
# alone, half in Portuguese and half in English, so an English-configured client heard "Dividi o
# #12" and a Portuguese one heard "staging did not verify". Both directions of the same defect, in
# one file, next to each other.
#
# THE WORKFLOW MAY RENDER THESE. It holds `params.language` — a FIELD on `JobParams` precisely so
# a park announcement need not do IO to know what language to speak (see `io.py`) — and `pick` is
# a dict lookup plus `format`, which is deterministic and therefore safe inside a replay. The
# activities that render the rest hold the project row itself.

NARRATION: dict[str, dict[str, str]] = {
    # ── a job being picked up and landing ────────────────────────────────────────────────────────
    "pickup": {
        "en": "▶ Picking up #{issue}",
        "pt-BR": "▶ Pegando o #{issue}"},
    "merged": {
        "en": "✅ #{issue} merged to main",
        "pt-BR": "✅ #{issue} mergeado na main"},
    # ── what a card delivers into the product's context repository (T7) ─────────────────────────
    "delivers.documents": {
        "en": "📄 This card delivers its document into the product's documents (`{repo}`, folder "
              "`{folder}/`): no pull request in the code repository, no merge and no deploy. It is "
              "delivered when the document is filed, and whoever asked for it is told where to "
              "read it.",
        "pt-BR": "📄 Este card entrega o seu documento nos documentos do produto (`{repo}`, pasta "
                 "`{folder}/`): sem pull request no repositório de código, sem merge e sem deploy. "
                 "Ele é entregue quando o documento é arquivado, e quem o pediu fica sabendo onde "
                 "lê-lo.",
        "pt-PT": "📄 Este cartão entrega o seu documento nos documentos do produto (`{repo}`, "
                 "pasta `{folder}/`): sem pull request no repositório de código, sem merge e sem "
                 "deploy. É entregue quando o documento é arquivado, e quem o pediu é informado "
                 "de onde o pode ler."},
    "delivers.both": {
        "en": "📄 This card changes the code and writes a document for the product's documents "
              "(`{repo}`, folder `{folder}/`): the code goes by its pull request as usual, and the "
              "document is filed when that pull request merges.",
        "pt-BR": "📄 Este card muda o código e escreve um documento para os documentos do produto "
                 "(`{repo}`, pasta `{folder}/`): o código vai pelo seu pull request como sempre, "
                 "e o documento é arquivado quando esse pull request for mergeado.",
        "pt-PT": "📄 Este cartão altera o código e escreve um documento para os documentos do "
                 "produto (`{repo}`, pasta `{folder}/`): o código segue pelo seu pull request "
                 "como habitualmente, e o documento é arquivado quando esse pull request for "
                 "integrado."},
    "documents.filed": {
        "en": "✅ Delivered into the product's documents (`{repo}`, commit `{commit}`): {paths}. "
              "No pull request, no merge and no deploy were needed.",
        "pt-BR": "✅ Entregue nos documentos do produto (`{repo}`, commit `{commit}`): {paths}. "
                 "Não foram precisos pull request, merge nem deploy.",
        "pt-PT": "✅ Entregue nos documentos do produto (`{repo}`, commit `{commit}`): {paths}. "
                 "Não foram necessários pull request, merge nem deploy."},
    "documents.filed-with-the-code": {
        "en": "📄 The document of #{issue} is filed into the product's documents (`{repo}`, commit "
              "`{commit}`): {paths}.",
        "pt-BR": "📄 O documento do #{issue} foi arquivado nos documentos do produto (`{repo}`, "
                 "commit `{commit}`): {paths}.",
        "pt-PT": "📄 O documento do #{issue} foi arquivado nos documentos do produto (`{repo}`, "
                 "commit `{commit}`): {paths}."},
    "documents.unfiled": {
        "en": "the documents of #{issue} ({paths}) are written and read, and could not be filed "
              "into the product's documents (`{repo}`): {why}. Nothing is lost: they are kept "
              "with this job, and a resume files them again. The card is not delivered until "
              "they are.",
        "pt-BR": "os documentos do #{issue} ({paths}) estão escritos e lidos, e não puderam ser "
                 "arquivados nos documentos do produto (`{repo}`): {why}. Nada se perdeu: eles "
                 "ficam guardados neste job, e um resume os arquiva de novo. O card não está "
                 "entregue até que estejam.",
        "pt-PT": "os documentos do #{issue} ({paths}) estão escritos e lidos, e não puderam ser "
                 "arquivados nos documentos do produto (`{repo}`): {why}. Nada se perdeu: ficam "
                 "guardados neste job, e um resume arquiva-os de novo. O cartão não está "
                 "entregue até que o estejam."},
    # ── a park somebody has to answer ────────────────────────────────────────────────────────────
    "park.needs-you": {
        "en": "⏸ #{issue} stopped and needs you{who}\n{note}\n{ways}",
        "pt-BR": "⏸ #{issue} parou e precisa de vocês{who}\n{note}\n{ways}"},
    #: The two ways out of a park, as commands. Split because a park the factory itself judges
    #: unretryable must not teach `resume` — it would be answered, fail, and teach the reader that
    #: the messages are decoration. The verbs come from `contracts/commands.py`'s grammar.
    "park.both-verbs": {
        "en": "Reply *resume #{issue}* to try again, or *skip #{issue}* to set it aside.",
        "pt-BR": "Responda *resume #{issue}* para tentar de novo, ou *skip #{issue}* para "
                 "pô-lo de lado."},
    "park.skip-only": {
        "en": "Reply *skip #{issue}* to set it aside.",
        "pt-BR": "Responda *skip #{issue}* para pô-lo de lado."},
    # ── a stop nobody answered (ADR-0065): the day before its job ends, and when it has ────────
    "stop.ends": {
        "en": "⏳ Nobody has answered this yet, and the job on this card ends on {until}. The card "
              "stays here and its work is kept; an answer before then goes on at once (`resume` "
              "with what it should do, or `skip` to set it aside).\n\nWhat it stopped on: {why}",
        "pt-BR": "⏳ Ninguém respondeu a isto ainda, e o trabalho neste cartão termina em {until}. "
                 "O cartão continua aqui e o que foi feito fica guardado; uma resposta antes disso "
                 "segue na hora (`resume` com o que ele deve fazer, ou `skip` para pô-lo de lado)."
                 "\n\nO que o parou: {why}"},
    "stop.ends.notice": {
        "en": "⏳ #{issue} still waits for an answer, and its job ends on {until}. The card stays "
              "with you and its work is kept. It stopped on: {why}",
        "pt-BR": "⏳ O #{issue} ainda espera uma resposta, e o trabalho dele termina em {until}. O "
                 "cartão continua com vocês e o que foi feito fica guardado. O que o parou: "
                 "{why}"},
    "stop.ended": {
        "en": "⏹ The job on this card ended because nobody answered what it stopped on. The card "
              "stays here, with the people who can answer: no clock puts it back in the backlog. "
              "{kept} Answer when you can: `resume` puts it back to work, and a new job goes on "
              "from there.\n\nWhat it stopped on: {why}",
        "pt-BR": "⏹ O trabalho neste cartão terminou porque ninguém respondeu ao que o parou. O "
                 "cartão continua aqui, com quem pode responder: nenhum relógio o devolve ao "
                 "backlog. {kept} Responda quando puder: `resume` o põe de volta em andamento, e "
                 "um trabalho novo continua a partir daí.\n\nO que o parou: {why}"},
    "stop.ended.time": {
        "en": "⏹ The job on this card ended: it had lived the longest a job may. The card stays "
              "here: no clock puts it back in the backlog. {kept} `resume` puts it back to work, "
              "and a new job goes on from there.\n\nWhere it stood: {why}",
        "pt-BR": "⏹ O trabalho neste cartão terminou: chegou ao tempo máximo que um trabalho pode "
                 "durar. O cartão continua aqui: nenhum relógio o devolve ao backlog. {kept} "
                 "`resume` o põe de volta em andamento, e um trabalho novo continua a partir daí."
                 "\n\nOnde ele estava: {why}"},
    "stop.ended.release": {
        "en": "⏹ The job on this card ended because nobody approved its release. The change is "
              "merged and stays so; nothing was released. {kept}",
        "pt-BR": "⏹ O trabalho neste cartão terminou porque ninguém aprovou a liberação. A mudança "
                 "está integrada e continua assim; nada foi liberado. {kept}"},
    "stop.ended.notice": {
        "en": "⏹ The job on #{issue} ended with no answer. The card stays with you, its work is "
              "kept, and an answer starts it again. It stopped on: {why}",
        "pt-BR": "⏹ O trabalho no #{issue} terminou sem resposta. O cartão continua com vocês, o "
                 "que foi feito está guardado, e uma resposta o retoma. O que o parou: {why}"},
    "stop.skipped.kept": {
        "en": "What its job had written is kept: {kept}",
        "pt-BR": "O que o trabalho dele tinha escrito está guardado: {kept}"},
    "stop.no-reason": {"en": "it did not say", "pt-BR": "não foi dito"},
    "stop.kept.pull-request": {
        "en": "Its change is in the pull request {pr}, still open.",
        "pt-BR": "A mudança dele está no pull request {pr}, ainda aberto."},
    "stop.kept.branch": {
        "en": "What it had written is on the branch `{branch}`.",
        "pt-BR": "O que ele tinha escrito está na branch `{branch}`."},
    "stop.kept.documents": {
        "en": "The documents it had written ({paths}) are in {where}, not accepted by anybody yet.",
        "pt-BR": "Os documentos que ele tinha escrito ({paths}) estão em {where}, ainda sem que "
                 "ninguém os tenha aceitado."},
    "stop.kept.documents-here": {
        "en": "The documents it had written ({paths}) are kept by the factory and handed to the "
              "next job of this card.",
        "pt-BR": "Os documentos que ele tinha escrito ({paths}) ficam guardados pela fábrica e vão "
                 "para o próximo trabalho deste cartão."},
    "stop.kept.nothing": {
        "en": "It had written nothing yet.", "pt-BR": "Ele não tinha escrito nada ainda."},
    "stop.kept.not": {
        "en": "What it had spent and asked could not be written down: the next job starts from the "
              "branch alone.",
        "pt-BR": "O que ele já tinha gasto e perguntado não pôde ser anotado: o próximo trabalho "
                 "parte só da branch."},
    # ── one try of the factory's own before a person is asked ──────────────────────────────────
    "stop.tried-once": {
        "en": "⏳ This stopped, and the factory tries it once more by itself in {minutes} min, "
              "before anybody is asked. Nobody needs to do anything on the card.\n\n"
              "What it stopped on: {why}",
        "pt-BR": "⏳ Isto parou, e a fábrica tenta mais uma vez sozinha daqui a {minutes} min, "
                 "antes de chamar alguém. Ninguém precisa fazer nada no cartão.\n\nO que o parou: "
                 "{why}"},
    "stop.was-tried": {
        "en": "The factory already ran it again once by itself, and it stopped again.",
        "pt-BR": "A fábrica já o executou de novo uma vez sozinha, e ele parou outra vez."},
    #: A STOP THAT IS THE TECH LEAD'S SESSION'S BEFORE ANY PERSON'S, on the card; then, for the
    #: person who is told after it, what it found and tried, or that it never answered
    "lead.has-it": {
        "en": "⏸ This stopped, and the Tech Lead is looking at it. Nobody needs to do anything on "
              "the card: a person is asked only if the Tech Lead cannot settle it.\n\n"
              "What it stopped on: {why}",
        "pt-BR": "⏸ Isto parou, e o Tech Lead está cuidando. Ninguém precisa fazer nada no "
                 "cartão: uma pessoa só é chamada se o Tech Lead não conseguir resolver.\n\n"
                 "O que o parou: {why}"},
    "lead.tried": {
        "en": "What the Tech Lead found and tried before you were asked: {tried}",
        "pt-BR": "O que o Tech Lead encontrou e tentou antes de chamar você: {tried}"},
    "lead.silent": {
        "en": "The Tech Lead did not answer within an hour, so this comes to you.",
        "pt-BR": "O Tech Lead não respondeu em uma hora, por isso isto chega a você."},
    "lead.has-the-merge": {
        "en": "This change does not go in by itself: {why}. The Tech Lead looks at it before "
              "anybody is asked.",
        "pt-BR": "Esta mudança não entra sozinha: {why}. O Tech Lead olha para ela antes de "
                 "alguém ser chamado."},
    "lead.has-the-merge.unnamed": {
        "en": "This change does not go in by itself. The Tech Lead looks at it before anybody is "
              "asked.",
        "pt-BR": "Esta mudança não entra sozinha. O Tech Lead olha para ela antes de alguém ser "
                 "chamado."},
    "lead.leaves-the-merge": {
        "en": "The Tech Lead looked at this merge and leaves it to a person.\n\n"
              "What it found and tried: {why}",
        "pt-BR": "O Tech Lead olhou para este merge e deixa-o para uma pessoa.\n\n"
                 "O que encontrou e tentou: {why}"},
    "lead.silent-at-the-merge": {
        "en": "The pull request {why} waits for a person to merge it: the Tech Lead did not answer "
              "within an hour.",
        "pt-BR": "O pull request {why} espera o merge de uma pessoa: o Tech Lead não respondeu em "
                 "uma hora."},
    "lead.the-merge-is-yours": {
        "en": "#{issue}: the merge of {pr} waits for a person.",
        "pt-BR": "#{issue}: o merge de {pr} espera uma pessoa."},
    "lead.has-the-deploy": {
        "en": "The change is merged, and the deploy that brings it live did not go green. {why} "
              "The Tech Lead is looking at it: nobody needs to do anything on the card, which is "
              "delivered as soon as a deploy with this change goes green.",
        "pt-BR": "A mudança foi integrada, e o deploy que a coloca no ar não ficou verde. {why} O "
                 "Tech Lead está cuidando: ninguém precisa fazer nada no cartão, que é entregue "
                 "assim que um deploy com esta mudança ficar verde."},
    "lead.leaves-the-deploy": {
        "en": "The change is merged, and the deploy that brings it live did not go green. {why}\n\n"
              "What the Tech Lead found and tried: {tried}\n\nThe card is delivered by itself as "
              "soon as a deploy with this change goes green.",
        "pt-BR": "A mudança foi integrada, e o deploy que a coloca no ar não ficou verde. {why}"
                 "\n\nO que o Tech Lead encontrou e tentou: {tried}\n\nO cartão é entregue sozinho "
                 "assim que um deploy com esta mudança ficar verde."},
    "lead.nobody-answered": {
        "en": "nothing: it did not answer.",
        "pt-BR": "nada: ele não respondeu."},
    #: A job that was answered and has no place in the lane to go on in (ADR-0065)
    "turn.waits": {
        "en": "answered: it goes on by itself at the next place free in the project's lane, before "
              "any new card",
        "pt-BR": "respondido: continua sozinho na próxima vaga livre da fila do projeto, antes de "
                 "qualquer cartão novo"},
    #: A park that carries a DecisionRequest: the question is the agent's own words and arrives
    #: already written, so only the frame is translated.
    "park.decision": {
        "en": "⏸ #{issue}: {question}\n{note}\n"
              "Reply `decision: <option>` ({keys}) — or use the panel.",
        "pt-BR": "⏸ #{issue}: {question}\n{note}\n"
                 "Responda `decisão: <opção>` ({keys}) — ou use o painel."},
    # ── a conflict with the base that nothing settled (`techlead/conflict_question.py`, #1303) ────
    "conflict.asked": {
        "en": "{card} and {theirs} changed the same lines of {files}, and the factory could not "
              "put the two together by itself: should it try again, or skip this card?",
        "pt-BR": "{card} e {theirs} mexeram nas mesmas linhas de {files}, e a fábrica não "
                 "conseguiu juntar os dois sozinha: ela tenta de novo, ou pula este card?"},
    "conflict.asked.red": {
        "en": "{card} no longer passes its checks with what was merged since it was built, and "
              "the factory could not repair it by itself: should it try again, or skip this card?",
        "pt-BR": "{card} não passa mais nas verificações com o que entrou depois que ficou pronto, "
                 "e a fábrica não conseguiu consertar sozinha: ela tenta de novo, ou pula este "
                 "card?"},
    "conflict.theirs": {"en": "what was merged since", "pt-BR": "o que entrou depois"},
    "conflict.files": {"en": "files that could not be listed",
                       "pt-BR": "arquivos que não puderam ser listados"},
    "conflict.more": {"en": " and {count} more", "pt-BR": " e mais {count}"},
    "conflict.retry": {"en": "Try again", "pt-BR": "Tentar de novo"},
    "conflict.retry.then": {
        "en": "the factory puts the two together again, on the base as it is now",
        "pt-BR": "a fábrica junta os dois de novo, sobre a base como está agora"},
    "conflict.skip": {"en": "Skip this card", "pt-BR": "Pular este card"},
    "conflict.skip.then": {
        "en": "the next card runs, and this pull request stays open",
        "pt-BR": "o próximo card roda, e este pull request fica aberto"},
    "conflict.answers": {
        "en": "Reply `decision: {retry}` for it to try again, or `decision: {skip}` for the next "
              "card to run, or use the panel. Neither asks you for git.",
        "pt-BR": "Responda `decisão: {retry}` para ela tentar de novo, ou `decisão: {skip}` para o "
                 "próximo card rodar, ou use o painel. Nenhuma das duas pede git a você."},
    # ── who acts now, said on the card (`say_who_acts`) ──────────────────────────────────────────
    "service.trying": {
        "en": "⏳ This stopped on {detail}. The factory tries again by itself, in {minutes} min "
              "and then at longer intervals, for up to {hours} hours. Nobody needs to do "
              "anything on the card.",
        "pt-BR": "⏳ Isto parou por {detail}. A fábrica tenta de novo sozinha, daqui a {minutes} "
                 "min e depois em intervalos maiores, por até {hours} horas. Ninguém precisa "
                 "fazer nada."},
    # a try that pays for a run again keeps its own, shorter bound (`classify.remedy_for`)
    "park.passed": {
        "en": "▶️ What stopped this has passed: the factory tried again by itself and it went "
              "through. It had stopped on: {why}. Nothing is asked of anybody.",
        "pt-BR": "▶️ O que parou isto já passou: a fábrica tentou de novo sozinha e funcionou. "
                 "Tinha parado em: {why}. Nada é pedido a ninguém."},
    "park.passed.a-step": {
        "en": "a step of the job that failed each time it was tried (the worker's log has the "
              "cause)",
        "pt-BR": "um passo do trabalho que falhou em todas as tentativas (a causa está no log do "
                 "worker)"},
    "park.passed.out-of-time": {
        "en": "a step of the job that ran out of time (the machine under it was interrupted, or "
              "did not answer)",
        "pt-BR": "um passo do trabalho que passou do tempo (a máquina embaixo dele foi "
                 "interrompida ou não respondeu)"},
    "park.passed.pr": {
        "en": "▶️ What stopped this has passed: the factory tried again by itself and it went "
              "through. It had stopped on: {why}. Left: its pull request has to pass its checks "
              "and be merged.",
        "pt-BR": "▶️ O que parou isto já passou: a fábrica tentou de novo sozinha e funcionou. "
                 "Tinha parado em: {why}. Falta o pull request passar nas verificações e receber "
                 "o merge."},
    "service.paid": {
        "en": "⏳ This stopped on {detail}. The factory runs it again by itself in {minutes} min, "
              "and only a few times, because each run starts the work over. Nobody needs to do "
              "anything on the card.",
        "pt-BR": "⏳ Isto parou por {detail}. A fábrica executa de novo sozinha daqui a {minutes} "
                 "min, e só algumas vezes, porque cada execução recomeça o trabalho. Ninguém "
                 "precisa fazer nada."},
    # ── a required build whose result expired when the base moved (the gate's note, the card, the
    #    operators' notice): nothing on the forge runs it again by itself ──
    "build.expired": {
        "en": "the base moved and the required build expired; if none is running at the next "
              "look, the factory asks for it again",
        "pt-BR": "a base mudou e a verificação obrigatória expirou; se nenhuma estiver rodando na "
                 "próxima leitura, a fábrica pede-a de novo"},
    "build.expired.at_the_order": {
        "en": "the base moved again and the required build expired; the factory asks for it once "
              "the merge is ordered",
        "pt-BR": "a base mudou de novo e a verificação obrigatória expirou; a fábrica pede-a assim "
                 "que o merge for pedido"},
    "build.expired.asked": {
        "en": "the build expired because the base moved; asked for again at {at} UTC",
        "pt-BR": "a verificação expirou porque a base mudou; pedida de novo às {at} UTC"},
    "build.expired.refused": {
        "en": "the build expired because the base moved, and the repository refused at {at} UTC to "
              "run it again: {why}",
        "pt-BR": "a verificação expirou porque a base mudou, e o repositório recusou às {at} UTC "
                 "executá-la de novo: {why}"},
    "build.expired.yours": {
        "en": "the build expired because the base moved, and the factory stopped asking for it: "
              "run it again on the pull request's page; a merge already ordered goes in once it "
              "passes",
        "pt-BR": "a verificação expirou porque a base mudou, e a fábrica deixou de a pedir: "
                 "execute-a de novo na página do pull request; um merge já pedido entra quando ela "
                 "passar"},
    "build.expired.card": {
        "en": "The merge of this card waits on a build that nobody is running. The base moved, "
              "the result of the required build expired, and asking for it again did not settle "
              "it. Run that build again on the pull request's page: a merge already ordered "
              "stands, and goes in once it passes. Or ask for a change here.",
        "pt-BR": "O merge deste cartão espera por uma verificação que ninguém está executando. A "
                 "base mudou, o resultado da verificação obrigatória expirou, e pedi-la de novo "
                 "não resolveu. Execute essa verificação de novo na página do pull request: um "
                 "merge já pedido mantém-se, e entra quando ela passar. Ou peça uma "
                 "alteração aqui."},
    "build.expired.notice": {
        "en": "#{issue}: the merge of {pr} waits on a build that nobody is running: the base "
              "moved, its required build expired, and asking for it again did not settle it. Run "
              "it again on the pull request's page; a merge already ordered goes in once it "
              "passes.",
        "pt-BR": "#{issue}: o merge de {pr} espera por uma verificação que ninguém está "
                 "executando: a base mudou, a verificação obrigatória expirou, e pedi-la de "
                 "novo não resolveu. Execute-a de novo na página do pull request; um merge já "
                 "pedido entra quando ela passar."},
    "review.unsettled": {
        "en": "The Tech Lead sent this back once for what the review found not met, and the pass "
              "changed nothing. The merge is for a person to decide.",
        "pt-BR": "O Tech Lead pediu mais uma passagem pelo que a revisão achou não atendido, e "
                 "ela não mudou nada. O merge fica para uma pessoa decidir."},
    "self-heal": {
        "en": "⏳ #{issue} — {say}",
        "pt-BR": "⏳ #{issue} — {say}"},
    # ── what this platform's own review found, after the merge ───────────────────────────────────
    "review.flag": {
        "en": "⚠️ #{issue} merged, but the review {what} (score {score}). {detail}\n\n"
              "This did not block the delivery — review is advisory. I am flagging it for "
              "somebody to look at.",
        "pt-BR": "⚠️ #{issue} mergeou, mas a revisão {what} (nota {score}). {detail}\n\n"
                 "Isto não bloqueou a entrega — revisão é consultiva. Estou marcando para "
                 "alguém olhar."},
    "review.rejected": {"en": "REJECTED it", "pt-BR": "REJEITOU"},
    "review.critical": {"en": "raised something critical",
                        "pt-BR": "levantou algo crítico"},
    # ── the tail of the chain: a last stage with no production behind it ─────────────────────────
    "stage.no-environment": {
        "en": "✅ #{issue} merged. This project declares no environment to observe and no "
              "production stage, so nothing further is waiting on anybody.",
        "pt-BR": "✅ #{issue} mergeado. Este projeto não declara nenhum ambiente para observar "
                 "nem estágio de produção, então não há mais nada esperando ninguém."},
    "stage.confirm-at": {
        "en": "✅ #{issue}: {stage} is green and there is no production stage after it — please "
              "confirm the change is right: {where}",
        "pt-BR": "✅ #{issue}: {stage} está verde e não há estágio de produção depois dele — "
                 "confirmem, por favor, que a mudança está certa: {where}"},
    "stage.confirm-no-url": {
        "en": "✅ #{issue}: {stage} is green and there is no production stage after it, so a "
              "person confirming it is the only check left — and this project declares no `url:` "
              "for {stage} in `.beeverforge/project.yaml`, so I cannot say where to look.",
        "pt-BR": "✅ #{issue}: {stage} está verde e não há estágio de produção depois dele, "
                 "então alguém confirmar é a única checagem que resta — e este projeto não "
                 "declara `url:` para {stage} em `.beeverforge/project.yaml`, então não tenho "
                 "como dizer onde olhar."},
    "stage.unverified": {
        "en": "⚠️ #{issue}: staging did not verify ({why}) — production is not waiting on "
              "anybody until this is looked at",
        "pt-BR": "⚠️ #{issue}: o staging não verificou ({why}) — a produção não está esperando "
                 "ninguém até alguém olhar isto"},
    # ── the production gate ──────────────────────────────────────────────────────────────────────
    "prod.window-elapsed": {
        "en": "⏰ #{issue}: the production approval window ({days}d) elapsed with no answer. "
              "Nothing shipped. Re-run the promotion when somebody can approve it.",
        "pt-BR": "⏰ #{issue}: a janela de aprovação de produção ({days}d) passou sem resposta. "
                 "Nada foi publicado. Rode a promoção de novo quando alguém puder aprovar."},
    "prod.still-waits": {
        "en": "⏰ #{issue} has waited {days} days for its production approval. Nothing shipped, "
              "and it goes on waiting: approve it on the panel when somebody can. The other cards "
              "are not held by it.",
        "pt-BR": "⏰ O #{issue} espera há {days} dias a aprovação para produção. Nada foi "
                 "publicado, e ele continua esperando: aprove no painel quando alguém puder. Os "
                 "outros cartões não ficam presos por ele."},
    "prod.another-change": {
        "en": "↩️ #{issue} was tried before production and is not right yet — nothing was "
              "released, and it goes back as a new change from the base (pass {n} of {of})",
        "pt-BR": "↩️ #{issue} foi experimentado antes da produção e ainda não está certo — nada "
                 "foi publicado, e ele volta como uma mudança nova a partir da base (passada {n} "
                 "de {of})"},
    "prod.released": {
        "en": "#{issue} released to production",
        "pt-BR": "#{issue} publicado em produção"},
    "prod.failed": {
        "en": "❌ #{issue}: the production release did not complete ({why}) — it was approved, "
              "so somebody is waiting on an outcome that has not arrived",
        "pt-BR": "❌ #{issue}: a publicação em produção não terminou ({why}) — foi aprovada, "
                 "então tem gente esperando um desfecho que não chegou"},
    # ── a ticket too large for one pass, split into children ─────────────────────────────────────
    "split.head": {
        "en": "✂️ I split {parent} — {title} into {n}: it was too large ({why}).",
        "pt-BR": "✂️ Dividi o {parent} — {title} em {n}: era grande demais ({why})."},
    "split.created": {
        "en": " I created them and sent them to {where}:\n{children}",
        "pt-BR": " Criei e mandei pra {where}:\n{children}"},
    #: ONE STRAGGLER AND SEVERAL ARE DIFFERENT SENTENCES, and the difference is the half a person
    #: acts on. The first version of this row said "drag them" for a single stuck card, next to a
    #: list of three — measured on the pilot, where the reader could not tell from the sentence
    #: whether one card or all three needed moving. Portuguese hid it (`arrasta` is impersonal),
    #: which is exactly why a per-language table needs both rows rather than one clever one.
    #: `{queue}` and `{backlog}` are the columns AS THIS PROJECT'S BOARD CALLS THEM (#502): the
    #: people who queued the work look for them on their own board, which may say `A Fazer`. In
    #: Portuguese a name is introduced as "coluna …", which agrees with any name (review of #507).
    "split.straggler-one": {
        "en": " I created all {n}, but could not move {stuck} to {queue} — drag that one onto the "
              "board, after the others, or it will never run:\n{children}",
        "pt-BR": " Criei os {n}, mas não consegui mover {stuck} pra coluna {queue} — arrasta esse "
                 "no quadro, depois dos outros, senão ele fica sem rodar:\n{children}"},
    "split.stragglers": {
        "en": " I created all {n}, but could not move {stuck} to {queue} — drag those onto the "
              "board, in order, or they will never run:\n{children}",
        "pt-BR": " Criei os {n}, mas não consegui mover {stuck} pra coluna {queue} — arrasta esses "
                 "no quadro, na ordem, senão ficam sem rodar:\n{children}"},
    #: WHICH CHILD IS THE STUCK ONE, on its own line. The sentence names the ref and the list
    #: repeated three near-identical titles under it, so a reader had to cross-reference a number
    #: against them. A list that shows a problem must show it where the problem is.
    "split.not-queued": {"en": "NOT QUEUED — drag this one",
                         "pt-BR": "FORA DA FILA — arrasta este"},
    "split.to-todo": {
        "en": "{queue} (they run one at a time, in order)",
        "pt-BR": "coluna {queue} (rodam um por vez, em ordem)"},
    "split.to-backlog": {"en": "{backlog}", "pt-BR": "coluna {backlog}"},
    #: WHAT IS LEFT ON THE PARENT'S OWN CARD, which outlives the channel message above and is
    #: where somebody reads the history six months later. `SPLIT INTO` COMES FIRST AND "NOT
    #: REJECTED" IS SAID OUT LOUD: the card is closed as not delivered — it shipped nothing, its
    #: children carry the work — and the vendor's own label for that close is "not planned",
    #: which a person reads as "somebody turned this down" unless the note beside it says
    #: otherwise. Welded English in the activity until 2026-09-19.
    "split.parent.closed": {
        "en": "✂️ Split into {children} ({where}). This card was too large for one pass "
              "({why}), so its work continues in those cards. It is closed as NOT delivered "
              "because nothing ships under this number — it was not rejected.",
        "pt-BR": "✂️ Dividido em {children} ({where}). Este cartão era grande demais para uma "
                 "passada só ({why}), então o trabalho continua nesses cartões. Está fechado como "
                 "NÃO entregue porque nada é entregue neste número — ele não foi rejeitado."},
    "split.parent.in-backlog": {
        "en": "in Backlog — drag to TO-DO in order when ready",
        "pt-BR": "no Backlog — arrasta pra TO-DO, na ordem, quando for a hora"},
    "split.parent.existing": {
        "en": "existing child cards; their board positions were not checked",
        "pt-BR": "cartões filhos existentes; suas posições no quadro não foram verificadas"},
    "split.parent.in-todo": {
        "en": "in TO-DO — each starts only after the part before it is delivered",
        "pt-BR": "em TO-DO — cada um só começa depois que a parte anterior for entregue"},
    "split.parent.straggler-one": {
        "en": "in TO-DO except {stuck} — the board move failed; drag that one to TO-DO after the "
              "others or it will never run",
        "pt-BR": "em TO-DO, menos {stuck} — o quadro recusou a mudança; arrasta esse pra TO-DO "
                 "depois dos outros, senão ele fica sem rodar"},
    "split.parent.stragglers": {
        "en": "in TO-DO except {stuck} — the board move failed; drag those to TO-DO in order or "
              "they will never run",
        "pt-BR": "em TO-DO, menos {stuck} — o quadro recusou a mudança; arrasta esses pra TO-DO, "
                 "na ordem, senão ficam sem rodar"},
    # ── the deploy watch, and the budget that stops pickup ───────────────────────────────────────
    "deploy.outcome": {
        "en": "{icon} {project}#{issue}: {env} deploy {status}{where}{invite}",
        "pt-BR": "{icon} {project}#{issue}: deploy de {env} {status}{where}{invite}"},
    "deploy.invitation": {
        "en": " — please take a look: {url}",
        "pt-BR": " — deem uma olhada, por favor: {url}"},
    "deploy.status.success": {"en": "success", "pt-BR": "OK"},
    "deploy.status.failure": {"en": "failure", "pt-BR": "falhou"},
    "deploy.status.timeout": {"en": "timeout", "pt-BR": "estourou o tempo"},
    "rate-pause": {
        "en": "⏸️ the factory is not taking cards right now: this deployment's {forge} {resource} "
              "budget is spent ({remaining} left). It refills at {when} and pickup resumes on its "
              "own — nothing is lost and nothing needs restarting. If this repeats every hour, "
              "the board reads are costing more than they should: `beeverforge doctor {project}` "
              "prints the budget and what is spending it.",
        "pt-BR": "⏸️ a fábrica não está pegando cartões agora: o orçamento de {resource} do "
                 "{forge} deste deployment acabou (restam {remaining}). Ele recompõe às {when} e "
                 "o pickup volta sozinho — nada se perde e nada precisa ser reiniciado. Se isso "
                 "repetir toda hora, as leituras do quadro estão custando mais do que deveriam: "
                 "`beeverforge doctor {project}` mostra o orçamento e o que está gastando."},
    #: When the forge did not say WHEN the budget refills. A word, because it lands inside the
    #: sentence above — "it refills at soon" is what a welded English literal produced in a
    #: Portuguese message.
    "rate-pause.soon": {"en": "soon", "pt-BR": "daqui a pouco"},
    # ── what the in-job machine says on the ticket and in the channel ────────────────────────────
    #
    # THE REASON IS NEVER TRANSLATED, and that is not an oversight. A park's `note` travels on the
    # RunResult, and `classify()` reads it to decide what kind of failure it was, `memory` hashes
    # it to recognise the same failure twice, and the self-heal gates on both. It is an IDENTITY.
    # What a person reads is the FRAME around it, and the frame is what these entries are.
    "job.hold": {"en": "{mention}{verb} — {reason}", "pt-BR": "{mention}{verb} — {reason}"},
    "job.verb.on-hold": {"en": "on hold", "pt-BR": "em espera"},
    "job.verb.needs-refinement": {"en": "needs refinement", "pt-BR": "precisa de refinamento"},
    "job.on-hold": {"en": "{mention}On hold — {reason}",
                    "pt-BR": "{mention}Em espera — {reason}"},
    # a park nobody who asked for the card can settle (`RunResult.operators_only`)
    "job.hold.operators-only": {
        "en": "The people who run the factory have been told: nothing is asked of whoever asked "
              "for this card.",
        "pt-BR": "Quem opera a fábrica foi avisado: nada é pedido a quem pediu este cartão."},
    "job.needs-you": {"en": "{ticket} needs you: {state} — {reason}",
                      "pt-BR": "{ticket} precisa de vocês: {state} — {reason}"},
    # ── each criterion's kind, decided before the card runs (the stop of 2026-12-12) ──
    "kinds.decided": {
        "en": "Decided before this card runs, for each acceptance criterion nobody declared: "
              "{readings} proven by reading what the card delivers, {checks} by a check that runs.",
        "pt-BR": "Decidido antes de este cartão rodar, para cada critério de aceitação que ninguém "
                 "declarou: {readings} provado(s) pela leitura do que o cartão entrega, {checks} "
                 "por uma verificação que roda."},
    # ── every criterion's proof, fixed before the card starts (proof at the source) ──
    "proofs.decided": {
        "en": "How each acceptance criterion is proven, fixed before this card starts: {proofs}. "
              "{ends}",
        "pt-BR": "Como cada critério de aceitação é provado, fixado antes de este cartão começar: "
                 "{proofs}. {ends}"},
    "job.plan.by-hand": {
        "en": "Waits for a person to verify criterion {criteria} by hand, as was said when this "
              "card started.",
        "pt-BR": "Espera que uma pessoa verifique à mão o critério {criteria}, como foi dito "
                 "quando este cartão começou."},
    "job.plan.not-met": {
        "en": "The review found criterion {criteria} not met.",
        "pt-BR": "A revisão achou o critério {criteria} não atendido."},
    "job.plan.operators": {
        "en": "The proof of criterion {criteria} did not happen; the people who run the factory "
              "have been told, and nothing is asked of you for it.",
        "pt-BR": "A prova do critério {criteria} não aconteceu; quem opera a fábrica foi avisado, "
                 "e nada é pedido a você por isso."},
    "job.plan.operators-told": {
        "en": "{ticket}: the proof of criterion {criteria} did not happen after one repair pass "
              "(a `test` with no test added, a gate that did not run, no proof fixed before the "
              "start, or a document the review did not read whole) — the pull request waits for "
              "a person.",
        "pt-BR": "{ticket}: a prova do critério {criteria} não aconteceu depois de uma passada de "
                 "reparo (um `test` sem teste acrescentado, uma verificação que não rodou, "
                 "nenhuma prova fixada antes do início, ou um documento que a revisão não leu "
                 "inteiro) — o pull request espera uma pessoa."},
    "job.plan.documents-told": {
        "en": "Not read whole for criterion {criteria}: {documents}. Reading the change again "
              "opens them no better. If one is too long, raise what a review is shown of the "
              "documents (`BEEVERFORGE_REVIEW_DOCUMENTS_MAX`) and ask for another review; "
              "otherwise a person reads it and merges.",
        "pt-BR": "Não foi lido inteiro, para o critério {criteria}: {documents}. Ler a mudança de "
                 "novo não os abre melhor. Se um for longo demais, aumente o que uma revisão "
                 "recebe dos documentos (`BEEVERFORGE_REVIEW_DOCUMENTS_MAX`) e peça outra "
                 "revisão; senão, uma pessoa lê e faz o merge."},
    "proofs.ends": {
        "en": "Before this card starts: {ends}",
        "pt-BR": "Antes de este cartão começar: {ends}"},
    "lane.held": {
        "en": "{count} queued card(s) wait for {card} ({first}), and {pr} has waited {hours} h for "
              "a person's merge. Merge it, or ask for what to change. Other cards go on.",
        "pt-BR": "{count} cartão(ões) da fila esperam por {card} ({first}), e {pr} espera há "
                 "{hours} h pelo merge de uma pessoa. Faça o merge, ou peça o que mudar. Os outros "
                 "cartões seguem."},
    "job.conflict.asked": {
        "en": "bring the latest base in: it changes the same lines as this change, and both must "
              "stay",
        "pt-BR": "trazer a base mais recente: ela muda as mesmas linhas desta mudança, e as duas "
                 "têm de ficar"},
    "lane.held.last": {"en": " This is the last time it is said here.",
                       "pt-BR": " É a última vez que isto é dito aqui."},
    "job.pr-ready.lead": {
        "en": "The pull request is open: {pr}{review}\n\nIt does not go in by itself, and the Tech "
              "Lead looks at it first. Nobody needs to do anything.",
        "pt-BR": "O pull request está aberto: {pr}{review}\n\nEle não entra sozinho, e o Tech Lead "
                 "olha para ele primeiro. Ninguém precisa fazer nada."},
    "job.pr-ready.pass": {
        "en": "The pull request is open: {pr}{review}\n\nThe review found part of what the card "
              "asks not met, and the factory is correcting it. Nobody needs to do anything yet; "
              "whoever asked for the card hears if it ends with them.",
        "pt-BR": "O pull request está aberto: {pr}{review}\n\nA revisão achou que parte do que o "
                 "cartão pede não foi atendida, e a fábrica está corrigindo. Ninguém precisa fazer "
                 "nada por enquanto; quem pediu o cartão é avisado se terminar com essa pessoa."},
    "job.pr-ready": {"en": "PR ready for review: {pr}{review}\n\nA person completes it. An "
                           "approval alone leaves it open; once it is merged, here or on the "
                           "forge, this card goes on by itself.",
                     "pt-BR": "PR pronto para revisão: {pr}{review}\n\nUma pessoa o conclui. Uma "
                              "aprovação sozinha o deixa aberto; quando o merge for feito, aqui "
                              "ou no repositório, este cartão segue sozinho."},
    # ── the main line is red, and this card is not what broke it ──
    "main.red.card": {
        "en": "The work of this card is done, and nobody has to do anything on it. It waits "
              "because the product's main line, where everybody's work goes in, is red since "
              "{since}. What fails there, without this change too: {tests}.\n\nOnce the main line "
              "is green again, this card takes it in, runs its checks again and goes on by "
              "itself. Until then nothing is paid on it. The work is in {pr}.",
        "pt-BR": "O trabalho deste cartão está feito e ninguém precisa fazer nada nele. Ele espera "
                 "porque a linha principal do produto, onde entra o trabalho de todos, está com "
                 "erro desde {since}. O que falha lá, também sem esta mudança: {tests}.\n\n"
                 "Quando a linha principal voltar a passar, este cartão a incorpora, executa as "
                 "verificações de novo e segue sozinho. Até lá nada é gasto nele. O trabalho está "
                 "em {pr}."},
    "main.red.beside": {
        "en": "Beside it, `{base}` is red itself, and that is not this card's and was left as it "
              "is: {tests}.",
        "pt-BR": "Ao lado disso, a própria `{base}` está com erro, o que não é deste cartão e "
                 "ficou como está: {tests}."},
    "main.red.waits": {
        "en": "nobody has to do anything: the product's main line is red since {since} ({tests}), "
              "and this card goes on by itself once it is green",
        "pt-BR": "ninguém precisa fazer nada: a linha principal do produto está com erro desde "
                 "{since} ({tests}), e este cartão segue sozinho quando ela voltar a passar"},
    "main.red.looks": {
        "en": "the product's main line moved: this card takes it in and runs its checks on it",
        "pt-BR": "a linha principal do produto mudou: este cartão a incorpora e executa as "
                 "verificações nela"},
    "main.red.broke": {
        "en": "#{issue} waits for its project's main line to be green again, and running it on "
              "today's broke {n} times in a row: {why}. It is tried again every quarter of an "
              "hour. The card has nothing to do with it: the box or the forge has.",
        "pt-BR": "#{issue} espera que a linha principal do projeto volte a passar, e executá-lo na "
                 "de hoje quebrou {n} vezes seguidas: {why}. Tenta-se de novo a cada quinze "
                 "minutos. O problema não é do cartão: é da caixa ou do repositório."},
    "main.red.long": {
        "en": "the product's main line is red in the factory's own checks since {since} ({tests}), "
              "and the checks of this pull request pass, so its merge is yours",
        "pt-BR": "a linha principal do produto está com erro nas verificações da própria fábrica "
                 "desde {since} ({tests}), e as verificações deste pull request passam, por isso o "
                 "merge é seu"},
    "main.red.day": {
        "en": "#{issue} has waited for more than a day for its project's main line, red since "
              "{since} ({tests}). {cause} It goes on waiting by itself; what can be done is to "
              "mend the main line with a change of its own, or to read {pr} and merge it.",
        "pt-BR": "#{issue} espera há mais de um dia pela linha principal do projeto, com erro "
                 "desde {since} ({tests}). {cause} Ele continua esperando sozinho; o que se pode "
                 "fazer é consertar a linha principal com uma mudança própria, ou ler {pr} e "
                 "fazer o merge."},
    "main.red.day.cause.failure": {
        "en": "The forge's checks of this pull request are red too.",
        "pt-BR": "As verificações deste pull request no repositório também estão com erro."},
    "main.red.day.cause.pending": {
        "en": "The forge's checks of this pull request have not finished: a build that expired "
              "when the line moved is not run again by itself.",
        "pt-BR": "As verificações deste pull request no repositório não terminaram: uma execução "
                 "que expirou quando a linha mudou não é refeita sozinha."},
    "main.red.day.cause.unread": {
        "en": "The forge's checks of this pull request pass or could not be read.",
        "pt-BR": "As verificações deste pull request no repositório passam ou não puderam ser "
                 "lidas."},
    "merge.refused.told": {
        "en": "#{issue}: the repository refused the merge of {pr} three times in a row. Its "
              "words: {why}",
        "pt-BR": "#{issue}: o repositório recusou três vezes seguidas o merge de {pr}. As "
                 "palavras dele: {why}"},
    "main.red.long.nothing": {
        "en": "the product's main line is red in the factory's own checks since {since} ({tests}), "
              "and no check ran on this pull request, so nothing says that it passes: its merge "
              "is yours",
        "pt-BR": "a linha principal do produto está com erro nas verificações da própria fábrica "
                 "desde {since} ({tests}), e nenhuma verificação rodou neste pull request, então "
                 "nada diz que ele passa: o merge é seu"},
    "main.red.notice": {
        "en": "The main line of {project} is red since {since}, whichever card runs its checks. "
              "What fails: {tests}. It is mended by a change of its own. The cards it holds say "
              "so, nothing is paid on them, and they go on by themselves once it is green.",
        "pt-BR": "A linha principal de {project} está com erro desde {since}, seja qual for o "
                 "cartão que execute as verificações. O que falha: {tests}. Conserta-se com uma "
                 "mudança própria. Os cartões que ela segura dizem isso, nada é gasto neles, e "
                 "seguem sozinhos quando ela voltar a passar."},
    "main.green.notice": {
        "en": "The main line of {project} is green again. The cards it held go on by themselves.",
        "pt-BR": "A linha principal de {project} voltou a passar. Os cartões que ela segurava "
                 "seguem sozinhos."},
    "main.green.card": {
        "en": "The product's main line is green again. This card took it in and its checks pass; "
              "they run once more on {pr}, and the factory merges it when they do.",
        "pt-BR": "A linha principal do produto voltou a passar. Este cartão a incorporou e as "
                 "verificações passam; elas são executadas mais uma vez em {pr}, e a fábrica faz o "
                 "merge quando passarem."},
    "main.green.card.yours": {
        "en": "The product's main line is green again. This card took it in and its checks pass. "
              "What is left is a person's: the merge of {pr}.",
        "pt-BR": "A linha principal do produto voltou a passar. Este cartão a incorporou e as "
                 "verificações passam. O que falta é de uma pessoa: o merge de {pr}."},
    "main.green.card.reading": {
        "en": "The product's main line is green again. This card took it in and its checks pass. "
              "What is on {pr} is read once more, whatever was read before the wait, and its tests "
              "are counted again against the line as it is now.",
        "pt-BR": "A linha principal do produto voltou a passar. Este cartão a incorporou e as "
                 "verificações passam. O que está em {pr} é lido mais uma vez, seja o que for que "
                 "tenha sido lido antes da espera, e seus testes são contados de novo contra a "
                 "linha como está agora."},
    "setup.broken.notice": {
        "en": "The setup of {project} fails on its own main line, whichever card meets it: "
              "`{command}`. No card is to blame; nothing merges by it. It is mended by a change of "
              "its own.",
        "pt-BR": "O setup de {project} falha na própria linha principal, seja qual for o cartão "
                 "que o encontre: `{command}`. A culpa não é de nenhum cartão; nada é feito merge "
                 "por causa disso. Conserta-se com uma mudança própria."},
    "main.arming.stands": {
        "en": "A merge is armed on {pr} and could not be withdrawn while the card waits for the "
              "main line ({why}): it may land before the new review reads it. Withdraw it on the "
              "forge.",
        "pt-BR": "Há um merge armado em {pr} que não pôde ser retirado enquanto o cartão espera a "
                 "linha principal ({why}): ele pode entrar antes de a nova revisão lê-lo. Retire-o "
                 "no repositório."},
    "review.pushed": {
        "en": "Somebody who is not the factory pushed onto this pull request after the review read "
              "it: {why}. The review above is out of date until a reading of what is there comes "
              "back. This commit is not read by itself, and no pass is used because of it.",
        "pt-BR": "Alguém que não é a fábrica enviou um commit para este pull request depois que a "
                 "revisão o leu: {why}. A revisão acima está desatualizada até que uma leitura do "
                 "que está lá volte. Este commit não é lido automaticamente, e nenhuma passada é "
                 "usada por causa dele."},
    "review.pushed.stale": {
        "en": "a commit that is not the factory's was pushed after the review read it ({why})",
        "pt-BR": "um commit que não é da fábrica foi enviado depois que a revisão o leu ({why})"},
    "main.order.dropped": {
        "en": "A Merge that was given while this card waited for the main line does not stand: the "
              "pull request is read once more after the wait, and the merge is asked of a person "
              "again if the factory does not make it.",
        "pt-BR": "Um Merge dado enquanto este cartão esperava a linha principal não vale mais: o "
                 "pull request é lido mais uma vez depois da espera, e o merge é pedido de novo a "
                 "uma pessoa se a fábrica não o fizer."},
    "main.green.card.alone": {
        "en": "The product's main line is green again, and with it in, something of this card's "
              "own fails: {tests}. The factory is on it.",
        "pt-BR": "A linha principal do produto voltou a passar e, com ela incorporada, falha algo "
                 "que é deste cartão: {tests}. A fábrica está tratando disso."},
    "main.green.asked": {
        "en": "bring the main line in, which is green again, and mend what this change fails on "
              "it: {tests}",
        "pt-BR": "trazer a linha principal, que voltou a passar, e consertar o que esta mudança "
                 "falha nela: {tests}"},
    "main.moved.card.conflict": {
        "en": "What went into the product's main line meanwhile changes the same lines as this "
              "card. The factory settles the two first; nobody has to do anything.",
        "pt-BR": "O que entrou na linha principal do produto entretanto mexe nas mesmas linhas "
                 "que este cartão. A fábrica acerta as duas coisas primeiro; ninguém precisa "
                 "fazer nada."},
    # ── a pass at the merge wrote after the review: nothing is armed until the head is read ──
    "job.pass-unread": {
        "en": "{base} moved while this card was built, and a builder pass changed the pull "
              "request {pr} after its review (it resolved a conflict, or repaired a check the "
              "new base turned red). The factory does not merge this card by itself: what the "
              "pass wrote was not reviewed. Read the pull request and merge it, or ask for a "
              "change.",
        "pt-BR": "{base} mudou enquanto este cartão era construído, e um passe do construtor "
                 "alterou o pull request {pr} depois da revisão (resolveu um conflito, ou "
                 "consertou uma verificação que a nova base deixou vermelha). A fábrica não faz "
                 "o merge deste cartão sozinha: o que o passe escreveu não foi revisto. Leia o "
                 "pull request e faça o merge, ou peça uma alteração."},
    "job.pass-unread.lead": {
        "en": "{base} moved while this card was built, and a builder pass changed the pull "
              "request {pr} after its review. The reviewer reads what it wrote. If that does "
              "not settle the merge, the Tech Lead looks at it before anybody is asked.",
        "pt-BR": "{base} mudou enquanto este cartão era construído, e um passe do construtor "
                 "alterou o pull request {pr} depois da revisão. O revisor lê o que ele escreveu. "
                 "Se isso não resolver o merge, o Tech Lead olha para ele antes de alguém ser "
                 "chamado."},
    # …and where a new review decides what the pass left, so nobody is asked anything yet
    "job.pass-read-next": {
        "en": "{base} moved while this card was built, and a builder pass changed the pull "
              "request {pr} after its review (it resolved a conflict, or repaired a check the "
              "new base turned red). Nothing is asked of you: a new automatic review reads what "
              "the pass wrote. If it approves it, that version goes in once its checks pass; if "
              "not, this card says why and the merge is yours.",
        "pt-BR": "{base} mudou enquanto este cartão era construído, e um passe do construtor "
                 "alterou o pull request {pr} depois da revisão (resolveu um conflito, ou "
                 "consertou uma verificação que a nova base deixou vermelha). Nada é pedido a "
                 "você: uma nova revisão automática lê o que o passe escreveu. Se o aprovar, essa "
                 "versão entra quando as verificações passarem; se não, este cartão diz por quê e "
                 "o merge é seu."},
    "job.pass-unread.tests-gone": {
        "en": "Tests the pass had to keep are no longer collected ({count}): {names}.",
        "pt-BR": "Testes que o passe tinha de manter já não são coletados ({count}): {names}."},
    "job.pass-unread.tests-uncounted": {
        "en": "The project's tests could not be counted after the pass, so nothing says whether "
              "it lost one.",
        "pt-BR": "Não foi possível contar os testes do projeto depois do passe, então nada diz se "
                 "ele perdeu algum."},
    # ── after a pass that pushed, or may have, the merge is a person's: said once a card ──
    "job.after-a-pass": {
        "en": "The factory does not merge the pull request {pr} by itself: {why}. What is on it "
              "now may not be what was reviewed. Read the pull request and merge it once its "
              "checks have passed, or ask for a change.",
        "pt-BR": "A fábrica não faz o merge do pull request {pr} sozinha: {why}. O que está nele "
                 "agora pode não ser o que foi revisto. Leia o pull request e faça o merge depois "
                 "de as verificações passarem, ou peça uma alteração."},
    # why, by what pushed or may have (`contracts.run.WHY_A_PERSON_MERGES`)
    "job.after-a-pass.because.repair": {
        "en": "the repair of a red check pushed to it after its review, or may have",
        "pt-BR": "o conserto de uma verificação vermelha enviou código para ele depois da "
                 "revisão, ou pode ter enviado"},
    "job.after-a-pass.because.asked": {
        "en": "a change asked for at its merge was pushed to it after its review, or may have been",
        "pt-BR": "uma alteração pedida no merge foi enviada para ele depois da revisão, ou pode "
                 "ter sido"},
    "job.after-a-pass.because.at-the-merge": {
        "en": "a builder pass changed it after its review, while it was brought up to date with "
              "the base",
        "pt-BR": "um passe do construtor alterou-o depois da revisão, ao atualizá-lo com a base"},
    "job.after-a-pass.because.already-open": {
        "en": "this job found it already open, so what was pushed to it since its review is not "
              "known (a merge already set on the forge still goes in once its checks pass)",
        "pt-BR": "este trabalho já o encontrou aberto, então não se sabe o que foi enviado para "
                 "ele desde a revisão (um merge já armado no repositório ainda entra quando as "
                 "verificações passarem)"},
    "job.after-a-pass.because.pushed-since": {
        "en": "something was pushed to it after {detail}, the commit that was to be merged",
        "pt-BR": "algo foi enviado para ele depois de {detail}, o commit que devia entrar"},
    "job.after-a-pass.because.waited": {
        "en": "it waited for the product's main line, and once that line was green its own checks "
              "failed with no pass left to mend them",
        "pt-BR": "ele esperou a linha principal do produto e, quando ela voltou a passar, as "
                 "verificações dele falharam sem sobrar nenhum passe para consertá-las"},
    "job.after-a-pass.because.after-the-wait": {
        "en": "the main line it waited for is green again, and the merge of what was read then is "
              "not one the factory makes by itself",
        "pt-BR": "a linha principal que ele esperava voltou a passar, e o merge do que foi lido "
                 "então não é um que a fábrica faça sozinha"},
    "job.after-a-pass.because.by-hand": {
        "en": "the Tech Lead mended it by hand after its review, or may have",
        "pt-BR": "o Tech Lead consertou-o à mão depois da revisão, ou pode ter consertado"},
    "job.after-a-pass.because.forge-refused": {
        "en": "the repository did not merge it each time the factory asked, and its last answer "
              "was: {detail}",
        "pt-BR": "o repositório não fez o merge nenhuma das vezes que a fábrica pediu, e a última "
                 "resposta foi: {detail}"},
    "job.after-a-pass.because.nothing-verifies": {
        "en": "its base requires no build any more, and this project only lets the factory merge "
              "what a required build has passed on",
        "pt-BR": "a base dele já não exige nenhuma verificação, e este projeto só deixa a fábrica "
                 "fazer o merge do que passou numa verificação obrigatória"},
    "job.after-a-pass.because.checks-unread": {
        "en": "its checks could not be read on the repository, so nothing says that they passed",
        "pt-BR": "não foi possível ler as verificações dele no repositório, então nada diz que "
                 "passaram"},
    "job.after-a-pass.because.settled": {
        "en": "the pass that was to settle what its review found not met pushed to it after that "
              "review, or may have",
        "pt-BR": "o passe que devia resolver o que a revisão encontrou não atendido enviou código "
                 "para ele depois dessa revisão, ou pode ter enviado"},
    "job.after-a-pass.because.read-again": {
        "en": "the factory corrected it after its review, and the new review leaves the merge to a "
              "person",
        "pt-BR": "a fábrica corrigiu-o depois da revisão, e a nova revisão deixa o merge para uma "
                 "pessoa"},
    "job.not-merged": {
        "en": "The factory did not merge the pull request {pr}: {why}. It does not try again by "
              "itself. Merge it once that is settled, or ask for a change; nothing else is "
              "waiting.",
        "pt-BR": "A fábrica não fez o merge do pull request {pr}: {why}. Não volta a tentar "
                 "sozinha. Faça o merge quando isso estiver resolvido, ou peça uma alteração; "
                 "nada mais está à espera."},
    # ── the gate of a project that takes the commit that was read (read-commit) ──
    "merge.waits": {
        "en": "waiting for the checks: the factory merges {commit} once they pass",
        "pt-BR": "à espera das verificações: a fábrica faz o merge de {commit} quando passarem"},
    "merge.waits.approved": {
        "en": "{who} approved the merge of {commit}; the factory lands it once the checks pass",
        "pt-BR": "{who} aprovou o merge de {commit}; a fábrica o completa quando as verificações "
                 "passarem"},
    "merge.taken": {
        "en": "the repository took the request to merge {commit}; it is not in yet",
        "pt-BR": "o repositório aceitou o pedido de merge de {commit}; ainda não entrou"},
    "merge.by-the-lead": {
        "en": "{pr} was merged by the Tech Lead at {commit}, through this job: the commit an "
              "independent review read, which the project's merge policy leaves to nobody",
        "pt-BR": "{pr} foi mesclado pelo Tech Lead em {commit}, por este trabalho: o commit que "
                 "uma revisão independente leu, e que a política de merge do projeto não deixa "
                 "para ninguém"},
    "merge.asks-again": {
        "en": "{commit} is not merged yet, and the factory asks again at its next look: {why}",
        "pt-BR": "o merge de {commit} ainda não foi feito, e a fábrica volta a pedir na próxima "
                 "verificação: {why}"},
    "merge.not-landed": {
        "en": "the repository took the request and the pull request stayed open",
        "pt-BR": "o repositório aceitou o pedido e o pull request continuou aberto"},
    "merge.no-commit": {
        "en": "the repository did not say which commit the pull request is at",
        "pt-BR": "o repositório não disse em que commit está o pull request"},
    "merge.not-read": {
        "en": "no independent review has read {commit}, the commit it is at",
        "pt-BR": "nenhuma revisão independente leu {commit}, o commit em que ele está"},
    "merge.moved": {
        "en": "it moved past {commit} while it was being merged",
        "pt-BR": "ele avançou para lá de {commit} enquanto o merge era feito"},
    "job.tech-lead-did-not-merge": {
        "en": "The Tech Lead asked for the merge of {pr} and it was not made: {why}. Nothing went "
              "in, and the merge is still yours to decide.",
        "pt-BR": "O Tech Lead pediu o merge de {pr} e ele não foi feito: {why}. Nada entrou, e o "
                 "merge continua a ser decisão sua."},
    # WHAT HOLDS A MERGE FOR A PERSON (`review/holds.py`): a clause each, after "the merge waits: "
    "merge.held.policy": {
        "en": "the project's merge policy leaves every merge to a person",
        "pt-BR": "a política de merge do projeto deixa todos os merges para uma pessoa"},
    "merge.held.checks": {
        "en": "the project's own checks did not all pass ({what})",
        "pt-BR": "nem todas as verificações do próprio projeto passaram ({what})"},
    "merge.held.checks-none": {
        "en": "none of the project's own checks ran on it",
        "pt-BR": "nenhuma das verificações do próprio projeto correu sobre ele"},
    "merge.held.rejected": {
        "en": "the independent review rejected the change",
        "pt-BR": "a revisão independente rejeitou a mudança"},
    "merge.held.not-met": {
        "en": "the independent review found {n} of its {total} criteria not met ({what})",
        "pt-BR": "a revisão independente encontrou {n} dos seus {total} critérios não atendidos "
                 "({what})"},
    "merge.held.by-hand": {
        "en": "{n} of its {total} criteria passed, and a person has to verify by hand: {what}",
        "pt-BR": "{n} dos seus {total} critérios passaram, e uma pessoa tem de verificar à mão: "
                 "{what}"},
    "merge.held.not-proven": {
        "en": "{n} of its {total} criteria have no proof that they work ({what})",
        "pt-BR": "{n} dos seus {total} critérios não têm prova de que funcionam ({what})"},
    "merge.held.not-verified": {
        "en": "{n} of its {total} criteria were checked by nothing that ran",
        "pt-BR": "{n} dos seus {total} critérios não foram verificados por nada que tenha "
                 "corrido"},
    "merge.held.not-verified.which": {
        "en": "{n} of its {total} criteria were checked by nothing that ran ({what})",
        "pt-BR": "{n} dos seus {total} critérios não foram verificados por nada que tenha "
                     "corrido ({what})"},
    "merge.undeferred.same": {
        "en": "criterion {criterion} was not deferred: the card named, #{card}, is this one",
        "pt-BR": "o critério {criterion} não foi adiado: o cartão indicado, #{card}, é este"},
    "merge.undeferred.closed": {
        "en": "criterion {criterion} was not deferred: card #{card} is closed",
        "pt-BR": "o critério {criterion} não foi adiado: o cartão #{card} está fechado"},
    "merge.undeferred.started": {
        "en": "criterion {criterion} was not deferred: work on card #{card} has already started, "
              "so it would not be verified there",
        "pt-BR": "o critério {criterion} não foi adiado: o trabalho no cartão #{card} já começou, "
                 "e lá ele não seria verificado"},
    "merge.undeferred.unknown": {
        "en": "criterion {criterion} was not deferred: the board does not say whether work on card "
              "#{card} has started",
        "pt-BR": "o critério {criterion} não foi adiado: o quadro não diz se o trabalho no cartão "
                 "#{card} já começou"},
    "merge.undeferred.missing": {
        "en": "criterion {criterion} was not deferred: card #{card} could not be found or read",
        "pt-BR": "o critério {criterion} não foi adiado: o cartão #{card} não foi encontrado ou "
                 "não pôde ser lido"},
    "merge.undeferred.unwritten": {
        "en": "criterion {criterion} was not deferred: it could not be written on card #{card} "
              "and recorded here",
        "pt-BR": "o critério {criterion} não foi adiado: não foi possível escrevê-lo no cartão "
                 "#{card} e registrá-lo aqui"},
    "job.deferred": {
        "en": "Criterion {criterion} is deferred to card #{card}, which builds what it needs; it "
              "was added to that card's acceptance criteria and that card verifies it.",
        "pt-BR": "O critério {criterion} foi adiado para o cartão #{card}, que constrói o que ele "
                 "precisa; entrou nos critérios de aceite desse cartão, que o verifica."},
    "merge.released": {
        "en": "{held}; to release it: {how}",
        "pt-BR": "{held}; para liberar: {how}"},
    "merge.released.read": {
        "en": "a person reads the change and merges it",
        "pt-BR": "uma pessoa lê a mudança e faz o merge"},
    "merge.released.checks": {
        "en": "the project's checks run and pass, or a person merges it",
        "pt-BR": "as verificações do projeto correm e passam, ou uma pessoa faz o merge"},
    "merge.released.change": {
        "en": "the change is corrected until the review finds it met, or a person merges it",
        "pt-BR": "a mudança é corrigida até a revisão a dar como atendida, ou uma pessoa faz "
                     "o merge"},
    "merge.released.by-hand": {
        "en": "a person verifies it and merges",
        "pt-BR": "uma pessoa verifica e faz o merge"},
    "merge.released.proof": {
        "en": "a check the project runs executes what is unproven, or a person merges it",
        "pt-BR": "uma verificação que o projeto corre executa o que falta provar, ou uma "
                     "pessoa faz o merge"},
    "merge.released.review": {
        "en": "a review of it finishes, or a person merges it",
        "pt-BR": "uma revisão dela termina, ou uma pessoa faz o merge"},
    "merge.released.give-back": {
        "en": "the change gives that back, or a person merges it",
        "pt-BR": "a mudança devolve o que tirou, ou uma pessoa faz o merge"},
    "merge.released.look": {
        "en": "a person looks at it running and merges",
        "pt-BR": "uma pessoa a vê a funcionar e faz o merge"},
    "merge.held.review-unread": {
        "en": "the independent review did not finish, so nobody has judged the change",
        "pt-BR": "a revisão independente não terminou, então ninguém julgou a mudança"},
    "merge.held.suppression": {
        "en": "it tells a check to ignore a real error ({what})",
        "pt-BR": "ela manda uma verificação ignorar um erro real ({what})"},
    "merge.held.suppression-unread": {
        "en": "it takes code out of a check ({what}) and no review has read why",
        "pt-BR": "ela tira código de uma verificação ({what}) e nenhuma revisão leu porquê"},
    "merge.held.loosened": {
        "en": "it loosens the project's own checks ({what})",
        "pt-BR": "ela afrouxa as verificações do próprio projeto ({what})"},
    "merge.held.risk": {
        "en": "it changes a part of the project marked high risk, or described by nobody ({what})",
        "pt-BR": "ela muda uma parte do projeto marcada como de alto risco, ou que ninguém "
                 "descreveu ({what})"},
    "merge.held.protected": {
        "en": "it changes a protected file ({what})",
        "pt-BR": "ela muda um arquivo protegido ({what})"},
    "merge.held.floor": {
        "en": "the list of protected files could not be read",
        "pt-BR": "a lista de arquivos protegidos não pôde ser lida"},
    "merge.held.diff": {
        "en": "which files it changes could not be read",
        "pt-BR": "não foi possível ler que arquivos ela muda"},
    "merge.held.tests": {
        "en": "fewer of the project's tests run with it than before it, or they could not be "
              "counted",
        "pt-BR": "com ela correm menos testes do projeto do que antes, ou não foi possível "
                 "contá-los"},
    "merge.held.class-unresolved": {
        "en": "the rules of the project's class ({what}) could not be read",
        "pt-BR": "as regras da classe do projeto ({what}) não puderam ser lidas"},
    "merge.held.class": {
        "en": "the project's class ({what}) sends a change of this risk to a person",
        "pt-BR": "a classe do projeto ({what}) manda uma mudança deste risco para uma pessoa"},
    "merge.held.knowledge": {
        "en": "the project's description does not cover what it changes ({what})",
        "pt-BR": "a descrição do projeto não cobre o que ela muda ({what})"},
    "merge.held.look": {
        "en": "a person has to see it running before it goes in",
        "pt-BR": "uma pessoa tem de a ver a funcionar antes de ela entrar"},
    "merge.held.decision-unsent": {
        "en": "what the factory read when it first decided is too long to be read again with the "
              "new review ({n} characters), so the factory does not decide it again",
        "pt-BR": "o que a fábrica leu quando decidiu pela primeira vez é longo demais para ser "
                 "lido de novo com a nova revisão ({n} caracteres), então a fábrica não decide "
                 "outra vez"},
    "merge.held.tests-uncounted": {
        "en": "the project's tests were not counted again after the last push to it",
        "pt-BR": "os testes do projeto não foram contados de novo depois do último envio para "
                 "ela"},
    "merge.held.knowledge-unread": {
        "en": "what the project's description covers was not read again after the last push to it",
        "pt-BR": "o que a descrição do projeto cobre não foi lido de novo depois do último envio "
                 "para ela"},
    "merge.held.policy-unread": {
        "en": "the project's merge policy could not be read",
        "pt-BR": "a política de merge do projeto não pôde ser lida"},
    "merge.by-hand.as-read": {
        "en": "The commit that went in, {went}, is the one the review read, and the checks ran on "
              "it too.",
        "pt-BR": "O commit que entrou, {went}, é o que a revisão leu, e as verificações também "
                 "rodaram nele."},
    "merge.by-hand.note": {
        "en": "{pr} was merged by hand on the forge by {who}, outside this job: the merge policy "
              "held it for a person, and nothing here merged it.",
        "pt-BR": "{pr} foi mesclado à mão no forge por {who}, fora deste job: a política de "
                 "merge o deixou para uma pessoa, e nada aqui o mesclou."},
    "merge.asked-at-the-gate": {
        "en": "{pr} was merged as {who} asked at this job's own gate.",
        "pt-BR": "{pr} foi mesclado como {who} pediu na etapa de merge deste job."},
    "merge.by-hand.nobody-named": {
        "en": "somebody it could not name",
        "pt-BR": "alguém que não pôde ser identificado"},
    "merge.ended-the-job.outside": {
        "en": "{pr} was merged by {who}, outside this job, so the job ended here: nothing is "
              "rebased, repaired or reviewed again on a pull request already merged, and its lane "
              "is free.",
        "pt-BR": "{pr} foi mesclado por {who}, fora deste job, então o job terminou aqui: nada é "
                 "rebaseado, reparado ou revisado de novo em um pull request já mesclado, e a "
                 "sua faixa está livre."},
    "merge.ended-the-job.while-it-waited": {
        "en": "{pr} was merged by {who} while the job waited, so the job ended here: nothing is "
              "rebased, repaired or reviewed again on a pull request already merged, and its lane "
              "is free.",
        "pt-BR": "{pr} foi mesclado por {who} enquanto o job esperava, então o job terminou aqui: "
                 "nada é rebaseado, reparado ou revisado de novo em um pull request já mesclado, "
                 "e a sua faixa está livre."},
    "merge.ended-the-job.nobody-named": {
        "en": "an account the forge does not name",
        "pt-BR": "uma conta que o forge não identifica"},
    "merge.by-hand.not-known": {"en": "not known", "pt-BR": "não sabido"},
    "merge.by-hand.as-read-checks-elsewhere": {
        "en": "The commit that went in, {went}, is the one the review read, but the checks ran on "
              "{ran}, not on it.",
        "pt-BR": "O commit que entrou, {went}, é o que a revisão leu, mas as verificações "
                 "rodaram em {ran}, e não nele."},
    "merge.by-hand.as-read-checks-unknown": {
        "en": "The commit that went in, {went}, is the one the review read; the commit the checks "
              "ran on is not known.",
        "pt-BR": "O commit que entrou, {went}, é o que a revisão leu; o commit em que as "
                 "verificações rodaram não é sabido."},
    "merge.by-hand.read-unknown": {
        "en": "The commit that went in is {went}; the commit the review read is not known (the "
              "checks ran on {ran}).",
        "pt-BR": "O commit que entrou é {went}; o commit que a revisão leu não é sabido (as "
                 "verificações rodaram em {ran})."},
    "merge.by-hand.not-as-read": {
        "en": "The commit that went in is {went}, and it is not the one the review read: the "
              "review read {read}, and the checks ran on {ran}.",
        "pt-BR": "O commit que entrou é {went}, e não é o que a revisão leu: a revisão leu "
                 "{read}, e as verificações rodaram em {ran}."},
    "merge.by-hand.unread": {
        "en": "The commit that went in is {went}; no review read it (the checks ran on {ran}).",
        "pt-BR": "O commit que entrou é {went}; nenhuma revisão o leu (as verificações rodaram "
                 "em {ran})."},
    "merge.another-commit": {
        "en": "#{issue}: {pr} was merged at {went}, and the commit that was to be merged is "
              "{named}. What went in was not what was read: read that difference now.",
        "pt-BR": "#{issue}: o merge de {pr} foi feito em {went}, e o commit que devia entrar é "
                 "{named}. O que entrou não é o que foi lido: leia essa diferença agora."},
    # …and what had been given to what was there before (`JobWorkflow._what_was_given_before`)
    "job.after-a-pass.taken-back.order": {
        "en": "The Merge that had been given no longer stands: it was given to what was there "
              "before. Give it again once you have read what is there now.",
        "pt-BR": "O merge que tinha sido dado já não vale: foi dado ao que estava lá antes. Dê-o "
                 "de novo depois de ler o que está lá agora."},
    "job.after-a-pass.taken-back.answer": {
        "en": "An answer that arrived while a pass was running was not applied: it was given to "
              "what was there before that pass. Look at what is there now and answer again.",
        "pt-BR": "Uma resposta que chegou enquanto um passe corria não foi aplicada: foi dada ao "
                 "que estava lá antes desse passe. Veja o que está lá agora e responda de novo."},
    # THE OPERATORS' LINE OF IT, WHICH THE PANEL CUTS SHORT (`CoordinatorWorkflow.say`):
    # what to do first, what no longer stands next, and a reason of its own, short, last. With the
    # card's reason in it the line ended in the middle of a word and lost what to do.
    "job.after-a-pass.notice": {
        "en": "#{issue}: read and merge {pr}: the factory will not.",
        "pt-BR": "#{issue}: leia e faça o merge de {pr}: a fábrica não o faz."},
    "job.after-a-pass.notice.taken-back": {
        "en": "The Merge or answer given before that no longer stands: give it again.",
        "pt-BR": "O merge ou a resposta dados antes já não valem: dê de novo."},
    "job.after-a-pass.notice.because.repair": {
        "en": "Why: a repair pushed to it, or may have.",
        "pt-BR": "Porquê: um conserto escreveu nele, ou pode ter escrito."},
    "job.after-a-pass.notice.because.asked": {
        "en": "Why: a change asked for was pushed to it, or may have been.",
        "pt-BR": "Porquê: uma alteração pedida foi enviada, ou pode ter sido."},
    "job.after-a-pass.notice.because.at-the-merge": {
        "en": "Why: a pass at the merge changed it.",
        "pt-BR": "Porquê: um passe no merge alterou-o."},
    "job.after-a-pass.notice.because.already-open": {
        "en": "Why: this job found it already open.",
        "pt-BR": "Porquê: este trabalho já o encontrou aberto."},
    "job.after-a-pass.notice.because.pushed-since": {
        "en": "Why: something was pushed to it since.",
        "pt-BR": "Porquê: algo foi enviado para ele desde então."},
    "job.after-a-pass.notice.because.waited": {
        "en": "Why: it waited for the main line, then failed on its own.",
        "pt-BR": "Porquê: esperou a linha principal e depois falhou sozinho."},
    "job.after-a-pass.notice.because.after-the-wait": {
        "en": "Why: it waited for main; the new review left it to you.",
        "pt-BR": "Porquê: esperou a principal; a nova revisão deixou com vocês."},
    "job.after-a-pass.notice.because.by-hand": {
        "en": "Why: the Tech Lead mended it by hand, or may have.",
        "pt-BR": "Porquê: o Tech Lead consertou-o à mão, ou pode ter consertado."},
    "job.after-a-pass.notice.because.forge-refused": {
        "en": "Why: the repository refused it; the card has its answer.",
        "pt-BR": "Porquê: o repositório recusou; a resposta está no cartão."},
    "job.after-a-pass.notice.because.nothing-verifies": {
        "en": "Why: its base requires no build any more.",
        "pt-BR": "Porquê: a base dele já não exige nenhuma verificação."},
    "job.after-a-pass.notice.because.checks-unread": {
        "en": "Why: its checks could not be read.",
        "pt-BR": "Porquê: não foi possível ler as verificações dele."},
    "job.after-a-pass.notice.because.settled": {
        "en": "Why: a pass on its review pushed to it, or may have.",
        "pt-BR": "Porquê: um passe da revisão escreveu nele, ou pode ter escrito."},
    "job.after-a-pass.notice.because.read-again": {
        "en": "Why: corrected, and the new review left it to a person.",
        "pt-BR": "Porquê: corrigido, e a nova revisão deixou-o com vocês."},
    # ── a change the factory corrected, read again by a new review that decides ──
    "job.corrected.merges": {
        "en": "The factory had corrected this change, so a new automatic review read the version "
              "it left ({commit}), and approved it. The factory merges that version once its "
              "checks pass; nothing is asked of you. Anything pushed after it does not go in on "
              "this review.",
        "pt-BR": "A fábrica tinha corrigido esta mudança, então uma nova revisão automática leu a "
                 "versão que ficou ({commit}) e aprovou-a. A fábrica faz o merge dessa versão "
                 "quando as verificações passarem; nada é pedido a você. O que for enviado depois "
                 "dela não entra com esta revisão."},
    "job.corrected.yours": {
        "en": "The factory had corrected this change, so a new automatic review read the version "
              "it left ({commit}). The merge is yours, because {why}. Read it and merge it once "
              "its checks have passed, or ask for a change.",
        "pt-BR": "A fábrica tinha corrigido esta mudança, então uma nova revisão automática leu a "
                 "versão que ficou ({commit}). O merge é seu, porque {why}. Leia-a e faça o merge "
                 "depois de as verificações passarem, ou peça uma alteração."},
    "job.corrected.lead": {
        "en": "The factory had corrected this change, so a new automatic review read the version "
              "it left ({commit}). It does not go in by itself, because {why}. The Tech Lead "
              "looks at it next, before anybody is asked.",
        "pt-BR": "A fábrica tinha corrigido esta mudança, então uma nova revisão automática leu a "
                 "versão que ficou ({commit}). Ela não entra sozinha, porque {why}. O Tech Lead "
                 "olha agora para ela, antes de alguém ser chamado."},
    "job.corrected.sent-back": {
        "en": "Part of what this card asks for is still not met, so the Tech Lead sends the change "
              "back to the builder with what this review found. Nothing is asked of you yet.",
        "pt-BR": "Parte do que este cartão pede ainda não está atendida, então o Tech Lead manda a "
                 "mudança de volta ao construtor com o que esta revisão encontrou. Nada é pedido a "
                 "você por agora."},
    "gate.corrected.reading": {
        "en": "the factory corrected this change, and a new automatic review is reading it: if it "
              "approves it, it goes in by itself once its checks pass; if not, the merge is yours",
        "pt-BR": "a fábrica corrigiu esta mudança, e uma nova revisão automática está lendo a "
                 "versão corrigida: se aprovar, ela entra sozinha quando as verificações "
                 "passarem; se não, o merge é seu"},
    "gate.corrected.reading.lead": {
        "en": "the factory corrected this change, and a new automatic review is reading it: if it "
              "approves it, it goes in by itself once its checks pass; if not, the Tech Lead "
              "looks at it before anybody is asked",
        "pt-BR": "a fábrica corrigiu esta mudança, e uma nova revisão automática está lendo a "
                 "versão corrigida: se aprovar, ela entra sozinha quando as verificações "
                 "passarem; se não, o Tech Lead olha para ela antes de alguém ser chamado"},
    "gate.corrected.limit": {
        "en": "the factory corrected this change, and the usage limit stopped the new review of "
              "it: it is made again at {at} UTC, and you may decide before that",
        "pt-BR": "a fábrica corrigiu esta mudança, e o limite de uso parou a nova revisão dela: é "
                 "feita de novo às {at} UTC, e você pode decidir antes disso"},
    "gate.corrected.yours": {
        "en": "the factory corrected this change, and the new review leaves the merge to you, "
              "because {why}",
        "pt-BR": "a fábrica corrigiu esta mudança, e a nova revisão deixa o merge com você, porque "
                 "{why}"},
    "gate.corrected.lead": {
        "en": "the factory corrected this change, and the new review did not let it in, because "
              "{why}: the Tech Lead looks at it before anybody is asked",
        "pt-BR": "a fábrica corrigiu esta mudança, e a nova revisão não a deixou entrar, porque "
                 "{why}: o Tech Lead olha para ela antes de alguém ser chamado"},
    # why a new review leaves a corrected change to a person (`review/left.py`): clauses after
    # "because", each followed by what it names between brackets
    "left.more": {"en": ", and {n} more", "pt-BR": ", e mais {n}"},
    "left.pass-tests": {
        "en": "the correction changed or removed lines of tests that were already there",
        "pt-BR": "a correção mudou ou tirou linhas de testes que já existiam"},
    "left.pass-switched-off": {
        "en": "the correction switched off a test that was there",
        "pt-BR": "a correção desligou um teste que já existia"},
    "left.pass-tests-gone": {
        "en": "tests that ran before the correction do not run any more",
        "pt-BR": "testes que rodavam antes da correção já não rodam"},
    "left.pass-checks": {
        "en": "the correction loosened the project's own checks",
        "pt-BR": "a correção afrouxou as verificações do próprio projeto"},
    "left.pass-suppression": {
        "en": "the correction told a check to ignore something",
        "pt-BR": "a correção mandou uma verificação ignorar alguma coisa"},
    "left.pass-protected": {
        "en": "the correction touched a protected file",
        "pt-BR": "a correção mexeu num arquivo protegido"},
    "left.pass-unread": {
        "en": "what the correction changed could not be compared with what was reviewed before it",
        "pt-BR": "não foi possível comparar o que a correção mudou com o que tinha sido revisto "
                 "antes dela"},
    "left.not-approved": {
        "en": "the new review did not approve it", "pt-BR": "a nova revisão não a aprovou"},
    "left.review-unread": {
        "en": "the new review came to no verdict",
        "pt-BR": "a nova revisão não chegou a um veredito"},
    "left.commit": {
        "en": "it is not known which version the new review read",
        "pt-BR": "não se sabe que versão a nova revisão leu"},
    "left.part": {
        "en": "the new review did not look at everything the first one did",
        "pt-BR": "a nova revisão não olhou para tudo o que a primeira olhou"},
    "left.documents": {
        "en": "the card also delivers a document, which the new review was not given",
        "pt-BR": "o cartão também entrega um documento, que a nova revisão não recebeu"},
    "left.no-setup": {
        "en": "the project could not be prepared to run its checks again",
        "pt-BR": "não foi possível preparar o projeto para rodar as verificações de novo"},
    "left.tests-uncounted": {
        "en": "the project's tests could not be counted again",
        "pt-BR": "não foi possível contar de novo os testes do projeto"},
    "left.class-unresolved": {
        "en": "the rules of the project's class could not be read",
        "pt-BR": "não foi possível ler as regras da classe do projeto"},
    "left.scope": {
        "en": "it grew past the size this project allows for one change",
        "pt-BR": "cresceu além do tamanho que este projeto permite para uma mudança"},
    "left.policy": {
        "en": "this project leaves every merge to a person",
        "pt-BR": "este projeto deixa todos os merges para uma pessoa"},
    "left.checks": {
        "en": "the project's own checks did not all pass on it",
        "pt-BR": "nem todas as verificações do próprio projeto passaram nela"},
    "left.not-met": {
        "en": "the new review found a criterion of the card not met",
        "pt-BR": "a nova revisão encontrou um critério do cartão não atendido"},
    "left.by-hand": {
        "en": "a person verifies a criterion of the card by hand",
        "pt-BR": "uma pessoa verifica à mão um critério do cartão"},
    "left.not-proven": {
        "en": "nothing that ran proves a criterion of the card",
        "pt-BR": "nada do que rodou prova um critério do cartão"},
    "left.suppression": {
        "en": "it tells a check to ignore something",
        "pt-BR": "ela manda uma verificação ignorar alguma coisa"},
    "left.loosened": {
        "en": "it loosens the project's own checks",
        "pt-BR": "ela afrouxa as verificações do próprio projeto"},
    "left.risk": {
        "en": "it changes a part of the project marked high risk, or described by nobody",
        "pt-BR": "ela muda uma parte do projeto marcada como de alto risco, ou que ninguém "
                 "descreveu"},
    "left.protected": {
        "en": "it changes a protected file", "pt-BR": "ela muda um arquivo protegido"},
    "left.unread": {
        "en": "which files it changes, or which are protected, could not be read",
        "pt-BR": "não foi possível ler que arquivos ela muda, ou quais são protegidos"},
    "left.knowledge": {
        "en": "the project's description does not cover what it changes",
        "pt-BR": "a descrição do projeto não cobre o que ela muda"},
    "left.look": {
        "en": "a person has to see it running before it goes in",
        "pt-BR": "uma pessoa tem de ver a mudança funcionando antes de ela entrar"},
    "left.rules": {
        "en": "the project's own rules send a change like this to a person",
        "pt-BR": "as regras do próprio projeto mandam uma mudança destas para uma pessoa"},
    # whose merge it is, when the reading's comment is where the card first hears it
    "job.re-reviewed.yours": {
        "en": "The merge is yours: the factory does not merge this card by itself, because {why}.",
        "pt-BR": "O merge é seu: a fábrica não faz o merge deste cartão sozinha, porque {why}."},
    "job.re-reviewed.after-a-pass": {
        "en": "This reading is of the diff as it stands only. It did not count the project's "
              "tests again, did not check that the tests the criteria name are collected, and "
              "after a repair of a red check the project's own checks were not run again here: "
              "the pull request's checks are the ones to look at.",
        "pt-BR": "Esta leitura é só do diff como está. Não contou de novo os testes do projeto, "
                 "não verificou se os testes que os critérios nomeiam são coletados e, depois do "
                 "conserto de uma verificação vermelha, as verificações do projeto não foram "
                 "executadas de novo aqui: as do pull request são as que valem."},
    "job.adjust-not-pushed": {
        "en": "The change asked for on {pr} was not pushed: {why} It did not count as one of the "
              "passes; ask for it again once that is settled.",
        "pt-BR": "A alteração pedida em {pr} não foi enviada: {why} Não contou como um dos "
                 "passes; peça de novo quando isso estiver resolvido."},
    # ── a pass the usage limit stopped, on a pull request whose merge is in the way ──
    "job.pause.merge-in-the-way": {
        "en": "Nothing was pushed: {why} What the pass had written so far is not kept; the next "
              "pass starts from the pull request as it is.",
        "pt-BR": "Nada foi enviado: {why} O que o passe tinha escrito até aqui não é guardado; o "
                 "próximo passe começa do pull request como ele está."},
    # ── the merge gate's note while the checks run again after a red one ──
    "wait.pass-over": {
        "en": "repair pass {attempt} is over — waiting for the checks to run again",
        "pt-BR": "a passada de reparo {attempt} terminou — esperando as verificações rodarem de "
                 "novo"},
    "wait.no-pass": {
        "en": "no repair pass was made — waiting for the checks",
        "pt-BR": "nenhuma passada de reparo foi feita — esperando as verificações"},
    # ── what a re-review a person asked for came to (K8 of the call of 2026-12-11) ──
    "job.re-reviewed": {"en": "The pull request {pr} was read again:{review}",
                        "pt-BR": "O pull request {pr} foi lido de novo:{review}"},
    "job.re-reviewed.merges": {
        "en": "With this reading the project's merge policy merges it.",
        "pt-BR": "Com esta leitura, a política de merge do projeto faz o merge."},
    "job.decided-again": {
        "en": "What the merge of {pr} was decided on has changed, so it was decided again: the "
              "project's merge policy merges it.",
        "pt-BR": "O que decidiu o merge de {pr} mudou, por isso foi decidido de novo: a política "
                 "de merge do projeto faz o merge."},
    "job.re-reviewed.lead-next": {
        "en": "The Tech Lead looks at the merge next, before anybody is asked.",
        "pt-BR": "O Tech Lead olha agora para o merge, antes de alguém ser chamado."},
    "job.re-reviewed.holds": {
        "en": "With this reading the merge is still a person's to decide.",
        "pt-BR": "Com esta leitura, o merge continua a ser decidido por uma pessoa."},
    "job.re-review.unread": {
        "en": "The pull request {pr} could not be read again: {why}.",
        "pt-BR": "O pull request {pr} não pôde ser lido de novo: {why}."},
    "job.re-review.unread.stands": {
        "en": "The verdict that stands is the one before.",
        "pt-BR": "O veredito que vale é o anterior."},
    "job.merged": {"en": "{ticket} merged: {pr}", "pt-BR": "{ticket} mergeado: {pr}"},
    # ── what landed on the forge before a person's stop reached the job (#44, review of #453) ──
    #
    # THE ONLY SENTENCES A STOPPED JOB STILL SAYS. A pull request opened, or a merge made, while
    # the stop was arriving cannot be taken back, and the card the stop put in the backlog says
    # nothing about it — so the job says what landed and what a person does about it, then stops.
    "job.stopped.landed.opened": {
        "en": "The pull request {pr} was opened before the stop reached this job: {review}, and "
              "{reviewers}. Nothing more was done on it after the stop. Close it if the work "
              "should not go on; otherwise it stays open for a person to take up.",
        "pt-BR": "O pull request {pr} foi aberto antes de a parada chegar a este job: {review}, e "
                 "{reviewers}. Nada mais foi feito nele depois da parada. Feche-o se o trabalho "
                 "não deve seguir; senão ele fica aberto para alguém assumir."},
    # what else reached it before the stop, read from what the job recorded (review of #453)
    "job.stopped.landed.reviewed": {"en": "the review was posted on it",
                                    "pt-BR": "a revisão foi publicada nele"},
    "job.stopped.landed.not-reviewed": {"en": "no review was posted",
                                        "pt-BR": "nenhuma revisão foi publicada"},
    "job.stopped.landed.asked": {"en": "its reviewers were asked",
                                 "pt-BR": "os revisores foram chamados"},
    "job.stopped.landed.not-asked": {"en": "no reviewers were asked",
                                     "pt-BR": "ninguém foi chamado para revisar"},
    "job.stopped.landed.armed": {
        "en": "Auto-merge was armed on the pull request {pr} before the stop reached this job, so "
              "it still merges into {base} when its checks pass. Turn auto-merge off or close the "
              "pull request if the work should not land.",
        "pt-BR": "O auto-merge foi armado no pull request {pr} antes de a parada chegar a este "
                 "job, então ele ainda entra em {base} quando as verificações passarem. Desligue o "
                 "auto-merge ou feche o pull request se o trabalho não deve entrar."},
    "job.stopped.landed.merged": {
        "en": "The pull request {pr} was merged into {base} before the stop reached this job, so "
              "the code is on {base}. Move this card to Done by hand so it is not picked up "
              "again.",
        "pt-BR": "O pull request {pr} foi mergeado em {base} antes de a parada chegar a este job, "
                 "então o código está em {base}. Mova este cartão para Done à mão para que ele não "
                 "seja pego de novo."},
    # ── a repair pass the engine ended at its time limit, and what became of its work (#452) ─────
    "job.repair-timed-out.pushed": {
        "en": "The repair pass ran past its time limit and was ended. What it wrote is on the pull "
              "request's branch `{branch}`. No gate and no review has read it, so its automatic "
              "merge was withdrawn.",
        "pt-BR": "A passada de reparo passou do limite de tempo e foi encerrada. O que ela "
                 "escreveu está no branch do pull request, `{branch}`. Nenhum gate e nenhuma "
                 "revisão leu isso, então o merge automático foi retirado."},
    "job.repair-timed-out.not-kept": {
        "en": "The repair pass ran past its time limit and was ended. {where}",
        "pt-BR": "A passada de reparo passou do limite de tempo e foi encerrada. {where}"},
    "job.repair-timed-out.asked": {
        "en": "The repair pass ran past its time limit and was ended. Nothing was pushed, because "
              "the project's gates did not run on what it wrote. The pull request is as it was.",
        "pt-BR": "A passada de reparo passou do limite de tempo e foi encerrada. Nada foi "
                 "enviado, porque os gates do projeto não rodaram sobre o que ela escreveu. O "
                 "pull request está como estava."},
    "job.repair-timed-out.armed": {
        "en": "The repair pass ran past its time limit and was ended. Nothing was pushed, because "
              "the pull request's automatic merge could not be withdrawn, and no gate and no "
              "review has read what it wrote. The pull request is as it was.",
        "pt-BR": "A passada de reparo passou do limite de tempo e foi encerrada. Nada foi "
                 "enviado, porque o merge automático do pull request não pôde ser retirado, e "
                 "nenhum gate e nenhuma revisão leu o que ela escreveu. O pull request está como "
                 "estava."},
    "job.repair-timed-out.local": {
        "en": " Its work is committed on the local branch `{branch}` in the repository at "
              "`{kept}` on this worker; push it to the forge by hand before resuming, because a "
              "Resume starts from the forge's branch and deletes that local branch.",
        "pt-BR": " O trabalho dela está no branch local `{branch}`, no repositório em `{kept}` "
                 "deste worker; envie-o ao forge à mão antes de retomar, porque o Resume começa "
                 "pelo branch do forge e apaga esse branch local."},
    "job.repair-timed-out.lost": {
        "en": " Its work was discarded with the workspace when the job ended, so nothing of it is "
              "kept.",
        "pt-BR": " O trabalho dela foi descartado com o workspace quando o job terminou, então "
                 "nada dele foi guardado."},
    # ── the pull request's OWN review section, when a pass has rewritten the code under it ──────
    #
    # THE SAME FACT THE GATE SHOWS, ON THE OTHER SURFACE (#187). `review.verdict.headline` says
    # "Review out of date" on the card; the pull request said nothing at all, and the pull request
    # is where a reviewer naturally goes and the only place a collaborator without the panel token
    # can look. The vocabulary is pinned to the panel's by a guard, so the two cannot drift into
    # two answers about one pull request — which is #164, in a second surface.
    "pr.review.out-of-date": {
        "en": "> **Review out of date** — a pass rewrote this pull request after the reviewer "
              "read it, and nothing re-ran the reviewer. What follows judged the diff BEFORE "
              "that; it is not evidence about what is on this pull request now.",
        "pt-BR": "> **Revisão desatualizada** — uma passada reescreveu este pull request depois "
                 "que o revisor o leu, e nada rodou o revisor de novo. O que vem abaixo julgou o "
                 "diff ANTES disso; não é evidência sobre o que está neste pull request agora."},
    #: The stamp on every clause after the caveat, because a reader applies a warning to the
    #: clause it was standing next to and not to the six below it (#154).
    "pr.review.was": {"en": "was: ", "pt-BR": "antes: "},
    "job.e2e-passed": {"en": "e2e passed — {url}", "pt-BR": "o e2e passou — {url}"},
    "job.assumption": {
        "en": "planner assumption (auto — review it in the PR): {note}",
        "pt-BR": "premissa do planner (automática — confira no PR): {note}"},
    "job.paused-rate": {
        "en": "⏸ paused: the agent's usage limit was reached{until}. Will resume automatically.",
        "pt-BR": "⏸ pausado: o limite de uso do agente foi atingido{until}. Retoma sozinho."},
    "job.paused-rate.until": {"en": " — resumes after {retry_at}",
                              "pt-BR": " — retoma depois de {retry_at}"},
    "job.harness-stuck": {
        "en": "the agent seems stuck: {note}",
        "pt-BR": "o agente parece travado: {note}",
        "pt-PT": "o agente parece encravado: {note}"},
    "job.auth-failed": {
        "en": "⛔ on hold: the coding agent could not authenticate — fix its token.",
        "pt-BR": "⛔ em espera: o agente de código não conseguiu autenticar — corrija o token."},
    # ── the pre-flight, on the client's own ticket ───────────────────────────────────────────────
    "preflight.unsized": {
        "en": "⚠️ the pre-flight did **not** run ({why}) — this card is NOT started: nothing "
              "verified it can be built as written. It is checked again at the next pickup; if the "
              "check still cannot run, it starts without it and the operators are told (see the "
              "worker logs).",
        "pt-BR": "⚠️ o pré-voo **não** rodou ({why}) — este cartão NÃO é iniciado: nada verificou "
                 "que ele pode ser construído como está escrito. Ele é verificado de novo na "
                 "próxima coleta; se a verificação continuar sem rodar, ele começa sem ela e quem "
                 "opera a fábrica é avisado (veja os logs do worker)."},
    "preflight.unwritten": {
        "en": "⚠️ this card is NOT started: the factory could not write its proof plan on the "
              "card ({why}). Nothing was built. Whoever can edit the card can remove the cause — "
              "a field the board requires, or text between two "
              "`---` lines the factory cannot read. The factory tries again by itself at each of "
              "the next pickups and, after the third failed try, once an hour; it starts the card "
              "as soon as the plan can be written, and the operators are told at the third "
              "failed try.",
        "pt-BR": "⚠️ este cartão NÃO é iniciado: a fábrica não conseguiu escrever o plano de "
                 "provas no cartão ({why}). Nada foi construído. Quem pode editar o cartão pode "
                 "remover a causa — um campo que o quadro "
                 "exige, ou texto entre duas linhas `---` que a fábrica não consegue ler. A "
                 "fábrica tenta de novo sozinha a cada uma das próximas coletas e, depois da "
                 "terceira tentativa que falhar, uma vez por hora; inicia o cartão assim que o "
                 "plano puder ser escrito, e quem opera a fábrica é avisado na terceira "
                 "tentativa que falhar."},
    "preflight.unwritten-account": {
        "en": "⚠️ this card is NOT started: the factory's own account could not write its proof "
              "plan on the card ({why}). Nothing was built, and there is nothing for you to fix "
              "on the card: the people who run the factory are told at the third failed try, and "
              "the factory tries again by itself at each of the next pickups and, after the "
              "third failed try, once an hour, starting the card as soon as the plan can be "
              "written.",
        "pt-BR": "⚠️ este cartão NÃO é iniciado: a conta da própria fábrica não conseguiu "
                 "escrever o plano de provas no cartão ({why}). Nada foi construído, e não há "
                 "nada para você corrigir no cartão: quem opera a fábrica é avisado na terceira "
                 "tentativa que falhar, e a fábrica tenta de novo sozinha a cada uma das próximas "
                 "coletas e, depois da terceira que falhar, uma vez por hora, e inicia o cartão "
                 "assim que o plano puder ser escrito."},
    "preflight.unwritten-gone": {
        "en": "✅ the proof plan of this card could be written now: it is no longer held, and it "
              "starts as the queue allows.",
        "pt-BR": "✅ o plano de provas deste cartão pôde ser escrito agora: ele não está mais "
                 "retido e começa conforme a fila permitir."},
    "preflight.unclear": {
        "en": "Pre-flight: can't size this ticket — please clarify:\n{questions}",
        "pt-BR": "Pré-voo: não consigo dimensionar este ticket — esclareçam, por favor:"
                 "\n{questions}"},
    "preflight.not-ready": {
        "en": "Not started: {why}\n\nNothing was built, and the next card in the queue goes on. "
              "Once this is fixed on the card, move it to TO-DO again.",
        "pt-BR": "Não iniciado: {why}\n\nNada foi construído, e o próximo cartão da fila segue. "
                 "Depois de corrigir isto no cartão, volte a movê-lo para TO-DO."},
    "preflight.resize-unjudged": {
        "en": "Pre-flight: this card was sized again against the project's size rule and the sizer "
              "gave no verdict on it, so it goes to code as it is.",
        "pt-BR": "Pré-voo: este cartão foi dimensionado de novo contra a regra de tamanho do "
                 "projeto e o dimensionador não deu veredito, então segue para o código como "
                 "está."},
    "preflight.no-questions": {
        "en": "- (no questions emitted)", "pt-BR": "- (nenhuma pergunta foi emitida)"},
    # ── the plan asks before it spends (issue #33, decision 2) ──────────────────────────────
    #
    # The MARKER and the MENTION are parameters, never values here: the marker is what the answer
    # sweep compares against, and this file's rule is that nothing in it is ever compared.
    "gather.established": {
        "en": "Before starting, established from the code and the product's context:\n{facts}",
        "pt-BR": "Antes de começar, ficou estabelecido a partir do código e do contexto do "
                 "produto:\n{facts}"},
    "gather.asked": {
        "en": "{marker}\n{mention} — to move on I need to know:\n{questions}\n\nAnswer here, "
              "on the card. I will record the answer in the product's context and pick the card "
              "up again; nothing is being built until then.",
        "pt-BR": "{marker}\n{mention} — para avançar preciso saber:\n{questions}\n\nResponda "
                 "aqui, no cartão. Registro a resposta no contexto do produto e volto a pegar o "
                 "cartão; nada está sendo construído até lá."},
    "gather.refinement": {
        "en": "Before this card can be built, what it changes must be known: {questions}",
        "pt-BR": "Antes de este cartão poder ser construído, é preciso saber o que ele muda: "
                 "{questions}"},
    "gather.question": {
        "en": "What is `{path}` for, and which business rules govern a change to it? Nothing in "
              "the published knowledge describes it, and the code alone did not settle it.",
        "pt-BR": "Para que serve `{path}`, e que regras de negócio regem uma alteração nele? "
                 "Nada no conhecimento publicado o descreve, e o código sozinho não o resolveu."},
    "gather.unaddressed": {
        "en": "Before starting, the code and the product's context did not settle:\n{questions}"
              "\n\nThe card names nobody this tracker can notify, so the work proceeds; whoever "
              "knows, answer here and I will record it.",
        "pt-BR": "Antes de começar, o código e o contexto do produto não resolveram:\n{questions}"
                 "\n\nO cartão não nomeia ninguém que este tracker consiga notificar, por isso o "
                 "trabalho avança; quem souber, responda aqui e eu registro."},
    "gather.not-parked": {
        "en": "I could not move this card to Needs Tech Intervention on this tracker (no state "
              "is mapped for it), so I am not waiting on the question above — the work "
              "proceeds. Map the state in the project's tracker options for the factory to wait "
              "next time.",
        "pt-BR": "Não consegui mover este cartão para Needs Tech Intervention neste tracker "
                 "(nenhum estado está mapeado), por isso não fico esperando a resposta à "
                 "pergunta acima — o trabalho avança. Mapeie o estado nas opções do tracker do "
                 "projeto para a fábrica esperar da próxima vez."},
    "gather.answered": {
        "en": "Thank you, {who} — recorded in the product's context ({where}); picking the card "
              "up again.",
        "pt-BR": "Obrigada, {who} — registrado no contexto do produto ({where}); volto a pegar "
                 "o cartão."},
    "gather.on-card-only": {
        "en": "Thank you, {who} — the answer stays on this card only ({why}); picking the card "
              "up again.",
        "pt-BR": "Obrigada, {who} — a resposta fica só neste cartão ({why}); volto a pegar o "
                 "cartão."},
    "gather.chase": {
        "en": "{mention} — still waiting on the question above; the card stays with you until "
              "it is answered.",
        "pt-BR": "{mention} — continuo esperando a resposta à pergunta acima; o cartão fica "
                 "com você até ela ser respondida."},
    # ── the Tech Lead asks the product role first, and the person only what the record cannot
    # settle (ADR-0048 as amended, flow v2 S4). The CONTRADICTION token is the protocol's, never
    # translated: the code reads it back from the role's answer.
    "ask.material-question": {
        "en": "What does {what} say? The card depends on it, and whoever builds the card can only "
              "open the code repository, not that material.",
        "pt-BR": "O que diz {what}? O cartão depende disso, e quem constrói o cartão só consegue "
                 "abrir o repositório do código, não esse material."},
    "ask.po-instruction": {
        "en": "Answer ONLY from the product's record (decisions taken, glossary, requirement "
              "criteria, documents). Quote the exact passage between double quotes and say where "
              "it is. If the record says two different things, start the answer with "
              "{contradiction} and quote both. If the record does not say, say that and nothing "
              "else.",
        "pt-BR": "Responda SOMENTE a partir do registro do produto (decisões tomadas, glossário, "
                 "critérios dos requisitos, documentos). Cite o trecho exato entre aspas duplas e "
                 "diga onde ele está. Se o registro diz duas coisas diferentes, comece a resposta "
                 "com {contradiction} e cite as duas. Se o registro não diz, diga isso e mais "
                 "nada."},
    "ask.where.decision": {
        "en": "decision recorded on {ref}", "pt-BR": "decisão registrada em {ref}"},
    "ask.where.glossary": {
        "en": "glossary term {ref}", "pt-BR": "termo do glossário {ref}"},
    "ask.where.criterion": {
        "en": "criterion of {ref}", "pt-BR": "critério de {ref}"},
    "ask.where.document": {
        "en": "document {ref}", "pt-BR": "documento {ref}"},
    "ask.card-heading.record": {
        "en": "What the product's record says", "pt-BR": "O que o registro do produto diz"},
    "ask.card-heading.person": {
        "en": "What {who} answered", "pt-BR": "O que {who} respondeu"},
    "ask.card-qa": {
        "en": "Q: {question} — A: {answer}", "pt-BR": "P: {question} — R: {answer}"},
    "ask.answered-by-record": {
        "en": "Before starting, the product's record settled this:\n{facts}\n\nThe card now "
              "carries it, and goes back to TO-DO.",
        "pt-BR": "Antes de começar, o registro do produto resolveu isto:\n{facts}\n\nO cartão "
                 "agora traz isso e volta para TO-DO."},
    "ask.asked": {
        "en": "{marker}\n{mention} — before this card can start I looked in the product's "
              "record and it does not settle:\n{questions}\n\nAnswer here, on the card. I will "
              "write your answer on the card and in the product's record, and put the card back "
              "in the queue; nothing is being built until then.",
        "pt-BR": "{marker}\n{mention} — antes de começar este cartão, procurei no registro do "
                 "produto e ele não resolve:\n{questions}\n\nResponda aqui, no cartão. Escrevo "
                 "a sua resposta no cartão e no registro do produto e devolvo o cartão à fila; "
                 "nenhuma construção começa até lá."},
    "ask.contradiction": {
        "en": "The record says two different things about this: {quotes}. Which one holds?",
        "pt-BR": "O registro diz duas coisas diferentes sobre isto: {quotes}. Qual vale?"},
    "ask.unaddressed": {
        "en": "Before starting, the product's record did not settle:\n{questions}\n\nThe card "
              "names nobody this tracker can notify; whoever knows, answer here and I will "
              "record it.",
        "pt-BR": "Antes de começar, o registro do produto não resolveu:\n{questions}\n\nO "
                 "cartão não nomeia ninguém que este tracker consiga notificar; quem souber, "
                 "responda aqui no cartão que eu anoto."},
    "ask.park-question": {
        "en": "The work on this card stopped because: {note} What should be done?",
        "pt-BR": "O trabalho neste cartão parou porque: {note} O que deve ser feito?"},
    "ask.asked-gate": {
        "en": "{marker}\n{mention} — before this card can be queued I looked in the product's "
              "record and it does not settle:\n{questions}\n\nAnswer in the conversation, in "
              "Needs Business Review in the product area. I will write your answer on the card and "
              "in the product's record. Your answer does not queue the card: ask me to queue it "
              "once it is ready.",
        "pt-BR": "{marker}\n{mention} — antes deste cartão entrar na fila, procurei no registro "
                 "do produto e ele não resolve:\n{questions}\n\nResponda na conversa, em "
                 "Needs Business Review, na área do produto. Escrevo a sua resposta no cartão e no "
                 "registro do produto. A sua resposta não coloca o cartão na fila: peça-me que o "
                 "coloque quando estiver pronto."},
    "ask.asked-merge": {
        "en": "{marker}\n{mention} — the change of this card waits for your decision on its merge, "
              "and there is one thing only you can say first:\n{questions}\n\nAnswer in the "
              "conversation, in Needs Business Review in the product area. I will write your "
              "answer on the card and in the product's record. Nothing is merged by your answer: "
              "the merge stays yours.",
        "pt-BR": "{marker}\n{mention} — a mudança deste cartão espera a sua decisão sobre o "
                 "merge, e há uma coisa que só você pode dizer antes:\n{questions}\n\nResponda na "
                 "conversa, em Needs Business Review, na área do produto. Escrevo a sua resposta "
                 "no cartão e no registro do produto. A sua resposta não faz merge de nada: o "
                 "merge continua a ser seu."},
    "ask.nothing-asked": {
        "en": "asked the product's record first: {answered} settled, {asked} put to the requester",
        "pt-BR": "perguntei antes ao registro do produto: {answered} resolvida(s), {asked} para o "
                 "solicitante"},
    # ── what the Tech Lead answers the product owner who asks what to queue and in which order
    # (#1032). The person asks; the Tech Lead decides and answers in place.
    "board.queued": {
        "en": "Queued. {card} is ready: everything it must do has a check that proves it. It is "
              "number {n} in the queue.",
        "pt-BR": "Na fila. {card} está pronto: tudo o que ele precisa fazer tem uma verificação "
                 "que prova. Ele é o número {n} da fila."},
    # MOVED, AND THE QUEUE COULD NOT BE READ AFTERWARDS: the move is said, the number is not
    "board.queued-unread": {
        "en": "Queued. {card} is ready: everything it must do has a check that proves it. I could "
              "not read the queue afterwards, so I cannot say its number now.",
        "pt-BR": "Na fila. {card} está pronto: tudo o que ele precisa fazer tem uma verificação "
                 "que prova. Não consegui ler a fila depois, então não sei dizer o número dele "
                 "agora."},
    "board.already": {
        "en": "{card} is already in the queue, number {n}.",
        "pt-BR": "{card} já está na fila, número {n}."},
    # A QUEUED CARD THAT WAITS HAS NO NUMBER (T6): it starts after what it waits for is delivered,
    # whatever its line in the column — the board read says the same (`held_by`)
    "board.queued-waits": {
        "en": "Queued. {card} is ready: everything it must do has a check that proves it. It "
              "waits for {deps}, so it has no number in the queue until then.",
        "pt-BR": "Na fila. {card} está pronto: tudo o que ele precisa fazer tem uma verificação "
                 "que prova. Ele espera por {deps}, então não tem número na fila até lá."},
    "board.already-waits": {
        "en": "{card} is already in the queue. It waits for {deps}, so it has no number until "
              "then.",
        "pt-BR": "{card} já está na fila. Ele espera por {deps}, então não tem número até lá."},
    "board.queued-needs-label": {
        "en": "Queued. {card} is ready, but the factory does not pick it up: it carries none of "
              "the labels this project requires ({labels}), so it stays in the queue with no "
              "number until a person labels it.",
        "pt-BR": "Na fila. {card} está pronto, mas a fábrica não o pega: ele não tem nenhuma das "
                 "etiquetas que este projeto exige ({labels}), então fica na fila sem número até "
                 "alguém etiquetá-lo.",
        "pt-PT": "Na fila. {card} está pronto, mas a fábrica não pega nele: não tem nenhuma das "
                 "etiquetas que este projeto exige ({labels}), por isso fica na fila sem número "
                 "até alguém o etiquetar."},
    "board.already-needs-label": {
        "en": "{card} is already in the queue, but the factory does not pick it up: it carries "
              "none of the labels this project requires ({labels}), so it has no number until a "
              "person labels it.",
        "pt-BR": "{card} já está na fila, mas a fábrica não o pega: ele não tem nenhuma das "
                 "etiquetas que este projeto exige ({labels}), então não tem número até alguém "
                 "etiquetá-lo.",
        "pt-PT": "{card} já está na fila, mas a fábrica não pega nele: não tem nenhuma das "
                 "etiquetas que este projeto exige ({labels}), por isso não tem número até alguém "
                 "o etiquetar."},
    "board.now-number": {
        "en": "It is number {n} in the order the cards will start.",
        "pt-BR": "Ele é o número {n} na ordem em que os cartões vão começar."},
    "board.not-ready": {
        "en": "Not queued. {reason}",
        "pt-BR": "Não entrou na fila. {reason}"},
    "board.needs-person": {
        "en": "Not queued. {reason} I asked the PO first, and what is recorded does not settle "
              "it. It is in Needs Business Review for you.",
        "pt-BR": "Não entrou na fila. {reason} Perguntei antes ao PO, e o que está registrado não "
                 "resolve. Está em Needs Business Review, para você."},
    "board.nobody": {
        "en": "Not queued. {reason} I could not put the question to anybody: the card names "
              "nobody I can notify, so nobody was asked.",
        "pt-BR": "Não entrou na fila. {reason} Não consegui fazer a pergunta a ninguém: o cartão "
                 "não nomeia ninguém que eu possa avisar, então ninguém foi perguntado."},
    "board.answered-by-record": {
        "en": "Not queued yet. The product's record settled what was missing and I wrote it on "
              "{card}. Ask again and I will check it once more.",
        "pt-BR": "Ainda não entrou na fila. O registro do produto resolveu o que faltava e eu "
                 "escrevi em {card}. Peça de novo que eu confiro mais uma vez."},
    "board.unchecked": {
        "en": "Not queued. I could not check whether {card} is ready just now, so I did not queue "
              "it. Ask again in a moment.",
        "pt-BR": "Não entrou na fila. Não consegui conferir agora se {card} está pronto, então "
                 "não o coloquei na fila. Peça de novo em um instante."},
    "board.not-found": {
        "en": "I do not find {card} on this board, so I changed nothing.",
        "pt-BR": "Não encontro {card} neste quadro, então não mudei nada."},
    # A CARD A LIVE JOB HOLDS, said as what holds it (T1), never as its column
    "board.held": {
        "en": "Not queued: {state}.",
        "pt-BR": "Não entrou na fila: {state}."},
    "board.not-in-backlog": {
        "en": "Not queued. {card} is not in the backlog, and only a card in the backlog is queued.",
        "pt-BR": "Não entrou na fila. {card} não está no backlog, e só entra na fila um cartão do "
                 "backlog."},
    "board.not-moved": {
        "en": "Not done. I tried and the board did not take it: {why}. Nothing changed.",
        "pt-BR": "Não foi feito. Tentei e o quadro não aceitou: {why}. Nada mudou."},
    # WHY, INSIDE THE SENTENCES ABOVE AND IN THEIR LANGUAGE (2026-12-13): an English reason was
    # welded into them whatever the project spoke
    "board.why.unsaid": {"en": "no reason was given", "pt-BR": "nenhum motivo foi dado"},
    "board.why.refused": {"en": "the card's door refused the move",
                          "pt-BR": "a porta do cartão recusou a mudança"},
    "board.why.cannot-rank": {"en": "this project's board cannot rank cards",
                              "pt-BR": "o quadro deste projeto não ordena cartões"},
    "board.why.not-placed": {"en": "the board did not place {card}",
                             "pt-BR": "o quadro não posicionou {card}"},
    "board.why.on-the-card": {"en": "What it still lacks is written on {card}.",
                              "pt-BR": "O que ainda falta está escrito no {card}."},
    "board.unreadable": {
        "en": "I could not read the board just now, so I changed nothing. Ask again in a moment.",
        "pt-BR": "Não consegui ler o quadro agora, então não mudei nada. Peça de novo em um "
                 "instante."},
    "board.moved-before": {
        "en": "Done. {card} is now before {other} in the queue.",
        "pt-BR": "Pronto. {card} agora está antes de {other} na fila."},
    "board.moved-after": {
        "en": "Done. {card} is now after {other} in the queue.",
        "pt-BR": "Pronto. {card} agora está depois de {other} na fila."},
    "board.waits": {
        "en": "Not moved. {card} waits for {dep}, so {card} cannot go before it.",
        "pt-BR": "Não foi movido. {card} espera por {dep}, então {card} não pode ir antes dele."},
    "board.waits-after": {
        "en": "Not moved. {dep} waits for {card}, so {card} cannot go after it.",
        "pt-BR": "Não foi movido. {dep} espera por {card}, então {card} não pode ir depois dele."},
    "board.not-queued": {
        "en": "Not moved. {card} is not in the queue, and only a queued card is moved.",
        "pt-BR": "Não foi movido. {card} não está na fila, e só se move um cartão da fila."},
    "board.same": {
        "en": "Nothing to do. {card} is already there.",
        "pt-BR": "Nada a fazer. {card} já está lá."},
    "board.same-waits": {
        "en": "Nothing to do. {card} is already there. It waits for {deps}, so it has no number in "
              "the queue until then.",
        "pt-BR": "Nada a fazer. {card} já está lá. Ele espera por {deps}, então não tem número na "
                 "fila até lá."},
    # PLACED IS NOT STARTING (T6): a card that waits, or one a priority label outranks, was put
    # where it was asked in the column and starts elsewhere — said as that, never as "now before"
    "board.placed-held-before": {
        "en": "Done in the column: {card} is placed before {other}. {card} waits for {deps}, so "
              "it has no number and does not start until then.",
        "pt-BR": "Feito na coluna: {card} foi colocado antes de {other}. {card} espera por {deps}, "
                 "então não tem número e não começa até lá."},
    "board.placed-held-after": {
        "en": "Done in the column: {card} is placed after {other}. {card} waits for {deps}, so "
              "it has no number and does not start until then.",
        "pt-BR": "Feito na coluna: {card} foi colocado depois de {other}. {card} espera por "
                 "{deps}, então não tem número e não começa até lá."},
    "board.placed-outranked-before": {
        "en": "{card} is placed before {other} in the column, but the order the cards will start "
              "in did not follow: {card} is number {n}, because the project takes other cards "
              "first.",
        "pt-BR": "{card} foi colocado antes de {other} na coluna, mas a ordem em que os cartões "
                 "vão começar não acompanhou: {card} é o número {n}, porque o projeto começa por "
                 "outros cartões."},
    "board.placed-outranked-after": {
        "en": "{card} is placed after {other} in the column, but the order the cards will start "
              "in did not follow: {card} is number {n}, because the project takes other cards "
              "first.",
        "pt-BR": "{card} foi colocado depois de {other} na coluna, mas a ordem em que os cartões "
                 "vão começar não acompanhou: {card} é o número {n}, porque o projeto começa por "
                 "outros cartões."},
    "board.invalid": {
        "en": "Say which card it goes before or after, one of the two and a card that is in the "
              "queue.",
        "pt-BR": "Diga antes ou depois de qual cartão ele vai: um dos dois, e um cartão que "
                 "esteja na fila."},
    "board.q.no-check": {
        "en": "How can we check that this holds: {criteria}?",
        "pt-BR": "Como podemos verificar que isto vale: {criteria}?"},
    "board.q.uncited": {
        "en": "{card} cites {material}, which the builder cannot open. Which part of it does the "
              "card need, in your words?",
        "pt-BR": "{card} cita {material}, que o construtor não consegue abrir. Qual parte dele o "
                 "cartão precisa, em suas palavras?"},
    "board.q.manual": {
        "en": "A person must check this by hand: {criteria}. Do you accept verifying it by hand?",
        "pt-BR": "Uma pessoa precisa verificar isto à mão: {criteria}. Você aceita verificar à "
                 "mão?"},
    "board.q.generic": {
        "en": "{card} cannot start yet: {reason} What should it say instead?",
        "pt-BR": "{card} ainda não pode começar: {reason} O que ele deveria dizer no lugar?"},
    # ── a needs-action conversation: what the Tech Lead says in it (#1033) ───
    "action.blocks.now": {
        "en": "{card} is stopped until this is settled.",
        "pt-BR": "{card} está parado até isto ser resolvido."},
    "action.blocks.soon": {
        "en": "{card} is queued and I expect it to stop: it will need this answered.",
        "pt-BR": "{card} está na fila e espero que ele pare: vai precisar desta resposta."},
    "action.blocks.gate": {
        "en": "{card} cannot go into To do until this is settled.",
        "pt-BR": "{card} não pode entrar na fila até isto ser resolvido."},
    "action.blocks.merge": {
        "en": "The change of {card} waits for a person's merge, and this is asked first.",
        "pt-BR": "A mudança de {card} espera o merge de uma pessoa, e isto é perguntado antes."},
    "action.blocks.requirement": {
        "en": "{card} cannot be accepted until this is settled.",
        "pt-BR": "{card} não pode ser aceito até isto ser resolvido.",
        "pt-PT": "{card} não pode ser aceite até isto ser resolvido."},
    "action.ack.requirement": {
        "en": "Thank you. I recorded your answer as a decision on {card}. It can be accepted once "
              "nothing is left open.",
        "pt-BR": "Obrigado. Registrei a sua resposta como decisão em {card}. Ele pode ser aceito "
                 "quando nada mais estiver em aberto.",
        "pt-PT": "Obrigado. Registei a sua resposta como decisão em {card}. Pode ser aceite "
                 "quando nada mais estiver em aberto."},
    "action.ack.requirement-accepted": {
        "en": "Thank you. I recorded your answer as a decision on {card}. It stays accepted.",
        "pt-BR": "Obrigado. Registrei a sua resposta como decisão em {card}. Ele continua "
                 "aceito.",
        "pt-PT": "Obrigado. Registei a sua resposta como decisão em {card}. Continua aceite."},
    "action.ack.moved.queued": {
        "en": "{card} was put in To do by somebody who may, so this is settled.",
        "pt-BR": "{card} foi colocado na fila por quem pode, então isto está resolvido."},
    "action.ack.moved.started": {
        "en": "{card} has started, so this is settled.",
        "pt-BR": "{card} começou a ser construído, então isto está resolvido."},
    "action.ack.moved.delivered": {
        "en": "{card} was delivered, so this is settled.",
        "pt-BR": "{card} foi entregue, então isto está resolvido."},
    "action.ack.moved.closed": {
        "en": "{card} was closed, so this no longer needs an answer.",
        "pt-BR": "{card} foi encerrado, então isto não precisa mais de resposta."},
    "action.ack.moved.corrected": {
        "en": "{card} was corrected, so this is settled.",
        "pt-BR": "{card} foi corrigido, então isto está resolvido."},
    "action.ack.moved.resumed": {
        "en": "{card} was sent on with an instruction, so this is settled.",
        "pt-BR": "{card} seguiu com uma instrução, então isto está resolvido."},
    "action.ack.requirement.accepted": {
        "en": "{requirement} was accepted, so this is settled.",
        "pt-BR": "{requirement} foi aceito, então isto está resolvido."},
    "action.ack.requirement.dropped": {
        "en": "{requirement} was dropped, so this no longer needs an answer.",
        "pt-BR": "{requirement} foi descartado, então isto não precisa mais de resposta."},
    "action.ack.requirement.replaced": {
        "en": "{requirement} was replaced by another, so this no longer needs an answer.",
        "pt-BR": "{requirement} foi substituído por outro, então isto não precisa mais de "
                 "resposta."},
    "action.ack.requirement.revised": {
        "en": "{requirement} has a new text that does not ask this, so it needs no answer.",
        "pt-BR": "{requirement} tem um texto novo que não pergunta isto, então não precisa mais de "
                 "resposta."},
    "action.ack.cleared": {
        "en": "This is settled: {card} no longer needs an answer from you.",
        "pt-BR": "Isto está resolvido: {card} não precisa mais de uma resposta sua."},
    "action.seed.question": {
        "en": "Before {card} can go on I need to know:\n{questions}",
        "pt-BR": "Antes de {card} seguir, preciso saber:\n{questions}"},
    "action.seed.reopened": {
        "en": "I have a new question about {card}:\n{questions}",
        "pt-BR": "Tenho uma nova pergunta sobre {card}:\n{questions}"},
    "action.seed.found": {
        "en": "I looked in the product's record first. {found}",
        "pt-BR": "Procurei antes no registro do produto. {found}"},
    "action.seed.found-nothing": {
        "en": "What is recorded does not settle it.",
        "pt-BR": "O que está registrado não resolve."},
    "action.seed.found-quotes": {
        "en": "It says: {quotes}. That does not settle it.",
        "pt-BR": "Ele diz: {quotes}. Isso não resolve."},
    "action.seed.po": {
        "en": "{who}, tell me how you see it, in your own words. If a document settles it, attach "
              "it here. When I have your answer I will ask you to confirm before I give it to "
              "the Tech Lead.",
        "pt-BR": "{who}, conte como você vê isto, com as suas palavras. Se um documento resolve, "
                 "anexe aqui. Quando eu tiver a sua resposta, peço a sua confirmação antes de "
                 "entregá-la ao Tech Lead."},
    "action.seed.proposed": {
        "en": "Here is a correction I can make to the card, if you agree: {proposed} Say yes and I "
              "write it on the card; or tell me what it should say instead.",
        "pt-BR": "Esta é uma correção que posso fazer no cartão, se você concordar: {proposed} "
                 "Diga sim e eu a escrevo no cartão; ou me diga o que ele deve dizer."},
    "action.ack.conversation": {
        "en": "Thank you. I wrote your answer on {card} and in the product's record. "
              "{card} goes on.",
        "pt-BR": "Obrigado. Escrevi a sua resposta em {card} e no registro do produto. "
                 "{card} segue."},
    "action.ack.gate": {
        "en": "Thank you. I wrote your answer on {card} and in the product's record. Ask me to "
              "queue it again and I will check it once more.",
        "pt-BR": "Obrigado. Escrevi a sua resposta em {card} e no registro do produto. Peça de "
                 "novo para colocá-lo na fila e eu confiro mais uma vez."},
    "action.ack.merge": {
        "en": "Thank you. I wrote your answer on {card} and in the product's record, and I go on "
              "from it. The merge of its change is still yours.",
        "pt-BR": "Obrigado. Escrevi a sua resposta em {card} e no registro do produto, e sigo a "
                 "partir dela. O merge da mudança continua a ser seu."},
    "action.ack.card": {
        "en": "{who} answered this on {card}, so it is settled: the answer is in the product's "
              "record and {card} goes on.",
        "pt-BR": "{who} respondeu isto em {card}, então está resolvido: a resposta está no "
                 "registro do produto e {card} segue."},
    "preflight.too-large": {
        "en": "Pre-flight: too large for one ticket ({why})\nProposed split:\n{children}",
        "pt-BR": "Pré-voo: grande demais para um ticket só ({why})\nDivisão proposta:"
                 "\n{children}"},
    # ── the factory's OWN impediment ticket, read by a supervisor ────────────────────────────────
    #
    # The TITLE is not here and must never be: it is the dedup key, matched exactly, and a
    # deployment that changed its language would stop recognising its own open tickets and file a
    # fresh duplicate on every occurrence. `ops/impediment.py` states that split at length — and
    # then wrote the body, which it names as the translatable half, in one welded language.
    "ops.impediment.preamble": {
        "en": "_Opened automatically by the platform: a capability it promises is not working._"
              "\n\n**While this lasts**, the product agent goes on answering, and tells the client "
              "honestly that it could not verify what it says. It asks the client for nothing — "
              "this ticket is the ask.\n\n**How it closes:** by itself, the next time the "
              "capability works. Nobody has to mark it resolved; if you fix it, the close comes "
              "from the evidence.",
        "pt-BR": "_Aberto automaticamente pela plataforma: uma capacidade que ela promete não está "
                 "funcionando._\n\n**Enquanto isto durar**, a agente de produto continua "
                 "respondendo, e diz honestamente ao cliente que não pôde verificar o que afirma. "
                 "Ela não pede nada ao cliente — o pedido é este ticket.\n\n**Como fecha:** "
                 "sozinho, na próxima vez que a capacidade funcionar. Ninguém precisa marcar como "
                 "resolvido; se você consertar, o fechamento vem da evidência."},
    "ops.impediment.body": {
        "en": "{preamble}\n\n- **Deployment:** `{project}`\n- **Cause:** `{cause}`\n"
              "- **Owner:** {owner}\n\n## What the platform observed\n\n{detail}\n",
        "pt-BR": "{preamble}\n\n- **Deployment:** `{project}`\n- **Causa:** `{cause}`\n"
                 "- **Responsável:** {owner}\n\n## O que a plataforma observou\n\n{detail}\n"},
    "ops.impediment.no-owner": {
        "en": "**nobody** — this deployment named no factory supervisor, and an impediment with "
              "no owner is the silent wait all over again",
        "pt-BR": "**ninguém** — este deployment não nomeou um supervisor da fábrica, e um "
                 "impedimento sem dono é a espera silenciosa outra vez"},
    "ops.impediment.no-detail": {"en": "(no detail)", "pt-BR": "(sem detalhe)"},
    "ops.impediment.closed": {
        "en": "Closed by the evidence: {evidence}",
        "pt-BR": "Fechado pela evidência: {evidence}"},
    # ── the box gate, which holds pickup for a whole project ─────────────────────────────────────
    "gate.pickup-held": {
        "en": "⏸️ *{project}* — tickets are not being picked up.\n{reason}",
        "pt-BR": "⏸️ *{project}* — os tickets não estão sendo pegos.\n{reason}"},
    "gate.box-reproven": {
        "en": "✅ *{project}* — the box was proven again and tickets are being picked up.\n"
              "It had to be proven because: {reason}",
        "pt-BR": "✅ *{project}* — o box foi provado de novo e os tickets voltaram a ser pegos.\n"
                 "Precisou ser provado porque: {reason}"},
    # ── the promotion chain, on the ticket and in the channel ────────────────────────────────────
    #
    # THESE REACH THE TICKET, which is the one surface every project has whether or not a channel
    # is configured — so a client with no Slack read the whole promotion in English regardless of
    # what their project declares.
    "promo.merged": {"en": "✅ merged.", "pt-BR": "✅ mergeado."},
    "promo.verified": {"en": " {stages} verified.", "pt-BR": " {stages} verificado(s)."},
    "promo.no-production": {
        "en": " This project declares no production environment, so there is no release step.",
        "pt-BR": " Este projeto não declara ambiente de produção, então não há passo de "
                 "publicação."},
    "promo.awaiting-head": {
        "en": "{stages} verified — ", "pt-BR": "{stages} verificado(s) — "},
    "promo.awaiting-head-none": {"en": "merged — ", "pt-BR": "mergeado — "},
    "promo.awaiting": {
        "en": "awaiting a human's approval to promote to {production}",
        "pt-BR": "esperando a aprovação de uma pessoa para promover para {production}"},
    "promo.awaiting-ticket": {
        "en": "Awaiting {production} approval.",
        "pt-BR": "Esperando a aprovação de {production}."},
    "promo.confirm.no-stage": {
        "en": "merged; this project declares no environment to observe",
        "pt-BR": "mergeado; este projeto não declara nenhum ambiente para observar"},
    "promo.confirm.at": {
        "en": "{stage} is green — please confirm it is right: {where}",
        "pt-BR": "{stage} está verde — confirmem, por favor, que está certo: {where}"},
    "promo.confirm.no-url": {
        "en": "{stage} is green, and this project declares no address for it, so nobody can be "
              "sent to look. Add `url:` under `environments.{stage}` in "
              "`.beeverforge/project.yaml`{tail}",
        "pt-BR": "{stage} está verde, e este projeto não declara endereço para ele, então não há "
                 "para onde mandar alguém olhar. Adicione `url:` em `environments.{stage}` no "
                 "`.beeverforge/project.yaml`{tail}"},
    "promo.confirm.only-check": {
        "en": " — with no production stage, that confirmation is the only check left before this "
              "is what users get",
        "pt-BR": " — sem estágio de produção, essa confirmação é a única checagem que resta antes "
                 "de isto ser o que os usuários recebem"},
    "promo.where.confirm": {
        "en": "\n\nSomebody should confirm {stage} is right: {where}",
        "pt-BR": "\n\nAlguém precisa confirmar que {stage} está certo: {where}"},
    "promo.where.no-url": {
        "en": "\n\nNobody can be sent to look at {stage}: this project declares no `url:` for it "
              "in `.beeverforge/project.yaml`.",
        "pt-BR": "\n\nNão há para onde mandar alguém olhar {stage}: este projeto não declara "
                 "`url:` para ele no `.beeverforge/project.yaml`."},
    "promo.release-approved": {
        "en": "Production release approved by @{approver} — {tag}{extra}",
        "pt-BR": "Publicação em produção aprovada por @{approver} — {tag}{extra}"},
    "promo.live": {"en": "live in production", "pt-BR": "no ar em produção"},
    "promo.verify-failed": {
        "en": "prod verification failed — rolling back",
        "pt-BR": "a verificação de produção falhou — revertendo"},
    "promo.rollback-ticket": {
        "en": "❌ prod health failed — rolling back to the last-good release.",
        "pt-BR": "❌ a saúde de produção falhou — revertendo para a última publicação boa."},
    "promo.env-failed": {
        "en": "{env} deploy/health failed", "pt-BR": "o deploy/saúde de {env} falhou"},
    "promo.env-failed-ticket": {
        "en": "❌ {env} deploy/health failed — see the pipeline.",
        "pt-BR": "❌ o deploy/saúde de {env} falhou — veja o pipeline."},
    # NOT RED, AND NOT REACHED EITHER (#501): the deploy was still running when the wait ran out.
    # Said as its own sentence because "failed" would send somebody looking for a failure.
    "promo.env-not-reached": {
        "en": "{env} not reached — its deploy was still pending after {minutes} min",
        "pt-BR": "{env} não alcançado — o deploy ainda estava pendente depois de {minutes} min"},
    "promo.env-not-reached-ticket": {
        "en": "⏸️ {env} not reached: its deploy was still pending after {minutes} min, so nothing "
              "was verified there and the card waits for a person. The change stays merged: see "
              "the pipeline. A deploy that always takes longer is given more time with "
              "`timeouts.promotion_minutes` in `.beeverforge/project.yaml`.",
        "pt-BR": "⏸️ {env} não alcançado: o deploy ainda estava pendente depois de {minutes} min, "
                 "então nada foi verificado lá e o cartão espera por uma pessoa. A mudança "
                 "continua integrada: veja o pipeline. Um deploy que demora sempre mais recebe "
                 "mais tempo com `timeouts.promotion_minutes` em `.beeverforge/project.yaml`."},
    "promo.env-goes-on-ticket": {
        "en": "⏳ The deploy to {env} still runs after {minutes} min. I go on looking at it, for "
              "up to {most} min in all, and the next cards do not wait for it.",
        "pt-BR": "⏳ O deploy em {env} ainda está rodando depois de {minutes} min. Continuo "
                 "olhando, até {most} min no total, e os próximos cartões não esperam por ele."},
    # NOT REACHED BECAUSE NOTHING COULD BE READ THERE (#518): no deploy of this change recorded
    # in that environment (or a CI that reads none), and no `health_url` to probe instead. Its own
    # sentence because the remedy is the stage's declaration, not a pipeline to wait on.
    "promo.env-unread": {
        "en": "{env} not reached — no deploy of this change was read there, and it declares no "
              "health_url to probe",
        "pt-BR": "{env} não alcançado — nenhum deploy desta mudança foi lido lá, e ele não declara "
                 "health_url para sondar"},
    "promo.env-unread-ticket": {
        "en": "⏸️ {env} not reached: no deploy of this change was read there and it declares no "
              "`health_url`, so nothing was verified there and the change is held — check that "
              "its `deploy_ref` names the deployment environment your pipeline records, or "
              "declare a `health_url` for it in `.beeverforge/project.yaml`.",
        "pt-BR": "⏸️ {env} não alcançado: nenhum deploy desta mudança foi lido lá e ele não "
                 "declara `health_url`, então nada foi verificado lá e a mudança está parada — "
                 "confira se o `deploy_ref` dele nomeia o ambiente de deploy que o seu pipeline "
                 "registra, ou declare um `health_url` para ele no `.beeverforge/project.yaml`."},
    # ── a review finding nobody acknowledged ─────────────────────────────────────────────────────
    "finding.unacked.detail": {
        "en": "delivered with the review raising something serious: {detail}",
        "pt-BR": "entregue com a revisão apontando algo sério: {detail}"},
    "finding.unacked.action": {
        "en": "nobody has looked yet — reply `ack {ticket}` when somebody picks it up",
        "pt-BR": "ninguém olhou ainda — responda `ack {ticket}` quando alguém assumir"},
}

#: The round's opening line. Two of them, because a list whose every item is a gate working
#: exactly as configured must not be introduced as trouble (pilot, 2026-08-16).
HEADLINE: dict[str, dict[str, str]] = {
    "gates-only": {
        "en": "I looked at how things are going — nothing is stuck, just things waiting on you:",
        "pt-BR": "Olhei o andamento — nada travado, só coisa esperando vocês:"},
    "trouble": {
        "en": "I looked at how things are going and something has stopped:",
        "pt-BR": "Olhei o andamento e tem coisa parada:"},
}

#: What a card says about its preview, and what the factory writes on the card when one comes up
#: (ADR-0050 D6, #404, #405). THE FRAME IS TRANSLATED AND THE REASON IS NOT, for the rule
#: `NARRATION` states about a park: a preview's `why` and `missing` are what the step that refused
#: wrote, read back by the reaper and the card alike, and the sentence around them is what a person
#: reads first. Before #404 there was no frame at all — a failed start was one grey line above the
#: same "start a preview" button an untouched card has, and a person read it as nothing.
PREVIEW: dict[str, dict[str, str]] = {
    "preview.failed": {
        "en": "The preview did not come up.",
        "pt-BR": "A pré-visualização não subiu."},
    "preview.starting": {
        "en": "Starting a preview — it takes minutes; the first page can take a minute more.",
        "pt-BR": "Subindo uma pré-visualização — leva alguns minutos; a primeira página pode "
                 "levar mais um."},
    "preview.live": {
        "en": "The preview is up until {until}.",
        "pt-BR": "A pré-visualização está no ar até {until}."},
    "preview.ended": {
        "en": "The preview has ended.",
        "pt-BR": "A pré-visualização terminou."},
    "preview.can-start": {
        "en": "A preview of this change can be started — it takes minutes.",
        "pt-BR": "Dá para subir uma pré-visualização desta mudança — leva alguns minutos."},
    "preview.started-by": {
        "en": "started by {who}",
        "pt-BR": "iniciada por {who}"},
    #: `started_by` of a preview the factory started itself (#405), said where a name would be
    "preview.on-its-own": {
        "en": "started on its own when the pull request opened",
        "pt-BR": "subiu sozinha quando o pull request abriu"},
    #: an automatic start the deployment's limits held back — said on the card, never a failure
    "preview.held": {
        "en": "The preview did not start on its own: {why}",
        "pt-BR": "A pré-visualização não subiu sozinha: {why}"},
    #: the comment on the card, in the thread that already says "PR ready for review" (#405). The
    #: link is the panel's own route, which mints the preview's key when it is opened: a key
    #: written here would be a credential in the tracker, readable by everybody who reads the board.
    "preview.comment.live": {
        "en": "Preview up: {link}\n\nThe product with this change in it, until {until}. Open it, "
              "try it, and say on the card whether it is what was asked for.",
        "pt-BR": "Pré-visualização no ar: {link}\n\nO produto com esta mudança, até {until}. "
                 "Abra, experimente e diga no card se é o que foi pedido."},
}

#: What the list of tasks that went badly says (#19): why a task is on it, and, for each fact,
#: that it was not recorded — never a zero nobody counted. `observability/task_problems.py`
#: decides which line and these say it.
TASKS: dict[str, dict[str, str]] = {
    "title": {
        "en": "{project} — tasks that went badly, from {since} to {until}",
        "pt-BR": "{project} — tarefas que deram errado, de {since} a {until}"},
    "scope": {
        "en": "A task is read here when something was recorded about it in the window, and its "
              "numbers cover its whole record. A task missing from the list is not shown to be "
              "fine: see how many have a fact that was not recorded.",
        "pt-BR": "Uma tarefa é lida aqui quando algo sobre ela foi registrado na janela, e os "
                 "números cobrem todo o registro dela. Uma tarefa fora da lista não está "
                 "demonstrada como boa: veja quantas têm um fato não registrado."},
    "not_recorded": {"en": "not recorded", "pt-BR": "não registrado"},
    "no_store": {
        "en": "This deployment keeps no readable metrics store, so repairs, people stepping in "
              "and cost are not recorded.",
        "pt-BR": "Esta instalação não mantém um armazenamento de métricas legível, então reparos, "
                 "intervenções e custo não são registrados."},
    "reason.repair": {"en": "{count} repair pass(es)", "pt-BR": "{count} passada(s) de reparo"},
    "reason.intervention": {
        "en": "{count} park(s), resumption(s) or adjustment(s)",
        "pt-BR": "{count} parada(s), retomada(s) ou ajuste(s)"},
    "reason.inconclusive_review": {
        "en": "{count} review(s) that judged nothing",
        "pt-BR": "{count} revisão(ões) que nada julgaram"},
    "reason.cost": {
        "en": "recorded cost of US$ {cost}, at or above the {floor} asked for",
        "pt-BR": "custo registrado de US$ {cost}, igual ou acima dos {floor} pedidos"},
    "criteria.used": {
        "en": "Reviewed against the rubric {id} {version}, from {source}.",
        "pt-BR": "Revisado com os critérios {id} {version}, de {source}."},
    "criteria.levels": {
        "en": "Its level on each criterion, from 0 to {top}: {levels}.",
        "pt-BR": "A nota em cada critério, de 0 a {top}: {levels}."},
    "criteria.no_levels": {
        "en": "Not every criterion was scored, so the score is the reviewer's own.",
        "pt-BR": "Nem todos os critérios receberam nota; por isso a nota final é a do próprio "
                 "revisor."},
    "criteria.refused": {
        "en": "The product's review rubric, {source}, was refused, so nothing was reviewed.",
        "pt-BR": "Os critérios de revisão do produto, {source}, foram recusados; por isso nada "
                 "foi revisado."},
    "criteria.none": {
        "en": "This attempt recorded no review criteria. The configuration in force now is not "
              "shown in its place.",
        "pt-BR": "Esta tentativa não registrou os critérios de revisão. A configuração vigente "
                 "agora não é mostrada no lugar."},
    "acceptance.none": {
        "en": "The result per acceptance criterion is not in the records; the pull request carries "
              "the review.",
        "pt-BR": "O resultado por critério de aceitação não está nos registros; o pull request "
                 "traz a revisão."},
    "journal.absent": {
        "en": "No journal of this task is here, so its reviews and gate results are not "
              "recorded.",
        "pt-BR": "Não há journal desta tarefa aqui, então revisões e resultados de gates não "
                 "estão registrados."},
    "journal.unreadable": {
        "en": "The journal of this task could not be read, so its reviews and gate results are "
              "unknown.",
        "pt-BR": "O journal desta tarefa não pôde ser lido, então revisões e resultados de gates "
                 "são desconhecidos."},
}


#: What the autonomy reading says to an operator (#85, hole 4): how many cards reached their merge
#: with no repair pass and nobody stepping in, what the passes cost when they did not, and why
#: cards parked — `observability/autonomy.py` decides which line and these say it, on the cost
#: dashboard and from `beeverforge autonomy`. The NUMBERS travel beside the sentences as numbers;
#: these only frame them.
#:
#: NEVER "FIRST PASS" HERE. A client already reads that phrase as the brownfield read of a legacy
#: codebase (`product baseline`), and a dashboard tile saying it about cards would be read as that.
#: The class names under `cause.*` are the taxonomy's own (`techlead/classify.py`), named the way
#: a person reads them; the key a script reads is the class itself, in the numbers.
AUTONOMY: dict[str, dict[str, str]] = {
    "title": {
        "en": "{project} — autonomy, read from the card record",
        "pt-BR": "{project} — autonomia, lida do registro dos cards"},
    #: `{window}` is `window` below, or nothing: the whole record
    "window": {"en": " since {day}", "pt-BR": " desde {day}"},
    "none": {
        "en": "No card is measured yet{window}: a card counts once the record holds its promotion "
              "and then its merge.",
        "pt-BR": "Nenhum card medido ainda{window}: um card entra na conta quando o registro tem a "
                 "promoção e depois o merge."},
    "yield": {
        "en": "{clean} of {merged} measured cards reached their merge with no repair pass and "
              "nobody stepping in{window} — {pct}%.",
        "pt-BR": "{clean} de {merged} cards medidos chegaram ao merge sem passada de reparo e sem "
                 "ninguém intervir{window} — {pct}%."},
    "rework": {
        "en": "{passes} passes wrote code for them: {rate} per card, where 1 is a single pass "
              "each.",
        "pt-BR": "{passes} passadas escreveram código para eles: {rate} por card, sendo 1 uma "
                 "única passada cada."},
    "before": {
        "en": "{count} merged card(s) left out: the record does not hold their promotion before "
              "their merge.",
        "pt-BR": "{count} card(s) mergeado(s) fora da conta: o registro não tem a promoção antes "
                 "do merge."},
    #: ALWAYS SAID, beside the number: the `promoted` row exists since #414 (2026-10-04), so a
    #: yield quoted over older cards would be a yield over whichever of them happened to be recorded
    "scope": {
        "en": "Measurement starts with cards promoted from 0.5.0 on; older cards never enter a "
              "rate.",
        "pt-BR": "A medição começa com os cards promovidos a partir da 0.5.0; cards mais antigos "
                 "nunca entram numa taxa."},
    "parks": {
        "en": "{count} park(s){window}, classified from the recorded note.",
        "pt-BR": "{count} parada(s){window}, classificada(s) pela nota registrada."},
    "parks.none": {
        "en": "No park recorded{window}.",
        "pt-BR": "Nenhuma parada registrada{window}."},
    "conflicts": {
        "en": "{count} time(s) a change did not fit its base at the merge{window}.",
        "pt-BR": "{count} vez(es) em que uma mudança não coube na base na hora do merge{window}."},
    "conflicts.none": {
        "en": "Every change fitted its base at the merge{window}.",
        "pt-BR": "Toda mudança coube na base na hora do merge{window}."},
    #: the store would not answer: said with its cause and what to check, never as an empty record
    "unread": {
        "en": "The card record could not be read, so nothing is measured: {cause}. Check that "
              "BEEVERFORGE_METRICS_SINK names the store this deployment writes (and "
              "BEEVERFORGE_METRICS_DB its file, for sqlite), and that this process can read it.",
        "pt-BR": "Não consegui ler o registro dos cards, então nada foi medido: {cause}. "
                 "Confira se BEEVERFORGE_METRICS_SINK aponta para o armazenamento que esta "
                 "instalação grava (e BEEVERFORGE_METRICS_DB para o arquivo, no sqlite), e se este "
                 "processo consegue lê-lo."},
    # ── what the dashboard's tiles and tables are headed ─────────────────────────────────────────
    "label.title": {"en": "Autonomy — from the card record",
                    "pt-BR": "Autonomia — do registro dos cards"},
    "label.yield": {"en": "merged untouched", "pt-BR": "merge sem retrabalho"},
    "label.rework": {"en": "code passes per card", "pt-BR": "passadas de código por card"},
    "label.measured": {"en": "measured merges", "pt-BR": "merges medidos"},
    "label.before": {"en": "before the record", "pt-BR": "antes do registro"},
    "label.depth": {"en": "repair passes per card", "pt-BR": "passadas de reparo por card"},
    "label.repairs": {"en": "repair passes", "pt-BR": "passadas de reparo"},
    "label.cards": {"en": "cards", "pt-BR": "cards"},
    "label.parks": {"en": "why cards parked — classified from the recorded note",
                    "pt-BR": "por que os cards pararam — classificado pela nota registrada"},
    "label.cause": {"en": "cause", "pt-BR": "causa"},
    "label.count": {"en": "parks", "pt-BR": "paradas"},
    "label.conflicts": {"en": "conflicts with the base, and what ended each",
                        "pt-BR": "conflitos com a base, e o que encerrou cada um"},
    "label.ended": {"en": "ended by", "pt-BR": "encerrado por"},
    # ── the Cost panel's product section (#605): the product role's calls, apart from the board's ─
    "label.board": {"en": "board", "pt-BR": "board"},
    # what a message to each role's session cost (#1293)
    "label.per_message": {"en": "cost per message of a conversation",
                          "pt-BR": "custo por mensagem de uma conversa"},
    "label.per_role": {"en": "conversations of", "pt-BR": "conversas com"},
    "label.per_product": {"en": "the product owner", "pt-BR": "o product owner"},
    "label.per_techlead": {"en": "the tech lead", "pt-BR": "o tech lead"},
    "label.per_messages": {"en": "messages", "pt-BR": "mensagens"},
    "label.per_median": {"en": "median", "pt-BR": "mediana"},
    "label.per_max": {"en": "maximum", "pt-BR": "máximo"},
    "label.per_unreported": {"en": "cost not reported", "pt-BR": "custo não informado"},
    "label.product": {"en": "product owner — calls, not tasks",
                      "pt-BR": "product owner — chamadas, não tarefas"},
    "label.product_calls": {"en": "calls", "pt-BR": "chamadas"},
    "label.product_kind": {"en": "kind", "pt-BR": "tipo"},
    "label.product_cost": {"en": "cost", "pt-BR": "custo"},
    "label.product_tokens": {"en": "tokens", "pt-BR": "tokens"},
    "label.product_avg": {"en": "average cost / call", "pt-BR": "custo médio / chamada"},
    # ── the classes a park's note is read into (`techlead/classify.py`) ──────────────────────────
    "cause.transient": {"en": "passes on its own", "pt-BR": "passa sozinho"},
    "cause.credential": {"en": "a credential", "pt-BR": "uma credencial"},
    "cause.environment": {"en": "infrastructure", "pt-BR": "infraestrutura"},
    "cause.requirement": {"en": "the ticket itself", "pt-BR": "o próprio ticket"},
    "cause.code": {"en": "the change", "pt-BR": "a mudança"},
    "cause.policy": {"en": "an organisation rule", "pt-BR": "uma regra da organização"},
    "cause.project": {"en": "the project's own configuration",
                      "pt-BR": "a configuração do próprio repo"},
    "cause.tree": {"en": "a working copy in the way", "pt-BR": "uma cópia de trabalho no caminho"},
    "cause.gate": {"en": "a check only a person settles",
                   "pt-BR": "uma verificação que só uma pessoa resolve"},
    "cause.unknown": {"en": "nobody could tell", "pt-BR": "ninguém soube dizer"},
    # ── what ended a conflict with the base (`contracts.ConflictRecord.ended`) ───────────────────
    "ended.merge": {"en": "git alone", "pt-BR": "o git sozinho"},
    "ended.derived": {"en": "the files' own command", "pt-BR": "o comando dos próprios arquivos"},
    "ended.pass": {"en": "a pass that kept both sides", "pt-BR": "uma passada que manteve os dois"},
    "ended.repair": {"en": "a repair of the failing checks",
                     "pt-BR": "um reparo das verificações que falharam"},
    "ended.again": {"en": "building the card again", "pt-BR": "a construção do card de novo"},
    "ended.stopped": {"en": "a usage limit, then tried again",
                      "pt-BR": "um limite de uso, e depois tentado de novo"},
    "ended.person": {"en": "a question to a person", "pt-BR": "uma pergunta a uma pessoa"},
    "ended.over": {"en": "the pull request, merged or closed meanwhile",
                   "pt-BR": "o pull request, mesclado ou fechado nesse meio-tempo"},
    "ended.failed": {"en": "a step that raised", "pt-BR": "uma etapa que deu erro"},
}

#: What the reading from history says to an operator (#1304, part b): what a second and a third
#: lane would have given, read from the repository's history alone — `observability/lane_history.py`
#: decides the numbers and these frame them, in the project's language.
LANE_HISTORY: dict[str, dict[str, str]] = {
    "title": {
        "en": "{project} — what a second and a third lane would give, read from the repository's "
              "history",
        "pt-BR": "{project} — o que uma segunda e uma terceira fila dariam, lidas do histórico do "
                 "repositório"},
    "headline": {
        "en": "Of the {changes} changes read, {shared} of {pairs} neighbouring pairs share a file "
              "({file}%).",
        "pt-BR": "Das {changes} mudanças lidas, {shared} de {pairs} pares vizinhos compartilham um "
                 "arquivo ({file}%)."},
    "second": {
        "en": "A second lane would have waited on {waiting} of {total} changes ({pct}%): each "
              "shares a file with the one before it.",
        "pt-BR": "Uma segunda fila teria esperado em {waiting} de {total} mudanças ({pct}%): cada "
                 "uma compartilha um arquivo com a anterior."},
    "third": {
        "en": "A third lane would have waited on {waiting} of {total} changes ({pct}%): each "
              "shares a file with one of the two before it.",
        "pt-BR": "Uma terceira fila teria esperado em {waiting} de {total} mudanças ({pct}%): cada "
                 "uma compartilha um arquivo com uma das duas anteriores."},
    "hot": {
        "en": "{hot} of {files} files are hot paths, changed in at least {share}% of the "
              "changes: {names}.",
        "pt-BR": "{hot} de {files} arquivos são caminhos quentes, alterados em pelo menos "
                 "{share}% das mudanças: {names}."},
    "hot.more": {
        "en": " and {n} more",
        "pt-BR": " e mais {n}"},
    "hot.none": {
        "en": "No file is a hot path: none changed in at least {share}% of the changes.",
        "pt-BR": "Nenhum arquivo é um caminho quente: nenhum foi alterado em pelo menos {share}% "
                 "das mudanças."},
    "without_hot": {
        "en": "Leaving hot paths out, {file}% of neighbouring pairs share a file; a second lane "
              "would wait {second}% of the time and a third {third}%.",
        "pt-BR": "Sem os caminhos quentes, {file}% dos pares vizinhos compartilham um arquivo; "
                 "uma segunda fila esperaria {second}% das vezes e uma terceira {third}%."},
    "too_short": {
        "en": "Only {changes} changes could be read; fewer than {needed} is too little history "
              "to say what a second or a third lane would give.",
        "pt-BR": "Só {changes} mudanças puderam ser lidas; menos de {needed} é histórico curto "
                 "demais para dizer o que uma segunda ou uma terceira fila dariam."},
    "unread": {
        "en": "The repository's history could not be read: {cause}.",
        "pt-BR": "Não foi possível ler o histórico do repositório: {cause}."},
    "no_commits": {
        "en": "The repository has no commits yet, so there is no history to read.",
        "pt-BR": "O repositório ainda não tem commits, então não há histórico para ler."},
    "not_repo": {
        "en": "The repository is not a git checkout, so its history could not be read.",
        "pt-BR": "O repositório não é um checkout do git, então seu histórico não pôde ser lido."},
    "not_cached": {
        "en": "The repository has not been fetched to this machine yet, so there is no history "
              "to read.",
        "pt-BR": "O repositório ainda não foi buscado para esta máquina, então não há histórico "
                 "para ler."},
    "git_missing": {
        "en": "`git` is not on this machine's PATH, so the repository's history could not be read.",
        "pt-BR": "O `git` não está no PATH desta máquina, então o histórico do repositório não "
                 "pôde ser lido."},
    "no_code": {
        "en": "The project has no code repository yet, so there is no history to read.",
        "pt-BR": "O projeto ainda não tem repositório de código, então não há histórico para ler."},
    "no_project": {
        "en": "No project named {project} is registered here, so there is no repository history "
              "to read.",
        "pt-BR": "Nenhum projeto chamado {project} está registrado aqui, então não há histórico de "
                 "repositório para ler."},
    "no_project_any": {
        "en": "No project is registered here, so there is no repository history to read.",
        "pt-BR": "Nenhum projeto está registrado aqui, então não há histórico de repositório para "
                 "ler."},
    # ── what the panel's tiles and tables are headed ───────────────────────────────────────────
    "label.title": {"en": "What more lanes would give — from the repository's history",
                    "pt-BR": "O que mais filas dariam — do histórico do repositório"},
    "label.second": {"en": "a second lane would have waited",
                     "pt-BR": "uma segunda fila teria esperado"},
    "label.third": {"en": "a third lane would have waited",
                    "pt-BR": "uma terceira fila teria esperado"},
    "label.hot": {"en": "hot paths", "pt-BR": "caminhos quentes"},
    "label.changes": {"en": "changes read", "pt-BR": "mudanças lidas"},
    "label.file": {"en": "neighbouring changes sharing a file",
                   "pt-BR": "mudanças vizinhas que compartilham um arquivo"},
}

#: What the overlap hold did, measured from the card's record (#1304, part b): how many cards had a
#: usable prediction, how often a card changed a path nobody predicted, and what share of the time
#: cards waited for a lane was the lane free for an overlap. `observability/lane_measure.py`
#: decides the numbers and these frame them, in the project's language.
LANE_MEASURE: dict[str, dict[str, str]] = {
    "title": {
        "en": "{project} — what the overlap hold did, read from the card record",
        "pt-BR": "{project} — o que a retenção por sobreposição fez, lida do registro dos cards"},
    "too_few": {
        "en": "Only {cards} card(s) are measured; fewer than {needed} is too few to give a share.",
        "pt-BR": "Só {cards} card(s) foram medidos; menos de {needed} é pouco demais para dar uma "
                 "proporção."},
    "usable": {
        "en": "{usable} of {cards} cards had a usable prediction ({pct}%).",
        "pt-BR": "{usable} de {cards} cards tiveram uma previsão utilizável ({pct}%)."},
    "changed": {
        "en": "{missed} of {known} cards with a usable prediction changed a path nobody predicted "
              "({pct}%).",
        "pt-BR": "{missed} de {known} cards com previsão utilizável mudaram um caminho que "
                 "ninguém previu ({pct}%)."},
    "changed.none": {
        "en": "No card with a usable prediction has a recorded change yet, so no share is given.",
        "pt-BR": "Nenhum card com previsão utilizável tem uma mudança registrada ainda, então "
                 "nenhuma proporção é dada."},
    "idle": {
        "en": "For {pct}% of the time cards waited for a lane ({idle} of {wait}), the lane was "
              "free and a card was held only because its paths overlapped a running card's.",
        "pt-BR": "Em {pct}% do tempo em que cartões esperaram por uma fila ({idle} de {wait}), a "
                 "fila estava livre e um cartão ficou retido apenas porque seus caminhos se "
                 "sobrepunham aos de um cartão em execução."},
    "idle.none": {
        "en": "No card waited for a lane in the recorded time, so no share is given.",
        "pt-BR": "Nenhum cartão esperou por uma fila no tempo registrado, então nenhuma proporção "
                 "é dada."},
    "label.title": {"en": "What the overlap hold did — from the card record",
                    "pt-BR": "O que a retenção por sobreposição fez — do registro dos cards"},
    "label.usable": {"en": "cards with a usable prediction",
                     "pt-BR": "cards com previsão utilizável"},
    "label.changed": {"en": "changed a path nobody predicted",
                      "pt-BR": "mudaram um caminho não previsto"},
    "label.idle": {"en": "wait with a free lane for an overlap",
                   "pt-BR": "espera com fila livre por sobreposição"},
    "label.cards": {"en": "cards measured", "pt-BR": "cards medidos"},
}
