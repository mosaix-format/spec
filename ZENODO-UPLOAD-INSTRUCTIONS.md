# DOI Zenodo per Mosaix Format

Zenodo assegna un DOI a ogni release GitHub del repository, in automatico, dopo che il repository è stato abilitato una volta. I metadati vengono da [`.zenodo.json`](.zenodo.json) nella radice (Zenodo lo preferisce a `CITATION.cff`, che resta per il pulsante "Cite this repository" di GitHub). Riferimento: [help.zenodo.org, Zenodo JSON file](https://help.zenodo.org/docs/github/describe-software/zenodo-json).

## 1. Abilitare il repository (una volta, con l'account del maintainer)

1. Accedi a <https://zenodo.org> con **Log in with GitHub**.
2. La prima volta GitHub chiede di autorizzare l'app Zenodo: accanto all'organizzazione **mosaix-format** premi **Grant** (o **Request** se non ne sei owner). Senza questo il repository non compare nella lista. Si può fare anche dopo da GitHub, Settings, Applications, Authorized OAuth Apps, Zenodo.
3. Vai su <https://zenodo.org/account/settings/github/>, premi **Sync now** e attiva l'interruttore su **mosaix-format/spec**.

Zenodo archivia solo le release pubblicate **dopo** l'attivazione: le release v1.3.1, v2.0.0 e v2.1.0 già esistenti non ricevono un DOI.

## 2. Creare la release da archiviare

Dopo il merge della PR che aggiunge `.zenodo.json`, crea una release su `main`. Il tag `v2.1.0` esiste già e punta al rilascio della libreria, prima del testo finale della spec; per la release archiviata usa il tag **`spec-v2.1.0`**. La versione registrata su Zenodo è quella di `.zenodo.json` (`2.1.0`).

La release fa partire anche `publish-pypi.yml`: con `skip-existing: true` non pubblica nulla se la versione su PyPI esiste già.

## 3. Dopo la pubblicazione

Zenodo crea due DOI: uno per questa versione e un **concept DOI** che punta sempre all'ultima. Nei testi conviene citare il concept DOI.

- `README.md`: badge `[![DOI](https://zenodo.org/badge/DOI/<DOI>.svg)](https://doi.org/<DOI>)` e il DOI nella sezione Citing.
- `CITATION.cff`: `doi: <concept DOI>`.
- `site/spec.html` e `site/index.html`: togliere "A DOI for each tagged release is planned" e mettere il DOI.
- `CHANGELOG.md`: il DOI della versione sotto la sua sezione.

A ogni release successiva aggiorna `version`, `publication_date` e `description` in `.zenodo.json` prima di crearla.

## Note

- Un record Zenodo pubblicato non si cancella: si possono solo aggiungere versioni.
- In alternativa all'integrazione si può caricare a mano uno ZIP (`git archive --format=zip --prefix=mosaix-format-spec-v2.1.0/ <tag> -o mosaix-format-spec-v2.1.0.zip`) su <https://zenodo.org/uploads/new> copiando i campi da `.zenodo.json`; in quel caso le release future non sono automatiche.
