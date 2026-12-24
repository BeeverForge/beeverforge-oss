"""WHAT THE PLATFORM SAYS TO A PERSON ABOUT AN ACT: before it, the question under the reply; after
it, the line beside the reply (#1276, ADR-0061).

THE QUESTION IS MADE FROM THE ENTRY THAT WILL BE PERFORMED, and from nothing else (`question`). A
tool hands over the entry and no sentence, so what a person reads and what their yes does cannot
come apart: they are the same record, said and done.

EVERY SENTENCE IN THE PERSON'S LANGUAGE. A tool answers the role in English; the line a person
reads of an act comes from one table with a row for every kind of act a tool records (`did`), which
a test holds against the kinds read from the code. Six kinds were in no table, and a person who
writes Portuguese read "REQ-0021 was withdrawn on the word of ana".
"""

from __future__ import annotations

import logging

log = logging.getLogger("beeverforge.roles")

_SAID = {
    "en": {
        "all": "One yes does all {n}, in this order; a no drops them all.",
        "proposed": "YOUR MESSAGE DID NOT ASK FOR THIS: the proposal is mine, and it is recorded "
                    "as mine, with your yes.",
        "stays": "{card}, which stays, is “{title}”.",
        "busy": "It was not done: the product's documents were being written at that moment. "
                "Nothing is waiting; ask again.",
        "cut": "Your yes was taken, and I was interrupted while doing it. I have not done it "
               "again.",
        "correct": "{card} will say this from now on:{changes}\n\nWhat it says today stays in a "
                   "comment on the card. Confirm?",
        "title": "\n\nTitle: {text}", "objective": "\n\nObjective: {text}",
        "criteria": "\n\nIt is done when:\n{text}", "out_of_scope": "\n\nOut of scope:\n{text}",
        "proof": "{must} (proven by: {proof})", "nothing": "- nothing said",
        "tests": "I will run the project's checks for {card} now.",
        "release": "{card} goes to production now, in front of everyone who uses the product. "
                   "Confirm?",
        "hold_release": "{card} does not go to production, and it is recorded that it is not "
                        "right yet. Confirm?",
        "resume": "{card} goes back to work with this instruction:\n\n"
                  "> {text}{criteria}\n\nConfirm?",
        "reopen": "It is recorded of {on}: “{was}”. I take that back and open the question "
                  "again{why}. Confirm?",
        "reopened": "The question is open again: does {on} work?",
        "operators_only": "In this project, choosing for a stopped card or ending its work is the "
                          "operators'.",
        "outside": "I close this as done: “{text}”.{card} Confirm?",
        "proposal.replaces": "YOUR YES ALSO PUTS REQ-{n:04d} “{title}” OUT OF FORCE: this one "
                             "takes its place.{agreed} Its text and its history stay stored."
                             "{cards}",
        "proposal.replaces.agreed": " It is agreed today, and stops being defended.",
        "proposal.replaces.cards": " Its open cards are not closed: {cards}. They follow the new "
                                   "one, and what is written on them stays as it is.",
        "proposal.replaces.unread": " I could not read just now which open cards it has.",
        "confirm": "Confirm?",
        "agreed": "REQ-{n:04d} “{title}” is written down and agreed, on your word.",
        "written": "REQ-{n:04d} “{title}” is written down and is NOT agreed yet: {why}",
        "requested": "REQ-{n:04d} “{title}” is written down as your request. It is not agreed, "
                     "and nothing is built until one of these agrees: {who}.",
        "revised": "REQ-{n:04d} “{title}” has its new text; it is not agreed, and nothing is "
                   "built from it.",
        "cards": "On the board: {cards}.",
        "cards.none": "It has no cards yet, so nothing is being built.",
        "cards.not": "Its cards were NOT written: {why}",
        "card.not": "NOT written: “{title}”{why}.",
        "card.stuck": "it is built on “{title}”, which was not written",
        "cards.refused": "the cards were checked again as they were being written, and were "
                         "refused",
        "fault": "The problem is filed as {card}, with your words.",
        "fault.there": "The problem was filed already, as {card}.",
        "fault.not": "The problem was NOT filed: {why}",
        "unanswered": "what keeps the product's records did not answer. Ask me for them again in "
                      "a few minutes.",
        "unseen": "I could not see whether {what}: what keeps the product's records did not "
                  "answer. Ask me how it stands in a few minutes.",
        "unseen.cards": "its cards were written", "unseen.queue": "they went in the queue",
        "unseen.fault": "the problem was filed",
        "unseen.release": "the question of {on} is closed by it",
        "fault.what": "Tell me what is wrong with it, and I file the problem.",
        "fault.theirs": "Only whoever the delivery was for, or {who}, files the problem.",
        "works": "{on} is closed as working.", "does_not_work": "{on} is closed as NOT working.",
        "gone": "That question is not open any more: somebody answered it. Nothing was written.",
        "told": "You are told here when {cards} is delivered.",
        "told.pass": "You are told here when the pass ends.",
        "told.others": "Whoever asked for {cards} is told when it is delivered, where they asked.",
        "told.nobody": "Nobody is told by itself when {cards} is delivered: nobody is recorded as "
                       "having asked for it.",
        "asked": "I need one answer from you: {text}",
        "showing.ends": "“{title}”, which I put in front of you here, waits for your yes until "
                        "{until}. After that nothing is lost: ask me to show it again, and it "
                        "comes back word for word.",
        "showing.ended": "“{title}”, which I put in front of you here, stopped waiting for your "
                         "yes at {until}. Nothing of it was done and nothing is lost: ask me to "
                         "show it again, and it comes back word for word.",
        "put.back": "tell me to put it back.",
        "cards.wait": "Nothing of it is built until you say so.",
        "short.rules.1": "{n} rule", "short.rules.n": "{n} rules",
        "handed": "I hand this to the Tech Lead, who prepares the work:\n\n> {said}",
        "handed.done": "The Tech Lead has it: the work is being prepared, and it is put in the "
                       "queue when it is ready.",
        "prepared": "The work is being prepared. It takes a few minutes, and I tell you here when "
                    "it is ready. Nothing new of it starts until you say so.",
        "prepared.build": "The work is being prepared. It takes a few minutes, and I tell you "
                          "here when it is ready: it is put in the queue.",
        "prepared.not_started": "The work for REQ-{n:04d} was NOT started: {why} The requirement "
                                "stands, and the work is still to do. Ask me to prepare it again "
                                "and I will.",
        "prepared.running": "The work for REQ-{n:04d} is already being prepared: I did not start "
                            "another.",
        "prepared.waits": "The work for REQ-{n:04d} waits for the product's code to be there; it "
                          "is prepared when it is.",
        "stands.withdrawn": "REQ-{n:04d} “{title}” was withdrawn while its work was being "
                            "written, so nothing of it is built{taken}.",
        "stands.replaced": "REQ-{n:04d} “{title}” was replaced while its work was being written, "
                           "so nothing of the old text is built{taken}.",
        "stands.changed": "REQ-{n:04d} “{title}” changed while its work was being written, so "
                          "nothing of the old text is built{taken}: ask me to prepare the work of "
                          "the new text.",
        "stands.taken": " (what was already written was taken out)",
        "prepared.failed": "Preparing the work for “{title}” did not finish. What was written "
                           "stays. {who} If you want, ask me to prepare it again.",
        "prepared.told": "The people who run the factory were told, and have it.",
        "prepared.untold": "I could not reach the people who run the factory: nobody has it yet, "
                           "so tell them.",
        "handed.failed": "Writing the work for what you asked did not finish. What was written "
                         "stays. {who} If you want, ask me again.",
    },
    "pt-BR": {
        "all": "Um sim faz as {n}, por esta ordem; um não deixa cair todas.",
        "proposed": "A SUA MENSAGEM NÃO PEDIU ISTO: a proposta é minha, e fica registrada como "
                    "minha, com o seu sim.",
        "stays": "O {card}, que fica, é “{title}”.",
        "busy": "Não foi feito: os documentos do produto estavam sendo escritos nesse momento. "
                "Nada ficou à espera; peça outra vez.",
        "cut": "O seu sim foi recebido, e fui interrompido enquanto o cumpria. Não o fiz outra "
               "vez.",
        "correct": "O {card} passa a dizer isto:{changes}\n\nO que ele diz hoje fica num "
                   "comentário no próprio cartão. Confirma?",
        "title": "\n\nTítulo: {text}", "objective": "\n\nObjetivo: {text}",
        "criteria": "\n\nEstá pronto quando:\n{text}",
        "out_of_scope": "\n\nFora do escopo:\n{text}",
        "proof": "{must} (provado por: {proof})", "nothing": "- nada dito",
        "tests": "Vou executar agora as verificações do projeto para o {card}.",
        "release": "O {card} vai agora para produção, para todos os que usam o produto. "
                   "Confirma?",
        "hold_release": "O {card} não vai para produção, e fica registrado que ainda não está "
                        "certo. Confirma?",
        "resume": "O {card} volta ao trabalho com esta instrução:\n\n"
                  "> {text}{criteria}\n\nConfirma?",
        "reopen": "Está registrado sobre o {on}: “{was}”. Retiro isso e abro a pergunta outra "
                  "vez{why}. Confirma?",
        "reopened": "A pergunta está aberta outra vez: o {on} funciona?",
        "operators_only": "Neste projeto, escolher por um cartão parado ou encerrar o trabalho "
                          "dele cabe aos operadores.",
        "outside": "Fecho isto como feito: “{text}”.{card} Confirma?",
        "proposal.replaces": "O SEU SIM TAMBÉM TIRA DE VIGOR O REQ-{n:04d} “{title}”: este fica no "
                             "lugar dele.{agreed} O texto e o histórico dele continuam guardados."
                             "{cards}",
        "proposal.replaces.agreed": " Hoje ele está aprovado, e deixa de ser defendido.",
        "proposal.replaces.cards": " Os cartões abertos dele não são fechados: {cards}. Passam a "
                                   "seguir o novo, e o que está escrito neles fica igual.",
        "proposal.replaces.unread": " Não consegui ler agora que cartões abertos ele tem.",
        "confirm": "Confirma?",
        "agreed": "O REQ-{n:04d} “{title}” está escrito e aprovado, com a sua palavra.",
        "written": "O REQ-{n:04d} “{title}” está escrito e ainda NÃO foi aprovado: {why}",
        "requested": "O REQ-{n:04d} “{title}” está escrito como pedido seu. Não está "
                     "aprovado, e nada se constrói enquanto uma destas pessoas não aprovar: {who}.",
        "revised": "O REQ-{n:04d} “{title}” tem o texto novo; não está aprovado e nada se constrói "
                   "a partir dele.",
        "cards": "No quadro: {cards}.",
        "cards.none": "Ainda não tem cartões, por isso nada está sendo construído.",
        "cards.not": "Os cartões dele NÃO foram escritos: {why}",
        "card.not": "NÃO escrito: “{title}”{why}.",
        "card.stuck": "depende de “{title}”, que não foi escrito",
        "cards.refused": "os cartões foram verificados outra vez ao serem escritos, e foram "
                         "recusados",
        "fault": "O problema ficou registrado como {card}, com as suas palavras.",
        "fault.there": "O problema já estava registrado, como {card}.",
        "fault.not": "O problema NÃO ficou registrado: {why}",
        "unanswered": "o que guarda os registros do produto não respondeu. Peça-me de novo daqui a "
                      "alguns minutos.",
        "unseen": "Não consegui ver se {what}: o que guarda os registros do produto não respondeu. "
                  "Pergunte-me daqui a alguns minutos como está.",
        "unseen.cards": "os cartões dele foram escritos", "unseen.queue": "entraram na fila",
        "unseen.fault": "o problema ficou registrado",
        "unseen.release": "a pergunta do {on} ficou fechada com isso",
        "fault.what": "Diga o que está errado, e eu registro o problema.",
        "fault.theirs": "Só quem pediu a entrega, ou {who}, pode registrar o problema.",
        "works": "{on} fica fechado: funciona.",
        "does_not_work": "{on} fica fechado: NÃO funciona.",
        "gone": "Essa pergunta já não está aberta: alguém respondeu. Nada foi escrito.",
        "told": "O aviso chega aqui quando {cards} for entregue.",
        "told.pass": "O aviso chega aqui quando a passada terminar.",
        "told.others": "Quem pediu {cards} é avisado quando for entregue, onde pediu.",
        "told.nobody": "Ninguém é avisado automaticamente quando {cards} for entregue: "
                       "ninguém está registrado como tendo pedido.",
        "asked": "Preciso de uma resposta sua: {text}",
        "showing.ends": "A proposta “{title}”, mostrada aqui, espera pelo seu sim até às {until}. "
                        "Depois disso nada se perde: peça para ver de novo, e ela volta palavra "
                        "por palavra.",
        "showing.ended": "A proposta “{title}”, mostrada aqui, deixou de esperar pelo seu sim às "
                         "{until}. Nada dela foi feito e nada se perdeu: peça para ver de novo, e "
                         "ela volta palavra por palavra.",
        "put.back": "diga-me para repor.",
        "cards.wait": "Nada disto é construído até você pedir.",
        "short.rules.1": "{n} regra", "short.rules.n": "{n} regras",
        "handed": "Passo isto ao Tech Lead, que prepara o trabalho:\n\n> {said}",
        "handed.done": "O Tech Lead já tem isto: o trabalho está sendo preparado, e entra "
                       "na fila quando estiver pronto.",
        "prepared": "O trabalho está sendo preparado. Leva alguns minutos, e eu aviso aqui quando "
                    "estiver pronto. Nada de novo dele começa até você pedir.",
        "prepared.build": "O trabalho está sendo preparado. Leva alguns minutos, e eu aviso aqui "
                          "quando estiver pronto: ele entra na fila.",
        "prepared.not_started": "O trabalho do REQ-{n:04d} NÃO começou a ser preparado: {why} O "
                                "requisito continua valendo, e o trabalho ainda está por fazer. "
                                "Peça-me para prepará-lo de novo e eu preparo.",
        "prepared.running": "O trabalho do REQ-{n:04d} já está sendo preparado: não comecei "
                            "outro.",
        "prepared.waits": "O trabalho do REQ-{n:04d} espera o código do produto existir; ele é "
                          "preparado quando existir.",
        "stands.withdrawn": "O REQ-{n:04d} “{title}” foi retirado enquanto o trabalho dele era "
                            "escrito, por isso nada dele é construído{taken}.",
        "stands.replaced": "O REQ-{n:04d} “{title}” foi substituído enquanto o trabalho dele era "
                           "escrito, por isso nada do texto antigo é construído{taken}.",
        "stands.changed": "O REQ-{n:04d} “{title}” mudou enquanto o trabalho dele era escrito, por "
                          "isso nada do texto antigo é construído{taken}: peça-me para preparar o "
                          "trabalho do texto novo.",
        "stands.taken": " (o que já estava escrito foi tirado)",
        "prepared.failed": "Preparar o trabalho de “{title}” não terminou. O que foi escrito "
                           "continua lá. {who} Se quiser, peça-me para preparar de novo.",
        "prepared.told": "As pessoas que cuidam da fábrica foram avisadas, e estão com isso.",
        "prepared.untold": "Não consegui avisar as pessoas que cuidam da fábrica: ninguém está "
                           "com isso ainda, então avise-as.",
        "handed.failed": "Escrever o trabalho do que você pediu não terminou. O que foi escrito "
                         "continua lá. {who} Se quiser, peça-me de novo.",
    },
}


def say(key: str, language, **given) -> str:
    """One of the door's own sentences for a person, in the language of the conversation."""
    from beeverforge.product.voice import _pick

    return _pick(_SAID, language)[key].format(**given)


# ── after: what was done, in one line ───────────────────────────────────────────────────────────

#: A ROW FOR EVERY KIND OF ACT A TOOL RECORDS, in every language: a test reads the kinds from the
#: code and fails on one that is missing.
DID = {
    "en": {"draft": "{on} was written.", "accept": "{on} was agreed.",
           "agreed": "{on} was written and agreed.", "started": "{on} was handed to the Tech Lead.",
           "decision": "A decision was written into {on}.", "queue": "{on} was put in the queue.",
           "unqueue": "{on} was taken out of the queue, back in the backlog.",
           "forgot": "{on} was taken out of what is kept.",
           "close": "{on} was closed.", "correct": "{on} was corrected.",
           "waits": "What {on} waits for was written.", "align": "{on} follows its requirement.",
           "breakdown": "{on} was written.", "defect": "{on} was written.",
           "ticket": "{on} was written.",
           "fact": "It was written in the product's record, for whoever builds or answers.",
           "noted": "It was kept on your card: “{why}”.",
           "acceptance": "{on} was recorded as answered.",
           "release": "Your answer about putting {on} in production was recorded.",
           "hold_release": "{on} was recorded as not ready for production.",
           "tl_answer": "The answer about {on} was given to the Tech Lead.",
           "supersede": "{on} was marked as replaced.",
           "drop": "{on} was withdrawn.", "instruct": "Your instruction was written on {on}.",
           "adjust": "{on} went back for another pass.", "resume": "{on} went back to work.",
           "choose": "{on} goes on with your choice.",
           "set_aside": "The work on {on} was ended without delivering it.",
           "reorder": "{on} was placed in the order.",
           "manual_verify": "{on} will be checked by hand.",
           "accept_change": "{on} was recorded as what you asked for.",
           "file": "{on} was filed in the product's documents.",
           "cite": "The documents were listed on {on}.", "tests": "The checks of {on} are running.",
           "reopen": "The question whether {on} works is open again.",
           "report": "The operators were told.",
           "outside": "What somebody outside has to do is on the list.",
           "outside_done": "What somebody outside had to do was closed as done.",
           "question": "The question is kept until you answer it.",
           "cards": "{on} was written.", "notice": "The operators were told.",
           "handed": "The work was handed over: it is being prepared.",
           "handed_kept": "The work is kept, and is handed over again within the hour.",
           "handed_let_go": "The work was not handed over.",
           "take_back": "It was taken back before it began: it ended there.",
           "take_back_begun": "It had begun: what could be stopped was stopped, and the rest "
                              "cannot be.",
           "prepare": "The work for {on} is being prepared.",
           "_other": "{on}: done.",
           "_unchanged": "{on} was there already: nothing was written.",
           "_failed": "{on} did not go through.", "_why": "{on} did not go through: {why}",
           "_no_permission": "✗ Not allowed to {what} in this product.",
           "_refused": "✗ Not done{on}"},
    "pt-BR": {"draft": "{on} foi escrito.", "accept": "{on} foi aprovado.",
              "agreed": "{on} escrito e aprovado.", "started": "{on} entregue ao Tech Lead.",
              "decision": "Uma decisão foi escrita em {on}.", "queue": "{on} entrou na fila.",
              "unqueue": "{on} saiu da fila e voltou ao backlog.",
              "forgot": "{on} foi retirado do que está guardado.",
              "close": "{on} foi fechado.", "correct": "{on} foi corrigido.",
              "waits": "Ficou escrito do que {on} espera.",
              "align": "{on} segue o seu requisito.",
              "breakdown": "{on} foi escrito.", "defect": "{on} foi escrito.",
              "ticket": "{on} foi escrito.",
              "fact": "Ficou escrito no registro do produto, para quem constrói ou responde.",
              "noted": "Ficou guardado na sua ficha: “{why}”.",
              "acceptance": "{on} foi registrado como respondido.",
              "release": "A sua resposta sobre pôr {on} em produção ficou registrada.",
              "hold_release": "{on} ficou registrado como ainda não pronto para produção.",
              "tl_answer": "A resposta sobre {on} foi entregue ao Tech Lead.",
              "supersede": "{on} ficou marcado como substituído.",
              "drop": "{on} foi retirado.", "instruct": "A sua instrução foi escrita em {on}.",
              "adjust": "{on} voltou para mais uma passada.", "resume": "{on} voltou ao trabalho.",
              "choose": "{on} continua com a sua escolha.",
              "set_aside": "O trabalho em {on} foi encerrado sem entrega.",
              "reorder": "{on} foi colocado na ordem.",
              "manual_verify": "{on} será verificado à mão.",
              "accept_change": "{on} ficou registrado como o que você pediu.",
              "file": "{on} foi arquivado nos documentos do produto.",
              "cite": "Os documentos ficaram listados em {on}.",
              "tests": "As verificações de {on} começaram.",
              "reopen": "A pergunta sobre se {on} funciona está aberta outra vez.",
              "report": "Os operadores foram avisados.",
              "outside": "O que alguém de fora tem de fazer está na lista.",
              "outside_done": "O que alguém de fora tinha de fazer foi fechado como feito.",
              "question": "A pergunta fica guardada até você responder.",
              "cards": "{on} foi escrito.", "notice": "Os operadores foram avisados.",
              "handed": "O trabalho foi entregue: está sendo preparado.",
              "handed_kept": "O trabalho está guardado e é entregue de novo dentro de uma hora.",
              "handed_let_go": "O trabalho não foi entregue.",
              "take_back": "Foi retirado antes de começar: acabou aí.",
              "take_back_begun": "Já tinha começado: o que podia ser parado foi parado, e o resto "
                                 "não pode ser.",
              "prepare": "O trabalho do {on} está sendo preparado.",
              "_other": "{on}: feito.",
              "_unchanged": "{on} já estava lá: nada foi escrito.",
              "_failed": "{on} não passou.", "_why": "{on} não passou: {why}",
              "_no_permission": "✗ Sem permissão para {what} neste produto.",
              "_refused": "✗ Não ficou feito{on}"},
}


#: What a person may not do here, by the key a tool names: the role's sentence (English) and the
#: receipt's, in each language. The conversation is the same for everybody; the act is what stops.
PERMISSIONS = {
    "en": {
        "agree": "agree to changes of requirements",
        "change_card": "change cards",
        "order": "change the order of the work",
        "decide": "change what was agreed",
        "close": "close cards",
        "hand_over": "hand work to the Tech Lead",
        "replace": "mark requirements as replaced",
        "prepare": "prepare the work of requirements",
        "queue": "put cards in the queue",
        "checks": "run the checks of cards",
        "withdraw": "withdraw requirements",
        "write": "write requirements",
        "cards": "write cards",
        "fact": "write facts into the record",
    },
    "pt-BR": {
        "agree": "concordar com mudanças de requisitos",
        "change_card": "mudar cartões",
        "order": "mudar a ordem do trabalho",
        "decide": "mudar o que foi combinado",
        "close": "fechar cartões",
        "hand_over": "passar trabalho ao Tech Lead",
        "replace": "marcar requisitos como substituídos",
        "prepare": "preparar o trabalho de requisitos",
        "queue": "pôr cartões na fila",
        "checks": "correr as verificações de cartões",
        "withdraw": "retirar requisitos",
        "write": "escrever requisitos",
        "cards": "escrever cartões",
        "fact": "escrever fatos no registro",
    },
}
_MARK = "NO PERMISSION"


def no_permission(key: str) -> str:
    """The tool's refusal, for the role: short, and the key the receipt says it by."""
    en = PERMISSIONS["en"].get(key, key)
    return f"{_MARK} [{key}]: this person is not allowed to {en} in this product. Nothing was done."


def did(act, language) -> str:
    """One act, in the person's language: the tools write for the role, in English, and this is
    what a person reads of what was done. `Act.why` is in THEIR language: the reason an act was not
    written (an executor's own sentence), or what was kept of them, which they read and can correct;
    an act that has none is said without it, never in the tool's English."""
    from beeverforge.product.voice import _pick

    table = _pick(DID, language)
    on = act.on or "-"
    if act.act == "refused" and _MARK in str(act.why):
        key = str(act.why).split("[", 1)[-1].split("]", 1)[0]
        pt = str(language or "").lower().startswith("pt")
        what = PERMISSIONS["pt-BR" if pt else "en"].get(key, key)
        return table["_no_permission"].format(what=what)
    if act.act == "refused":
        # THE REASON IS THE TOOL'S ENGLISH, which the role read and tells in its own words: the
        # receipt says only what was not done, in the person's language
        return table["_refused"].format(on=f": {act.on}" if act.on else "")
    if act.unchanged:
        return table["_unchanged"].format(on=on)
    if not act.written:
        why = " ".join(str(getattr(act, "why", "") or "").split())[:200]
        return table["_why"].format(on=on, why=why) if why else table["_failed"].format(on=on)
    if act.act not in table:
        # NEVER THE REPLY LOST FOR A LINE BESIDE IT: an act with no row is said shortly, and named
        log.warning("BEEVERFORGE_ROLE_ACT_WITHOUT_A_SENTENCE act=%s", act.act)
    return table.get(act.act, table["_other"]).format(on=on, why=getattr(act, "why", "") or "")
