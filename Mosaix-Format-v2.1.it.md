---
title: Mosaix Format — Specifica v2.1
version: 2.1.0
status: bozza
updated: 2026-12-06
license: CC BY-SA 4.0
author: Andrea Fiorino
summary: "Formato a livello di file per vault di conoscenza fatti di note atomiche e autodescrittive, che le macchine recuperano una alla volta e le persone leggono come documenti composti."
keywords: [vault di conoscenza, note atomiche, frontmatter, wikilink, markdown, contesto LLM, contesto delimitato, specifica]
---

# Mosaix Format — Specifica v2.1

> Traduzione di cortesia. In caso di discrepanza fa fede la versione inglese (`Mosaix-Format-v1.3.en.md`).

## 0. Stato del documento

Questo documento specifica il **Mosaix Format**, versione 2.1.0 (bozza, RFC 0002). Il nome viene dal mosaico: ogni nota è una tessera che sta in piedi da sola, e l'immagine esiste solo nell'insieme. È rilasciato con licenza [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/): si può copiare, adattare e ridistribuire, anche commercialmente, citando l'autore e rilasciando le derivate con la stessa licenza. Il nome "Mosaix Format" e la numerazione di versione fanno parte della specifica: un vault può dichiararsi conforme a "Mosaix 1.0" solo se soddisfa il §10.

Le parole chiave DEVE, NON DEVE, DOVREBBE, NON DOVREBBE e PUÒ vanno interpretate come in RFC 2119 (MUST, MUST NOT, SHOULD, SHOULD NOT, MAY).

## 1. Scopo

Un vault in questo formato è un corpo di conoscenza su un dominio (un cliente, un prodotto, una base di codice, un progetto) scritto in modo che:

1. **una macchina possa recuperare una nota alla volta** e avere abbastanza contesto per agire, senza leggere il resto del vault;
2. **una persona possa leggere molte note come un solo documento**, senza aprirle una a una;
3. **niente vada perso o sovrascritto in silenzio**: le contraddizioni si registrano, le note superate si marcano, le modifiche delle macchine si propongono invece di applicarle.

Il formato è volutamente piccolo. Fissa *cosa porta con sé una nota* e *quali regole rispetta il vault*. Non fissa come le note vengono prodotte, arricchite, cercate, ordinate, composte o modificate: quelle sono implementazioni (§8).

## 2. Substrato

Un vault Mosaix è un albero di directory di file di testo.

- Le note sono file UTF-8 con estensione `.md` in Markdown CommonMark.
- Ogni nota PUÒ iniziare con un blocco frontmatter YAML delimitato da righe `---`.
- Le note si riferiscono l'una all'altra con **wikilink**: `[[Titolo nota]]`, opzionalmente `[[Titolo nota|testo]]`, opzionalmente con un'intestazione `[[Titolo nota#Sezione]]`. Un wikilink si risolve sul **nome file senza estensione** della nota destinazione, in modo case-sensitive, ovunque nel vault.
- Gli embed usano `![[Titolo nota]]` e `![[file.ext]]`, risolti allo stesso modo.
- I tag sono token `#tag` o `#spazio/tag` nel corpo, oppure voci della lista `tags` nel frontmatter. Le due forme sono equivalenti.

Qualunque strumento che legge file Markdown da disco legge un vault Mosaix. Non serve alcuna applicazione. Obsidian è l'applicazione host di riferimento (§9), non una dipendenza.

## 3. La nota (la "tessera")

Una **nota** risponde a una domanda. Se una bozza risponde a due, sono due note. La lunghezza del corpo non è vincolata; lo è l'*ambito*.

### 3.1 Frontmatter — CORE (obbligatorio per la conformità)

| Chiave | Tipo | Scritta da | Scopo |
|---|---|---|---|
| `title` | stringa | persona, o derivata dal nome file | il nome del nodo |
| `id` | ULID (26 caratteri, Crockford Base32) | sistema | identificatore stabile per questa nota; sopravvive ai rinomini; usato come destinazione di riferimento primaria. Obbligatorio; unico fra le note non superate |
| `updated` | data `AAAA-MM-GG` | persona o sistema | ultima modifica sostanziale; governa l'obsolescenza della nota. Un valore che non è una data è un avviso |
| `tags` | lista di stringhe | persona | tassonomia e filtri |
| `question` | stringa | persona | opzionale, raccomandato — la singola domanda a cui questa nota risponde (R1: atomicità); DEVE terminare con `?`. Alias: `domanda`. Validata quando presente |
| `summary` | stringa, 120–240 caratteri | persona o arricchimento | una frase dichiarativa che dice cosa contiene la nota; l'unità che una macchina legge per prima |
| `keywords` | lista di 6–8 stringhe minuscole | persona o arricchimento | come qualcuno cercherebbe questa nota: sinonimi, formulazioni parlate, domande. NON DEVE duplicare `tags` |
| `entities` | lista di `{name, type}`, al massimo 12 | arricchimento o persona | cose con un nome citate nella nota; `type` DEVE essere uno fra `person`, `company`, `product`, `project`, `tool`, `place`, `document`, `event`, oppure un tipo dichiarato nella nota meta (§5.4) |
| `relations` | lista di `{from, type, to}` | arricchimento o persona | collegamenti tipizzati fra entità con nome; `type` è una breve locuzione verbale al presente (`owns`, `depends on`, `supplies`), oppure un valore del vocabolario di relazioni del vault se dichiarato. Una relazione fra questa nota e un'altra nota PUÒ essere scritta `{target, type}`: `from` è la nota stessa (§4.1); gli strumenti DOVREBBERO scrivere la forma completa |
| `links` | lista di stringhe | arricchimento o persona | destinazioni wikilink a cui questa nota punta; ognuna DEVE risolversi in una nota esistente |
| `rev` | stringa, 12 caratteri esadecimali | sistema | hash del corpo al momento in cui `entities`, `relations` e `links` sono stati calcolati; se non coincide con il corpo attuale i metadati sono obsoleti |
| `origin` | enum string (`human`, `distilled`, `observed`) | persona o sistema | chi ha scritto la nota: `human` = scritta da una persona; `distilled` = sintetizzata o generata da altre note/fonti; `observed` = acquisita da un sistema o evento esterno. Opzionale, raccomandato; se presente DEVE essere uno dei tre valori. Alias: `origine` |
| `as_of` | data `AAAA-MM-GG` | persona | quando il fatto descritto era vero, distinto da `updated` che registra quando la nota è stata modificata. Opzionale, raccomandato; se presente DEVE essere una data `AAAA-MM-GG`. Alias: `data_fatto` |

Note:

- `summary` NON DEVE ripetere il titolo e NON DEVE iniziare con "Questa nota…" o equivalente. Si scrive per chi non ha aperto la nota. Se `question` è presente, `summary` DOVREBBE rispondervi.
- **Formato e generazione di `id`.** `id` DEVE essere un ULID valido: 26 caratteri nell'alfabeto Crockford Base32 (`0123456789ABCDEFGHJKMNPQRSTVWXYZ`), con il primo carattere tra `0` e `7`. I generatori DEVONO produrre un nuovo ULID casuale per ogni nota alla creazione. `id` sopravvive ai rinomini: se una voce di `links` è un ULID valido, i checker la risolvono prima sull'`id` delle altre note. Un `id` mancante o non valido genera un **avviso** (non un errore) in v1.x; da v2.0 diventa un errore.
- **`id` è obbligatorio e unico.** Ogni nota fuori da `_inbox/`, `_private/` e dalle cartelle payload dichiarate DEVE avere un `id` valido, e due note non superate NON POSSONO avere lo stesso. Una versione superata (R7) PUÒ conservare l'`id` della nota che l'ha sostituita: l'`id` nomina la nota attraverso le sue versioni, e un riferimento per `id` si risolve nella versione non superata. Nella 1.x un `id` mancante o non valido era un avviso; un vault che dichiara ancora 1.x mantiene quel trattamento (§11).
- **Alias.** Un vault PUÒ scrivere qualunque chiave CORE con un alias dichiarato nella nota meta (§5.4); i checker trattano un alias dichiarato come la chiave canonica. I seguenti alias sono riconosciuti di default, così che i vault creati prima di questa versione restino conformi: `mcp_entita` → `entities`, `mcp_relazioni` → `relations`, `mcp_collegamenti` → `links`, `mcp_rev` → `rev`, `aggiornato` → `updated`, `titolo` → `title`, `riassunto` → `summary`, `parole_chiave` → `keywords`, `origine` → `origin`, `data_fatto` → `as_of`, `domanda` → `question`; nelle voci di entità e relazioni, `nome` → `name`, `tipo` → `type`, `da` → `from`, `a` → `to`; e i valori di tipo entità `persona azienda prodotto progetto strumento luogo documento evento` → `person company product project tool place document event`.
- `entities` DOVREBBE elencare al massimo 12 voci. Una nota che nomina più cose di così di solito risponde a più di una domanda (R1); un checker segnala l'eccesso come nota informativa (§10). I MOC e la nota meta sono esenti: elencare è il loro compito.
- L'ordine canonico delle chiavi è `title · id · updated · [chiavi di dominio] · question · summary · keywords · entities · relations · links · rev · origin · as_of`. Gli strumenti DOVREBBERO preservarlo.
- **Il corpo non viene mai toccato dalle operazioni sui metadati.** Qualunque processo che riscrive il frontmatter DEVE lasciare il corpo identico byte per byte.

### 3.2 Frontmatter — assi di affidabilità (raccomandati)

Due domande indipendenti, con due marcatori indipendenti. POSSONO essere espressi come chiavi frontmatter, come tag, o come simboli inline nel corpo; un vault DEVE scegliere una convenzione e documentarla nella nota meta (§5.4). La convenzione raccomandata è una chiave `status`.

**Asse A — è vero?**

| Marcatore | Valore `status` | Significato |
|---|---|---|
| ✅ da fonte | `sourced` | viene da un documento, un sistema o una conversazione di lavoro; la fonte è nominata |
| ⚠️ da confermare | `to-confirm` | ipotesi, bozza, placeholder; non ancora validato |
| — superato | `superseded` | non più valido, tenuto al suo posto (R7) |

**Asse B — esiste?** (dove il vault descrive qualcosa in costruzione)

| Marcatore | Significato |
|---|---|
| 🟢 implementato | esiste e funziona come descritto |
| 🟡 deciso | deciso, non costruito |
| ⚠️ aperto | non deciso |
| ❌ escluso | deciso di non farlo |

Un'affermazione può essere ✅ da fonte e 🟡 non implementata: un fatto verificato su qualcosa che ancora non esiste. Tenere separati gli assi è ciò che permette, mesi dopo, di distinguere un'intenzione da un fatto. Alias di default per i valori di `status`: `ok` → `sourced`, `confermare` → `to-confirm`, `superato` → `superseded`; `stato` → `status`.

### 3.3 Frontmatter — chiavi di dominio (per vault)

Un vault PUÒ aggiungere le chiavi che gli servono (`campaign`, `client`, `country`, `reliability`, `stage`…). Le chiavi di dominio DEVONO essere dichiarate nella nota meta (§5.4) con i valori ammessi. Le chiavi non dichiarate sono un avviso di conformità, non un errore.

### 3.4 Tipi di nota

La chiave `type` (o un tag `#type/...`) PUÒ classificare le note. Quattro tipi hanno significato a livello di formato:

| `type` | Ruolo |
|---|---|
| `moc` | *Map of Content*: punto d'ingresso che racconta un'area ed elenca le sue note. Un vault DEVE averne almeno uno, di solito `Home` o `00-Indice`. |
| `synthesis` | sintesi scritta per essere letta da sola come contesto per un compito; vive in `_synthesis/` (§5.2) |
| `document` | **documento composto**: nota il cui frontmatter elenca le note da cui è assemblata (§6); un **dossier** è un documento composto raccolto da un criterio (§6.1) |
| `log` | **registro cronologico**: una nota che accumula voci datate nel tempo — cosa è successo, in ordine. Si aggiunge invece di riscrivere; `updated` segna l'ultima voce. Distinto dal ledger delle domande aperte (§5.3), che registra contraddizioni e incognite, e dagli archi di supersessione (R7), che registrano come è cambiata una singola nota. |

Alias di default: `tipo` → `type`; `sintesi` → `synthesis`; `documento` → `document`.

### 3.5 Esempio

```markdown
---
title: Westguard — scheda player
id: 01JVKE4X2PFNRW8BQDP5MHCG2X
updated: 2026-08-12
tags: [player, rivestimenti, competitor]
status: sourced
summary: "Produttore nordico di rivestimenti industriali presente in oltre 130 paesi con una linea a marchio proprio che batte i distributori sul prezzo; il competitor di riferimento per il prezzo."
keywords: [westguard, competitor di prezzo, marchio proprio, produttore rivestimenti nordico, 130 paesi, private label]
entities:
  - {name: Westguard, type: company}
relations:
  - {from: Westguard, type: competes with, to: Meridian}
links: [Consolidamento rivestimenti 2025, Scenari strategici]
rev: a81c0d33ef21
---

# Westguard — scheda player

Vende in oltre 130 paesi. La linea a marchio proprio batte i distributori. ✅ da fonte (sito aziendale, 2026-07).
Vedi [[Consolidamento rivestimenti 2025]] e [[Scenari strategici]].
```

## 4. Collegamenti e grafo

- Una nota DEVE avere almeno un wikilink entrante da un'altra nota o da un MOC. Una nota senza link entranti è **orfana** ed è un errore di conformità.
- Ogni wikilink DEVE risolversi. Un wikilink non risolto è un errore di conformità.
- `links` è lo specchio leggibile dalla macchina dei wikilink uscenti della nota. PUÒ essere un sottoinsieme dei wikilink nel corpo; NON DEVE contenere destinazioni che non esistono.
- Le note, le loro `entities`, `relations` e i wikilink formano insieme il grafo del vault. Il grafo è derivato dai file; non è mai la fonte di verità.

### 4.1 Il vault come database (modello di query)

Un vault si interroga come un database senza uscire dai file. Questa sezione fissa **che cosa significa una query**, così che ogni strumento restituisca le stesse note per la stessa query. Come uno strumento la valuta (leggendo i file, con un indice, con un database) è fuori ambito (§8); un indice è una cache che si può cancellare senza perdere niente.

**Modello dei dati.** Risolti gli alias (§3.1, §5.4), un vault si legge come cinque relazioni:

| Relazione | Una riga per | Colonne |
|---|---|---|
| note | nota fuori da `_inbox/`, `_private/` e dalle cartelle payload | `id`, percorso, `title`, `type`, `status`, `updated`, `as_of`, `origin`, `question`, `summary`, `keywords`, `tags`, `rev`, se `rev` corrisponde al corpo, se la nota è superata, e ogni altra chiave del frontmatter (chiavi di dominio comprese) |
| tag | nota e tag | un tag gerarchico dà anche i suoi prefissi: `dossier/cliente` → `dossier` |
| entità | nota ed entità | `name`, `type` (canonico) |
| relazioni | nota e relazione | `from`, `type`, `to` |
| link | link risolto | nota di partenza e di arrivo |

Un'**entità è identificata dal nome** in tutto il vault, ignorando maiuscole e spazi ai bordi: due note che nominano `Northline Foods` nominano la stessa entità. Una relazione scritta `{target, type}` ha `from` = la nota stessa e `to` = la nota di destinazione, e la destinazione conta come link. Le note superate (R7) restano fuori da ogni query, a meno che la query non le chieda.

**Filtri.** Una query è una mappa; ogni chiave presente deve valere (E), e i valori elencati sotto una chiave sono alternative (O):

| Chiave | Seleziona le note |
|---|---|
| `types` | il cui `type` è uno dei valori |
| `tags` | che portano uno dei tag (o un tag sotto di esso) |
| `folders` | sotto una delle cartelle |
| `paths` | indicate per percorso, nome del file o `id` |
| `entities` | che nominano una delle entità |
| `entity_types` | che nominano un'entità di uno dei tipi |
| `documents` | che nominano uno dei documenti sorgente (un'entità di tipo `document`) |
| `relations` | con una relazione che corrisponde a uno degli schemi `{from?, type?, to?}` |
| `links_to` | che collegano una delle note |
| `linked_from` | collegate da una delle note |
| `where` | le cui colonne soddisfano ogni condizione: `{colonna: valore}` o `{colonna: {op: valore}}` con `=` `!=` `<` `<=` `>` `>=` `in` `exists` `contains`. L'uguaglianza ignora le maiuscole; le date si confrontano come `AAAA-MM-GG` e un valore che non è una data non soddisfa mai un confronto fra date; i numeri si confrontano come numeri; una colonna lista corrisponde se uno qualunque dei valori corrisponde |
| `text` | in cui ogni parola compare nel titolo, nel riassunto, nella domanda, nelle parole chiave o nel corpo |
| `stale` | il cui `rev` corrisponde (o non corrisponde) al corpo |
| `include_superseded` | anche le note superate, se vero |

Una chiave o un operatore che non è in questa tabella è un errore, mai una condizione vuota. Ordinamento, punteggio e limiti sono opzioni dello strumento, non parte del significato di una query.

**Grafo.** Due operazioni leggono il grafo: le *triple* (relazioni che corrispondono a `{from?, type?, to?}`) e il *vicinato* (ciò che si raggiunge da una nota o da un'entità entro un numero di passi, attraverso relazioni, menzioni e link). Un nome che è una nota sta per quella nota.

L'implementazione di riferimento (`mosaix-format` su PyPI: `Vault.query`, `mosaix query`, MCP `query`) supera il corpus di query in `tests/query/`.

## 5. Struttura del vault

### 5.1 Layout libero, nomi riservati

Le cartelle sono libere. I prefissi numerati (`00-Indice`, `01-Azienda`, …) sono una convenzione comune e vanno letti come **ordine di lettura**, non di costruzione. Quattro nomi di cartella sono riservati:

| Cartella | Contenuto |
|---|---|
| `_meta/` | il governo del vault stesso: nota meta, tassonomia, domande aperte (§5.4) |
| `_synthesis/` | note di sintesi scritte per essere consumate da sole come contesto |
| `_dossier/` | dossier: note che raccolgono altre note secondo un criterio (§6.1) |
| `_inbox/` | materiale entrato nel vault ma non ancora trasformato in note; niente in `_inbox/` conta per la conformità |

`_sintesi/` è riconosciuta come alias di `_synthesis/`. Un vault PUÒ inoltre tenere una cartella `_private/` esclusa dal controllo di versione per materiale di lavoro personale. Niente in `_private/` fa parte del vault. Le cartelle che contengono esportazioni di contenuti che non sono note POSSONO essere dichiarate come **payload** nella nota meta e sono allora escluse dal controllo del frontmatter.

### 5.2 Note di sintesi

Una nota in `_synthesis/` condensa un'area del vault in un testo leggibile da solo. DEVE linkare le note che riassume. È l'unità raccomandata da consegnare a una macchina o a un nuovo arrivato prima di qualunque compito in quell'area. *Non* sostituisce le note: quando è in disaccordo con una nota, vince la nota e la sintesi è obsoleta.

### 5.3 Registro delle domande aperte

Il vault DEVE avere una nota che elenca ciò che non si sa ancora o è contraddittorio. La sua posizione canonica è `_meta/Open questions.md`. Ogni voce registra: la domanda, le versioni in competizione con date e fonti, la conseguenza pratica di scegliere l'una o l'altra, e chi dovrebbe risolverla. `Assunzioni da confermare.md` e `Domande aperte.md` sono riconosciuti come alias.

### 5.4 Nota meta

Il vault DEVE avere una nota (`_meta/Conventions.md`, oppure un `README.md` / `CLAUDE.md` alla radice) che dichiara: il contratto delle cartelle (a quale domanda risponde ciascuna), la convenzione di affidabilità scelta (§3.2), le chiavi di dominio e i loro valori (§3.3), la tassonomia dei tag con ogni tag in uso, eventuali alias per le chiavi CORE, eventuali tipi di entità aggiuntivi, un eventuale vocabolario chiuso di relazioni, eventuali cartelle payload, e le persone responsabili delle aree. La tassonomia PUÒ vivere in una nota propria dentro `_meta/`. **Un tag usato in una nota e assente dalla tassonomia è segnalato come nota informativa (§10).** La tassonomia si aggiorna nella stessa modifica che introduce il tag.

La nota meta dichiara questi elementi nel proprio frontmatter, così che gli strumenti possano leggerli. Questo blocco fa parte della 1.0: il checker di riferimento lo legge (`aliases`, `entity_types`, `entity_registry`, `relation_types`, `relation_vocabulary`, `payload`, e `tags` come tassonomia).


```yaml
mosaix: "2.0"
folders: {01-Azienda: chi sono, 02-Mercato: dove vendono}
reliability: {key: status, values: [sourced, to-confirm, superseded]}
tags: [moc, meta, ledger, player, mercato]
domain_keys: {client: string, country: ISO-3166 alpha-2}
aliases: {aggiornato: updated}
entity_types: [department, regulation]
relation_types: [owns, supplies, competes with, depends on]
payload: [exports/]
maintainers: [{name: A. Fiorino, area: mercato}]
```

Tutte opzionali tranne `mosaix`.

Due blocchi opzionali, disponibili dalla 1.2, danno più struttura alla tassonomia di entità e relazioni. Un vault che li omette resta conforme.

**Un vocabolario dichiarato è chiuso.** Quando la nota meta dichiara `relation_types` o `relation_vocabulary`, ogni relazione del vault DEVE usare uno dei tipi dichiarati (E024; un avviso nella 1.x). Un vault che non ne dichiara nessuno può usare qualunque breve locuzione verbale. Dichiarare un vocabolario resta facoltativo.

- **`entity_registry`** estende `entity_types`: una mappa da un tipo di entità ai suoi `aliases` e a una `description` facoltativa. Un checker DEVE accettare come `type` valido sia il nome canonico sia ogni alias elencato. `description` è per le persone e non viene mai validata.
- **`relation_vocabulary`** dichiara i tipi di relazione del vault: una mappa da un tipo di relazione a liste facoltative `from` e `to` di tipi di entità e a una `description` facoltativa. Se presente prende il posto di `relation_types`. Un checker PUÒ anche avvisare quando i tipi di entità ai due lati non corrispondono a `from` o `to`; non segnala mai un errore per nessuno dei due casi.

```yaml
entity_registry:
  department: {aliases: [dipartimento, reparto], description: "Unità organizzativa"}
  regulation: {aliases: [normativa], description: "Norma o standard di settore"}
relation_vocabulary:
  owns: {from: [company], to: [product, department]}
  supplies: {from: [company], to: [company]}
```

## 6. Documenti composti

Le note atomiche sono per le macchine. Le persone leggono documenti. Il formato definisce quindi un tipo di nota che è una **vista su altre note** senza duplicarle.

Una nota con `type: document` DEVE avere:

| Chiave | Tipo | Significato |
|---|---|---|
| `fragments` | lista ordinata di titoli di note | le note che compongono il documento, in ordine di lettura |
| `pool` | lista di titoli di note (opzionale) | note candidate considerate ma non incluse |
| `layout` | mappa (opzionale) | indicazioni di presentazione (copertina, sezioni, formato pagina); libera |

Alias di default: `mcp_frammenti` → `fragments`, `mcp_pool` → `pool`, `mcp_layout` → `layout`.

Esempio di frontmatter di un documento composto, con una mappa `layout`. La mappa è libera; le chiavi mostrate sono quelle usate dalle implementazioni di riferimento, e uno strumento DEVE ignorare le chiavi che non capisce:

```yaml
type: document
fragments: [Consolidamento rivestimenti 2025, Westguard — scheda player, Scenari strategici]
pool: [Fiere rivestimenti Europa 2026]
layout:
  cover: {title: Brief di ingresso — Rivestimenti industriali, Europa, subtitle: Lettura per il board, date: 2026-09-03}
  page: A4
  sections:
    - {title: Mercato, fragments: [Consolidamento rivestimenti 2025, Westguard — scheda player]}
    - {title: Raccomandazione, fragments: [Scenari strategici]}
  show: [summary, status]      # cosa stampare del frontmatter di ogni frammento
```

Il corpo PUÒ contenere una narrazione che collega i frammenti e PUÒ incorporarli con `![[Nota]]`. La regola è: **i frammenti restano atomici e separati; il documento è solo la vista che li unisce.** Una modifica fatta leggendo il documento composto appartiene alla nota del frammento, non al documento.

Poiché il documento composto è a sua volta una nota, eredita gratis versionamento, revisione, ricerca e collegamenti. Non serve un secondo canale di archiviazione.

### 6.1 Dossier

Un documento composto è montato a mano, nell'ordine di lettura che qualcuno ha scelto. Un **dossier** è un documento composto i cui frammenti sono scelti da un **criterio**: raccoglie le note del vault attorno a qualcosa — un tema, un cliente, un progetto, un'applicazione, un documento sorgente — così che una domanda che attraversa molte note parta da un gruppo già fatto. Un dossier contiene **solo collegamenti**. Non copia mai il testo delle sue note.

Un dossier è una nota nella cartella riservata `_dossier/`, CONSIGLIATA in `_dossier/<tipo>/<titolo>.md`, con `type: document` (o `type: moc` quando è anche un punto di ingresso). Porta una mappa `dossier` e gli elenchi dei membri:

| Chiave | Tipo | Significato |
|---|---|---|
| `dossier.kind` | stringa | ciò attorno a cui il dossier raccoglie: una parola **libera** scelta dal titolare o dal modello (`cliente`, `applicazione`, `documento`, …) |
| `dossier.criterion.description` | stringa | la regola di appartenenza in linguaggio naturale, scritta in modo che valga anche per le note che non esistono ancora |
| `dossier.criterion.filters` | mappa (opzionale) | filtri per la macchina: una query (§4.1), devono valere tutte le sue chiavi. La 1.3 definiva `folders`, `types`, `entities`, `documents`; si può usare ogni chiave del §4.1 |
| `dossier.basis` | enum | come è stato fatto: `document` (automatico, uno per documento sorgente), `model` (proposto da un processo automatico, approvato da una persona), `owner` (fatto da una persona). Si chiamava `origin` fino alla 1.3; dentro la mappa `dossier` `origin` è ancora letto come alias, con un avviso (W012), per non confonderlo con l'`origin` della nota (§3.1) |
| `members` | elenco di titoli | le note che rispondono al criterio, all'ultimo calcolo |
| `added` | elenco di titoli (opzionale) | note aggiunte a mano da una persona |
| `excluded` | elenco di titoli (opzionale) | note tolte a mano da una persona |
| `external_links` | elenco di URL (opzionale) | risorse fuori dal vault |
| `members_rev` | 12 caratteri esadecimali (opzionale) | hash dei membri risolti ordinati: uno strumento vede che il gruppo è cambiato e che il riassunto è vecchio |

`fragments` e `links` di un dossier sono **derivati**: `members` ∪ `added` − `excluded`, limitati alle note che esistono. Il corpo DOVREBBE essere il riassunto seguito dai wikilink dei frammenti, raggruppati per cartella, e dai link esterni.

Le regole di un dossier:

- **Un'esclusione è una decisione.** Nessun processo automatico può togliere una voce da `excluded`, né rimettere una nota esclusa in `fragments` o `links`. Allo stesso modo solo una persona aggiunge ad `added`.
- **Le note nuove entrano, non ricostruiscono.** Quando entrano note nel vault, un processo automatico DOVREBBE aggiungere ciascuna ai dossier di cui risponde al criterio e DOVREBBE proporre un dossier nuovo solo per le note che nessun dossier raccoglie. Un dossier nuovo, l'unione di due dossier o la divisione di uno è una proposta da approvare (R8), con il suo motivo.
- **Il dossier di un documento sorgente è automatico** (`basis: document`): uno per documento importato, i suoi membri sono le note ricavate da quel documento.
- Un dossier è una vista (R5): quando non concorda con una nota, vince la nota.

Alias predefiniti, così che i vault scritti in italiano restino conformi senza modifiche: dentro la mappa `dossier`, `tipo` → `kind`, `criterio` → `criterion`, `descrizione` → `description`, `filtri` → `filters`, `cartelle` → `folders`, `tipi` → `types`, `entita` → `entities`, `documenti` → `documents`, `base` → `basis`, `origine` e `origin` → `basis` (deprecati, W012); al primo livello, `membri` → `members`, `aggiunte` → `added`, `esclusioni` → `excluded`, `link_esterni` → `external_links`; valori `documento`/`catalogo` → `document`, `modello` → `model`, `proprietario` → `owner`.

```yaml
title: Cliente — Northline Foods
type: document
tags: [dossier, dossier/cliente]
dossier:
  tipo: cliente
  criterio:
    descrizione: Le note su Northline Foods come cliente — ordini, offerte, reclami, contatti.
    filtri: {entita: [Northline Foods]}
  base: proprietario
membri: [Ordine Northline 2026-03, Reclamo Northline — perdita valvola, Offerta 2026-118]
aggiunte: [Fiera Bologna 2026]
esclusioni: [Offerta 2026-118]
fragments: [Ordine Northline 2026-03, Reclamo Northline — perdita valvola, Fiera Bologna 2026]
links: [Ordine Northline 2026-03, Reclamo Northline — perdita valvola, Fiera Bologna 2026]
link_esterni: [https://northline.example/procurement]
members_rev: 3f9c1a0b77e2
```

## 7. Regole del vault

Un vault conforme rispetta quanto segue. R1–R5 sono verificabili dai file; R6–R7 sono regole di processo che la nota meta si impegna a rispettare.

- **R1 — Atomicità.** Una nota risponde a una domanda.
- **R2 — Autodescrizione.** Ogni nota porta il frontmatter CORE (§3.1).
- **R3 — Connessione.** Nessuna orfana, nessun link rotto (§4).
- **R4 — Tassonomia dichiarata.** Ogni tag e ogni chiave di dominio è dichiarata nella nota meta (§5.4).
- **R5 — Composizione, non duplicazione.** Il contenuto che va letto insieme si unisce con un documento composto (§6) o una sintesi (§5.2), mai copiandolo.
- **R6 — Registrare, non risolvere.** Una contraddizione fra note si inserisce nel registro delle domande aperte con entrambe le versioni. Nessuno sceglie un vincitore in silenzio. Numeri, prezzi, date e impegni verso terzi non si scelgono mai per conto del proprietario.
- **R7 — Superare, non cancellare.** Una nota non più valida si marca come superata (`status: superseded`, `#status/archived`, o un banner) e si lascia al suo posto, perché altre note la linkano. La cancellazione è riservata alle note create per errore.

### 7.1 Raccomandazione per il workflow agente

**Proporre, non applicare (R8).** Qualunque processo automatico che scrive nel vault DOVREBBE scrivere su un branch, una pull request o un'area di staging che una persona rivede. I processi automatici NON DOVREBBERO scrivere direttamente sulla linea principale del vault. `rev` è il meccanismo che permette a chi rivede di vedere se una proposta è stata fatta sul corpo attuale.

Questa è una raccomandazione di workflow, non una regola normativa: un file non può provare di essere stato proposto piuttosto che applicato direttamente. Il checker non la verifica. Le skill e le istruzioni per gli agenti la includono come SHOULD.

## 8. Fuori ambito

I seguenti aspetti **non** sono definiti da questa specifica. Sono implementazioni, e implementazioni diverse possono competere su di essi producendo e consumando vault conformi:

- come vengono generati `summary`, `keywords`, `entities`, `relations`, `links` (arricchimento);
- come i documenti vengono trasformati in note (ingestione, suddivisione, deduplicazione);
- come le note vengono recuperate per un compito (ricerca, ranking, embedding, budget di contesto) e come le query vengono valutate (indici, database); quali note seleziona una query è definito nel §4.1;
- come i documenti composti vengono modificati, impaginati o stampati (editor);
- come il vault viene esposto agli agenti (strumenti MCP, API) o sincronizzato (git, mirror);
- come il grafo viene visualizzato.

Un vault prodotto a mano, senza alcuno strumento, può essere pienamente conforme.

## 9. Profilo dell'applicazione host: Obsidian

Obsidian è l'host di riferimento: la risoluzione di wikilink ed embed, la sintassi dei tag e la gestione del frontmatter coincidono esattamente con il §2. Un vault PUÒ usare in aggiunta funzioni di Obsidian; sono **fuori dal formato** e NON DEVONO essere richieste da alcuna regola:

- Query Dataview, Bases (`.base`), Canvas, plugin mappa: viste, non contenuto. DOVREBBERO vivere dentro le note così da essere versionate con il vault.
- Callout (`> [!tip]`): un vault PUÒ assegnare un significato ai tipi di callout; in tal caso il significato è documentato nella nota meta.
- La cartella `.obsidian/` è stato dell'host, non contenuto del vault; `workspace.json` DOVREBBE essere escluso dal controllo di versione.

Altri host noti che leggono il substrato (§2): Logseq, Foam, Dendron, Zettlr, e gli editor Markdown con estensioni per i wikilink.

## 10. Conformità

Un vault è **conforme a Mosaix 2.0** quando un controllo sui suoi file riporta zero errori per:

| Controllo | Regola |
|---|---|
| Frontmatter presente su ogni nota fuori da `_inbox/`, `_private/` e dalle cartelle payload dichiarate | R2 |
| `title`, `updated`, `tags`, `summary`, `keywords`, `rev` presenti (canonici o con alias) | R2 |
| `id` presente e ULID valido su ogni nota fuori da `_inbox/`, `_private/` e dalle cartelle payload | R2 |
| nessuna coppia di note non superate condivide un `id` | R2 |
| `question` termina con `?`; `origin` è `human`, `distilled` o `observed`; `as_of` è una data — ciascuna solo se presente | R2 |
| ogni tipo di relazione è nel vocabolario dichiarato, se ne è dichiarato uno | §5.4 |
| lunghezza di `summary` 120–240 caratteri | R2 |
| numero di `keywords` 6–8 | R2 |
| `entities` presente su ≥ 80 % delle note; ogni `type` nell'insieme ammesso | R2 |
| ogni wikilink e ogni voce di `links` si risolve | R3 |
| nessuna nota orfana | R3 |
| almeno una nota `type: moc` | §3.4 |
| esistono il registro delle domande aperte e la nota meta | §5.3, §5.4 |
| ogni nota `type: document` elenca ≥ 2 `fragments`, tutti risolti | §6 |
| ogni dossier porta `dossier.kind` e `dossier.criterion.description` | §6.1 |
| nessuna nota elencata in `excluded` di un dossier compare nei suoi `fragments` o `links` | §6.1 |

e zero o più **avvisi** per: chiavi di dominio non dichiarate, `rev` più vecchio del corpo (metadati obsoleti, solo con `--check-rev`), `updated` che non è una data `AAAA-MM-GG`, un tipo di entità né nell'insieme base né dichiarato nella nota meta, un dossier i cui `fragments` differiscono da `members` ∪ `added` − `excluded` (dossier vecchio), un `basis` di dossier fuori dai valori ammessi, un dossier che scrive ancora `origin`.

Un checker riporta anche **note informative**, che non incidono mai sulla conformità né sul codice di uscita: più di 12 `entities` su una nota che non è un MOC, note senza alcun marcatore di affidabilità, tag non dichiarati nella tassonomia. Fino alla 1.2.1 queste tre erano avvisi.

Un checker di riferimento, `audit_reference.py`, accompagna questa specifica. Usa solo la libreria standard di Python e produce la tabella sopra. Il suo output è il rapporto di conformità.

## 11. Versionamento della specifica

Le versioni seguono `MAJOR.MINOR.PATCH`. Una versione MINOR può aggiungere chiavi opzionali, tipi di nota o avvisi; non trasforma mai un vault conforme in uno non conforme. Una versione MAJOR può farlo. I vault DEVONO dichiarare la versione a cui puntano nella nota meta (`mosaix: "2.0"`).

**Controllare un vault che dichiara 1.x.** Un checker valida rispetto alla versione MAJOR dichiarata dal vault. Un vault che dichiara una qualunque 1.x è controllato con le regole 1.x (`id` mancante o non valido e tipi di relazione non dichiarati sono avvisi; gli altri controlli della 2.0 non si applicano) e mantiene il suo esito 1.x; ciò che la 2.0 segnalerebbe è elencato come nota informativa. Un vault passa alla 2.0 cambiando la dichiarazione, quando un controllo rispetto alla 2.0 riporta zero errori. Il migratore di riferimento (`mosaix_migrate.py --to 2.0`) fa gran parte del lavoro.

Introdotto in 1.1.0: `id` — identificatore ULID stabile. Introdotto in 1.2.0: `question`, `origin`, `as_of` (opzionali) e i blocchi della nota meta `entity_registry` e `relation_vocabulary`. Introdotto in 1.3.0: i **dossier** (§6.1) e la cartella riservata `_dossier/`. Cambiato nella 2.0.0 (RFC 0001): `id` obbligatorio e unico; `question`, `origin` e `as_of` validati quando presenti; un vocabolario di relazioni dichiarato è chiuso; `dossier.origin` rinominato `dossier.basis`; i checker rispettano la versione dichiarata. Aggiunto nella 2.1.0 (RFC 0002): il modello di query (§4.1), `criterion.filters` come query, e la forma di relazione nota→nota `{target, type}`. Niente che fosse conforme smette di esserlo.

## 12. Riconoscimenti e provenienza

Il formato è stato estratto da tre vault in uso in produzione (documentazione di codice, intelligence di mercato industriale, marketing per la formazione), misurando quali convenzioni ciascuno aveva inventato e tenendo l'intersezione su cui una macchina poteva contare. Quei vault usavano nomi di chiave in italiano; sono mantenuti come alias di default così che restino conformi senza modifiche. Il modello di affidabilità a due assi, il registro delle domande aperte e la regola superare-non-cancellare vengono dalla pratica di lavorare con più fonti di date diverse. Il tipo documento composto viene dall'osservazione che un vault di buone note atomiche è illeggibile per le persone che ne hanno più bisogno.

---

**Per citare questa specifica.** Fiorino, A. (2026). *Mosaix Format — Specification v2.0.0*. https://mosaixformat.org — tag sorgente `mosaix-format/spec@v2.0.0`.

*Mosaix Format v2.0 — un formato di SLIM — © 2026 Andrea Fiorino — CC BY-SA 4.0.*
