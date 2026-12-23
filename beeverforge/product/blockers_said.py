"""What the list of everything that holds a product's work says (`product/blockers.py`), in every
language the platform speaks: what is stopped, who acts, what each act is called and asks, and what
could not be read. European Portuguese is read from the Portuguese table (`voice._pick`)."""

from __future__ import annotations

SAID = {
    "en": {
        "you": "You",
        "factory": "The factory",
        "tech_lead": "The Tech Lead",
        "operators": "the factory's operators",
        "approvers": "a product admin",
        "requirement": "Requirement {n}",
        "tries_at": "It tries again by itself at {at}.",
        "tries": "It tries again by itself.",
        "trying": "It is trying again now.",
        "until": "If it still fails at {at}, it goes to the factory's operators.",
        "answered": "It was answered, and goes back to work by itself in the next minutes.",
        "forward": "Something in {project} needs you: {what}. {why}",
        "said": {
            "head": "What is holding work now: {parts}.",
            "you": "{n} for you",
            "handled": "{n} being handled by the factory",
            "others": "{n} waiting for somebody else",
            "nothing": "Nothing is blocked.",
            "nothing_read": "I found nothing blocked in what I could read.",
            "unread": "This may not be all of it. {what}",
        },
        "job": {
            "merge": "The change for {card} is ready and waits for its merge",
            "decision": "The work on {card} stopped to ask a question",
            "review_unread": "what its review found could not be read just now",
            "approval": "{card} waits for the approval to go to production",
            "approval_why": "It is ready, and only a person puts it in front of the users.",
            "rate_limit": "The work on {card} waits for the model service's usage limit",
            "wedged": "The work on {card} is stuck: it runs and nothing moves it",
            "wedged_why": "It has run for hours with nothing left that can move it on.",
            "impediment": "The work on {card} stopped",
            "no_service": "The work on {card} waits for a service that did not answer",
            "again": "The work on {card} stopped, and the factory runs it once more",
            "turn": "{card} was answered and waits for a place to go on",
            "turn_next": "It takes the next place free, before any new card.",
            "base": "The Tech Lead is bringing what went in meanwhile into the change for {card}",
            "settling": "The Tech Lead is settling what the review found in the change for {card}",
            "back_to_merge": "The change comes back to its merge when that is done.",
            "looking": "The work on {card} stopped, and the Tech Lead is looking at it",
            "looking_merge": "The change for {card} does not go in by itself, and the Tech Lead is "
                             "looking at it",
            "looking_next": "Nobody has to do anything: a person is asked only if it cannot settle "
                            "it, by {at} at the latest if it says nothing.",
            "lead_tried": "What the Tech Lead found and tried: {tried}",
            "tried": "The factory tried {n} times, and it did not pass by itself.",
            "ran_again": "The factory already ran it again once, and it stopped again.",
            "settled_no_more": "The Tech Lead already had it corrected once, and this is what is "
                               "still left.",
        },
        "asked": {
            "what": "{subject} waits for an answer",
            "theirs": "A question about it was put to {who}.",
            "on_the_card": "A question about it was put to {who}, on the card.",
            "forward": "{subject} waits for your answer to the question the Tech Lead put to you.",
            "changed": ("The card was corrected since, or just before, and may say it already: "
                        "read it first."),
        },
        "by_hand": {
            "what": "{subject} cannot start until a person accepts verifying it by hand",
            "why": ("A criterion is verified by a person, not by a check: {criteria}. Only {who} "
                    "can accept that, and the card does not start before."),
            "the_card": "the card as a whole",
            "message": "I accept that {card} is verified by hand",
        },
        "unfiled": {
            "what": "{n} parts of requirement {req} are not cards yet",
            "what_one": "One part of requirement {req} is not a card yet",
            "what_named": "“{title}”, of requirement {req}, is not a card yet",
            # NEVER "MISSING": a part with no card may be in the product already, and the list was
            # told as what the product lacks
            "which": "With no card: {titles}.",
            "which_more": "With no card: {titles}, and {n} more.",
            "because": "It was not filed because: {cause}",
            "not_known": "Whether the product already does it is not known from here.",
            "decided": "Decided on that requirement: {decisions}.",
            "no_card": "Cards wait for “{title}”, and no card has that name",
            "which_one": "Cards wait for “{title}”, and more than one card has that name: {cards}",
            "could_be": "Cards of that requirement that could be it: {cards}.",
        },
        "queue": {
            "withdrawn": "{n} cards of the queue wait for {card}, which was closed without being "
                         "delivered",
            "withdrawn_one": "A card of the queue waits for {card}, which was closed without "
                             "being delivered",
            "missing": "{n} cards of the queue wait for {card}, which is not on the board",
            "missing_one": "A card of the queue waits for {card}, which is not on the board",
            "why": "Nothing that is coming ends this wait: somebody says what they wait for "
                   "instead, or that they wait for nothing.",
            "circle": "{n} cards wait for one another, so none of them can start",
            "circle_why": "The circle is {circle}. Somebody says that one of them does not wait.",
        },
        "left": {
            "what": "The work on {card} ended because nobody answered what it stopped on",
            "why": "What was done is kept, and an answer starts it again.",
        },
        "deploy": {
            "what": "The change for {card} is merged and not delivered: its deploy failed, or was "
                    "not seen to finish",
            "why": "The people who run the factory have to look at that deploy.",
            "why_read": "{said} {where}",
            "next": "The factory delivers it by itself as soon as a later deploy has it.",
            "lead_what": "The change for {card} is merged, its deploy did not go green, and the "
                         "Tech Lead is looking at it",
            "unconfirmed_what": "The change for {card} is merged and not delivered: nothing "
                                "confirmed its deploy, and nothing is checking it now",
            "unconfirmed_why": "Its deploy check ended without an answer. The factory reads the "
                               "pipeline again every hour and delivers the card by itself as soon "
                               "as a later deploy has the change; the people who run the factory "
                               "can read it again at once.",
        },
        "notice": {
            "what": "The factory's operators were told of something only they can fix, and have "
                    "not answered",
            "what_card": "The factory's operators were told of something only they can fix on "
                         "{card}, and have not answered",
            "why": "What they were told is in their inbox.",
            "now": "As of now: {states}.",
            "changed": "Since it was raised: {changes}.",
            "old": "The card states quoted below are from when it was raised, not from now.",
            "state_closed": "closed", "state_open": "open", "state_in": "in {column}",
            "over_closed": "its card is closed", "over_moves": "its card is being worked on again",
            "is": "{card} is {state}", "was_now": "{card} was {was} and is now {now}",
            "rested": "it rested on {card} being {was}; {card} is now {now}",
        },
        "problem": {
            "what": "The factory cannot do its part: {what}",
            "why": "Only the people who run the factory can fix it.",
            "next": "It leaves this list by itself the next time it works.",
        },
        "outside": {
            "what": "Somebody outside has to do this: {what}",
            "who": "somebody outside the factory",
            "where": "Where: {where}.",
            "asked": "Asked {n} time(s), last on {at}.",
            "please": "For {project} to go on, this has to be done: {what}.",
            "holds_card": "Card {card} is stopped until then.",
            "holds_requirement": "Requirement {n} is stopped until then.",
            "tell": "Please tell us when it is done.",
            "new": "I wrote down what {who} has to do, and it stays in the list of what is holding "
                   "work until somebody says it is done. The text to send: “{forward}”",
            "there": "That is already in the list of what is holding work. The text to send: "
                     "“{forward}”",
            "done": "It is done, and it left the list: {what}.",
            "instruction": "What was missing outside is done: {what}. Go on from there.",
            "at_merge": "Card {card} waits at its merge, so its pull request is read again as it "
                        "stands now, and the project's merge policy decides on it.",
            "at_approval": "Card {card} now waits only on its production approval, which a "
                           "person with that right gives: approve or reject.",
            "at_wedged": "Nothing left can advance the work on card {card}: an operator stops it, "
                         "and it can then go back to the queue.",
            "again": "It is dated today. The text to send: “{forward}”",
            "gone": "Nothing is waiting under that name: somebody may have closed it already.",
            "denied": "Saying that it is done sends stopped work back, so it is for a product "
                      "admin or an operator to say.",
            "not_recorded": "I could not write that down just now, so nothing was recorded. Try "
                            "again in a moment.",
            "somebody": "somebody",
            "history_open": "The request to {who} about {card} ({what}) was recorded on {since} "
                            "by {by} and still waits.",
            "history_done": "The request to {who} about {card} ({what}) was recorded on {since} "
                            "by {by} and marked done on {done_at} by {done_by}.",
        },
        "act": {"merge": "Merge it", "adjust": "Ask for a change", "release": "Put in production",
                "stop": "Stop it", "resume": "Send it back to work", "skip": "Give it up",
                "choose": "Choose", "break_down": "Create the missing parts",
                "correct": "Say what {card} waits for", "recheck": "Look at the deploy again",
                "resolved": "It is solved", "not_ours": "It is not the factory's to solve",
                "done": "It is done", "ask_again": "Ask again",
                "accept_by_hand": "Accept verifying it by hand"},
        "confirm": {
            "merge": "The change goes into the project as it is. Merge it?",
            "release": "It goes in front of the product's users, with your approval. Release it?",
            "stop": "The work on this card ends and the card goes back. Stop it?",
            "skip": "The factory gives this attempt up and takes the next card. Give it up?",
            "choose": "The work goes on with this answer. Is it right?",
            "break_down": "The factory looks at the requirement again and creates the cards that "
                          "are missing. Do it?",
            "recheck": "The factory reads that deploy again, and changes nothing. Do it?",
            "resolved": "Whoever raised it is told that it is solved. Is it?",
            "not_ours": "Whoever raised it is told that it is not the factory's to solve. Is "
                        "that right?",
            "done": "It leaves this list with your name, and the card it held goes back to work. "
                    "Was it done?",
            "ask_again": "It is dated today, and you get the text to send again. Ask again?",
            "accept_by_hand": "The Tech Lead asks you to confirm it in the conversation; once you "
                              "do, a person verifies it by hand and the card may start. Go on?",
        },
        "ask": {"adjust": "What has to change?", "resume": "What should it do now?",
                "correct": "Which cards does {card} wait for? Write their numbers, or none."},
        "unread": {
            "jobs": "The factory's engine could not be asked what is running.",
            "board": "The board could not be read.",
            "ledger": "The factory's record of what is open could not be read.",
            "asked": "The conversations that wait for an answer could not be read.",
            "unfiled": "The parts of the requirements that are not cards could not be read.",
            "on_the_card": "The questions put on the cards could not be read.",
            "by_hand": "Whether the cards that wait for an acceptance could all be read.",
            "parts": "The parts that cards wait for could not be read.",
            "queue": "What the cards of the queue wait for could not all be read.",
            "left": "The cards whose work ended with no answer could not be read.",
            "deploys": "The cards' record of their deploys could not be read.",
            "notices": "What the operators were told could not be read.",
            "problems": "The factory's own problem cards could not be read.",
            "repositories": "Whether the product's repositories answer could not be read.",
            "outside": "What somebody outside has to do could not be read.",
        },
    },
    "pt-BR": {
        "you": "Você",
        "factory": "A fábrica",
        "tech_lead": "O Tech Lead",
        "operators": "os operadores da fábrica",
        "approvers": "um administrador do produto",
        "requirement": "O requisito {n}",
        "tries_at": "Ela tenta de novo sozinha em {at}.",
        "tries": "Ela tenta de novo sozinha.",
        "trying": "Ela está tentando de novo agora.",
        "until": "Se ainda falhar em {at}, passa aos operadores da fábrica.",
        "answered": "Já foi respondido, e volta ao trabalho sozinho nos próximos minutos.",
        "forward": "Há algo em {project} à espera de resposta: {what}. {why}",
        "said": {
            "head": "O que segura o trabalho agora: {parts}.",
            "you": "{n} à sua espera",
            "handled": "{n} a cargo da fábrica",
            "others": "{n} à espera de outra pessoa",
            "nothing": "Nada está bloqueado.",
            "nothing_read": "Não encontrei nada bloqueado no que consegui ler.",
            "unread": "Isto pode não ser tudo. {what}",
        },
        "job": {
            "merge": "A mudança do {card} está pronta e espera pelo merge",
            "decision": "O trabalho no {card} parou para fazer uma pergunta",
            "review_unread": "o que a revisão encontrou não pôde ser lido agora",
            "approval": "O {card} espera pela aprovação para ir a produção",
            "approval_why": "Está pronto, e só uma pessoa o coloca diante dos usuários.",
            "rate_limit": "O trabalho no {card} espera pelo limite de uso do serviço do modelo",
            "wedged": "O trabalho no {card} está preso: roda e nada o faz avançar",
            "wedged_why": "Ele roda há horas e não resta nada que o faça avançar.",
            "impediment": "O trabalho no {card} parou",
            "no_service": "O trabalho no {card} espera por um serviço que não respondeu",
            "again": "O trabalho no {card} parou, e a fábrica o executa mais uma vez",
            "turn": "O {card} foi respondido e espera uma vaga para continuar",
            "turn_next": "Ele ocupa a próxima vaga livre, antes de qualquer cartão novo.",
            "base": "O Tech Lead está trazendo para a mudança do {card} o que entrou nesse meio "
                    "tempo",
            "settling": "O Tech Lead está resolvendo o que a revisão encontrou na mudança do "
                        "{card}",
            "back_to_merge": "A mudança volta ao seu merge quando isso terminar.",
            "looking": "O trabalho no {card} parou, e o Tech Lead está cuidando",
            "looking_merge": "A mudança do {card} não entra sozinha, e o Tech Lead está olhando "
                             "para ela",
            "looking_next": "Ninguém precisa fazer nada: uma pessoa só é chamada se ele não "
                            "conseguir resolver, no máximo até {at} se ele não disser nada.",
            "lead_tried": "O que o Tech Lead encontrou e tentou: {tried}",
            "tried": "A fábrica tentou {n} vezes, e não passou sozinho.",
            "ran_again": "A fábrica já o executou de novo uma vez, e ele parou outra vez.",
            "settled_no_more": "O Tech Lead já mandou corrigir uma vez, e isto é o que ainda "
                               "falta.",
        },
        "asked": {
            "what": "{subject} espera por uma resposta",
            "theirs": "Uma pergunta sobre isso foi feita a {who}.",
            "on_the_card": "Uma pergunta sobre isso foi feita a {who}, no cartão.",
            "forward": "{subject} espera pela sua resposta à pergunta do Tech Lead.",
            "changed": ("O cartão foi corrigido depois disto, ou pouco antes, e talvez já o diga: "
                        "leia-o primeiro."),
        },
        "by_hand": {
            "what": "{subject} não pode começar até uma pessoa aceitar verificá-lo à mão",
            "why": ("Um critério é verificado por uma pessoa, não por uma verificação: {criteria}. "
                    "Só {who} pode aceitar isso, e o cartão não começa antes."),
            "the_card": "o cartão como um todo",
            "message": "Aceito verificar {card} à mão",
        },
        "unfiled": {
            "what": "{n} partes do requisito {req} ainda não são cartões",
            "what_one": "Uma parte do requisito {req} ainda não é um cartão",
            "what_named": "“{title}”, do requisito {req}, ainda não é um cartão",
            "which": "Sem cartão: {titles}.",
            "which_more": "Sem cartão: {titles}, e mais {n}.",
            "because": "Não foi criado porque: {cause}",
            "not_known": "Se o produto já faz isto, não se sabe daqui.",
            "decided": "Decidido nesse requisito: {decisions}.",
            "no_card": "Há cartões à espera de “{title}”, e nenhum cartão tem esse nome",
            "which_one": "Há cartões à espera de “{title}”, e mais de um cartão tem esse nome: "
                         "{cards}",
            "could_be": "Cartões desse requisito que podem ser ele: {cards}.",
        },
        "queue": {
            "withdrawn": "{n} cartões da fila esperam pelo {card}, que foi fechado sem ser "
                         "entregue",
            "withdrawn_one": "Um cartão da fila espera pelo {card}, que foi fechado sem ser "
                             "entregue",
            "missing": "{n} cartões da fila esperam pelo {card}, que não está no quadro",
            "missing_one": "Um cartão da fila espera pelo {card}, que não está no quadro",
            "why": "Nada que esteja a caminho termina esta espera: alguém diz por que cartão "
                   "esperar no lugar, ou que não esperam por nenhum.",
            "circle": "{n} cartões esperam uns pelos outros, e por isso nenhum pode começar",
            "circle_why": "O círculo é {circle}. Alguém diz que um deles não espera.",
        },
        "left": {
            "what": "O trabalho no {card} terminou porque ninguém respondeu ao que o parou",
            "why": "O que foi feito está guardado, e uma resposta o retoma.",
        },
        "deploy": {
            "what": "A mudança do {card} já foi integrada e não foi entregue: o deploy falhou, ou "
                    "não foi visto terminar",
            "why": "Quem opera a fábrica tem de olhar esse deploy.",
            "why_read": "{said} {where}",
            "next": "A fábrica o entrega sozinha assim que um deploy seguinte a contiver.",
            "lead_what": "A mudança do {card} já foi integrada, o deploy dela não ficou verde, e o "
                         "Tech Lead está cuidando",
            "unconfirmed_what": "A mudança do {card} já foi integrada e não foi entregue: nada "
                                "confirmou o deploy dela, e nada o está verificando agora",
            "unconfirmed_why": "A verificação do deploy terminou sem resposta. A fábrica lê a "
                               "pipeline de novo a cada hora e entrega o cartão sozinha assim que "
                               "um deploy seguinte tiver a mudança; quem opera a fábrica pode "
                               "lê-la de novo agora.",
        },
        "notice": {
            "what": "Os operadores da fábrica foram avisados de algo que só eles resolvem, e ainda "
                    "não responderam",
            "what_card": "Os operadores da fábrica foram avisados de algo que só eles resolvem no "
                         "{card}, e ainda não responderam",
            "why": "O que lhes foi dito está na caixa de entrada deles.",
            "now": "Neste momento: {states}.",
            "changed": "Desde que foi levantado: {changes}.",
            "old": "Os estados de cartões citados abaixo são do momento em que foi levantado, não "
                   "de agora.",
            "state_closed": "fechado", "state_open": "aberto", "state_in": "em {column}",
            "over_closed": "o cartão dele está fechado",
            "over_moves": "o cartão dele está sendo trabalhado de novo",
            "is": "{card} está {state}", "was_now": "{card} estava {was} e agora está {now}",
            "rested": "assentava em {card} estar {was}; {card} está agora {now}",
        },
        "problem": {
            "what": "A fábrica não consegue fazer a parte dela: {what}",
            "why": "Só quem opera a fábrica resolve isso.",
            "next": "Sai desta lista sozinho na próxima vez que funcionar.",
        },
        "outside": {
            "what": "Alguém de fora tem de fazer isto: {what}",
            "who": "alguém de fora da fábrica",
            "where": "Onde: {where}.",
            "asked": "Pedido {n} vez(es), a última em {at}.",
            "please": "Para {project} continuar, é preciso fazer isto: {what}.",
            "holds_card": "O cartão {card} está parado até lá.",
            "holds_requirement": "O requisito {n} está parado até lá.",
            "tell": "Por favor, avise quando estiver feito.",
            "new": "Anotei o que {who} tem de fazer, e fica na lista do que segura o trabalho até "
                   "alguém dizer que está feito. O texto para enviar: “{forward}”",
            "there": "Isso já está na lista do que segura o trabalho. O texto para enviar: "
                     "“{forward}”",
            "done": "Está feito, e saiu da lista: {what}.",
            "instruction": "O que faltava lá fora está feito: {what}. Continue a partir daí.",
            "at_merge": "O cartão {card} espera no merge, então o pull request dele é lido de novo "
                        "como está agora, e a política de merge do projeto decide sobre ele.",
            "at_approval": "O cartão {card} agora só espera a aprovação para produção, que dá "
                           "quem tem esse direito: aprovar ou rejeitar.",
            "at_wedged": "Nada mais faz avançar o trabalho do cartão {card}: um operador o para, "
                         "e então ele pode voltar para a fila.",
            "again": "Ficou com a data de hoje. O texto para enviar: “{forward}”",
            "gone": "Nada espera com esse nome: alguém pode já ter fechado.",
            "denied": "Dizer que está feito manda de volta o trabalho parado, e por isso cabe a um "
                      "administrador do produto ou a um operador.",
            "not_recorded": "Não consegui anotar isso agora, e nada foi registrado. Tente de novo "
                            "daqui a pouco.",
            "somebody": "alguém",
            "history_open": "O pedido sobre {card} ({what}), dirigido a: {who}, foi registrado em "
                            "{since} por {by} e continua à espera.",
            "history_done": "O pedido sobre {card} ({what}), dirigido a: {who}, foi registrado em "
                            "{since} por {by} e marcado como feito em {done_at} por {done_by}.",
        },
        "act": {"merge": "Fazer o merge", "adjust": "Pedir uma mudança",
                "release": "Colocar em produção", "stop": "Parar", "resume": "Mandar continuar",
                "skip": "Desistir", "choose": "Escolher",
                "break_down": "Criar as partes que faltam",
                "correct": "Dizer por que cartão o {card} espera",
                "recheck": "Olhar o deploy de novo", "resolved": "Está resolvido",
                "not_ours": "Não é da fábrica resolver", "done": "Está feito",
                "ask_again": "Pedir de novo",
                "accept_by_hand": "Aceitar verificar à mão"},
        "confirm": {
            "merge": "A mudança entra no projeto como está. Fazer o merge?",
            "release": "Isso vai para os usuários do produto, com a sua aprovação. Colocar em "
                       "produção?",
            "stop": "O trabalho neste cartão termina e o cartão volta. Parar?",
            "skip": "A fábrica desiste desta tentativa e pega o próximo cartão. Desistir?",
            "choose": "O trabalho continua com esta resposta. Está certo?",
            "break_down": "A fábrica olha o requisito de novo e cria os cartões que faltam. "
                          "Criar?",
            "recheck": "A fábrica lê esse deploy de novo, e não muda nada. Olhar?",
            "resolved": "Quem levantou isto é avisado de que está resolvido. Está?",
            "not_ours": "Quem levantou isto é avisado de que não é da fábrica resolver. Está "
                        "certo?",
            "done": "Sai desta lista com o seu nome, e o cartão que segurava volta ao trabalho. "
                    "Foi feito?",
            "ask_again": "Fica com a data de hoje, e você recebe o texto para enviar de novo. "
                         "Pedir de novo?",
            "accept_by_hand": "O Tech Lead pede que você confirme na conversa; depois disso, uma "
                              "pessoa verifica à mão e o cartão pode começar. Continuar?",
        },
        "ask": {"adjust": "O que precisa mudar?", "resume": "O que ele deve fazer agora?",
                "correct": "Por quais cartões o {card} espera? Escreva os números, ou none."},
        "unread": {
            "jobs": "Não foi possível perguntar ao motor da fábrica o que está em andamento.",
            "board": "O quadro não pôde ser lido.",
            "ledger": "O registro da fábrica do que está em aberto não pôde ser lido.",
            "asked": "As conversas que esperam por uma resposta não puderam ser lidas.",
            "unfiled": "As partes dos requisitos que não são cartões não puderam ser lidas.",
            "on_the_card": "As perguntas feitas nos cartões não puderam ser lidas.",
            "by_hand": "Nem todos os cartões que esperam uma aceitação puderam ser lidos.",
            "parts": "As partes pelas quais os cartões esperam não puderam ser lidas.",
            "queue": "Nem tudo o que os cartões da fila esperam pôde ser lido.",
            "left": "Os cartões cujo trabalho terminou sem resposta não puderam ser lidos.",
            "deploys": "O registro dos deploys dos cartões não pôde ser lido.",
            "notices": "O que foi avisado aos operadores não pôde ser lido.",
            "problems": "Os cartões de problema da própria fábrica não puderam ser lidos.",
            "repositories": "Não foi possível ler se os repositórios do produto respondem.",
            "outside": "O que alguém de fora tem de fazer não pôde ser lido.",
        },
    },
}
