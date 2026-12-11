# Cinema Gratis

Pagina che mostra i film gratuiti di oggi e domani:

- **In TV**: film sui canali gratuiti del digitale terrestre (Rai, Mediaset, La7, TV8, Nove, Cielo, Iris, Cine34, …), con orario, canale, fasce (giorno, prima serata, seconda serata).
- **In streaming**: i ~600 film più popolari gratis (o con pubblicità) su RaiPlay, Rakuten TV, Plex, Pluto/JustWatch TV, Mediaset Infinity e altre, con il link diretto.
- **Prime Video**: i 600 film più popolari **compresi nell'abbonamento** (niente noleggio, acquisto o canali Amazon a pagamento extra), con pulsante blu «Prime Video (abbonamento)». Il filtro «Solo gratis» li nasconde.
- Ogni film ha locandina e **voto IMDb** (con numero di voti). L'ordine «per voto» pesa anche il numero di voti, per non mettere in cima film con 9,5 e 40 voti.
- Il bollino **NUOVO** segna i film in streaming che ieri non c'erano (compare dal secondo giorno di uso).

## Uso

Doppio clic su **`Apri Cinema Gratis.bat`**: aggiorna i dati (circa 20 secondi) e apre `index.html` nel browser.
Oppure da terminale: `python aggiorna.py`.

## Fonti (gratuite, senza chiavi)

| Dato | Fonte | Aggiornamento |
|------|-------|---------------|
| Palinsesto TV | guide XMLTV di iptv-epg.org ed epgshare01 | ogni giorno, ~10 giorni avanti |
| Piattaforme, locandine, id IMDb | JustWatch (interfaccia pubblica del sito, non ufficiale) | in tempo reale |
| Voto IMDb | dataset ufficiali IMDb (`title.ratings.tsv.gz`) | ogni giorno |
| Locandine di riserva | ricerca di IMDb (se JustWatch non ha la locandina o non risponde) | a ogni aggiornamento |

Limiti noti:

- La guida TV non segna sempre i film come tali: i programmi lunghi non classificati sono tenuti solo se JustWatch trova un film con lo stesso titolo.
- Qualche film per la TV (es. «I delitti del BarLume») non ha voto IMDb o locandina.
- JustWatch non ha un'interfaccia ufficiale: se un giorno cambia, la scheda streaming può restare vuota (la TV continua a funzionare).

## File

- `aggiorna.py` — scarica i dati e scrive `index.html`
- `modello.html` — grafica e logica della pagina (i dati vengono inseriti al posto di `/*DATI*/null`)
- `cache/` — guide TV, voti IMDb, abbinamenti titolo→film già trovati (si può cancellare)
