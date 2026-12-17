# Triage summary

- Input: `examples/inbox`
- Emails processed: 10
- Reference date (`--today`): 2026-02-16
- Engine: rules (offline)
- Tickets needing human review: 1

## Counts

| Category | Tickets |
| --- | ---: |
| ferie | 2 |
| malattia | 1 |
| permesso | 2 |
| cedolino | 2 |
| contratto | 1 |
| rimborso | 1 |
| altro | 1 |

| Priority | Tickets |
| --- | ---: |
| low | 3 |
| normal | 4 |
| high | 2 |
| urgent | 1 |

## Tickets

| ID | Employee | Category | Priority | Start | End | Review | Engine | Confidence | Summary |
| --- | --- | --- | --- | --- | --- | --- | --- | ---: | --- |
| 0001-ferie-marzo | Giulia Bianchi | ferie | normal | 2026-03-03 | 2026-03-07 | no | rules | 0.85 | Richiesta ferie dal 3 marzo 2026 al 7 marzo 2026. |
| 0002-malattia-certificato | Marco Rossi | malattia | high | 2026-02-16 | 2026-02-18 | no | rules | 0.85 | Comunicazione di malattia dal 16 febbraio 2026 al 18 febbraio 2026. |
| 0003-permesso-legge104 | Anna Verdi | permesso | normal | 2026-02-23 | 2026-02-23 | no | rules | 0.85 | Richiesta permesso per il 23 febbraio 2026. |
| 0004-cedolino-gennaio | Luca Ferrari | cedolino | low | - | - | no | rules | 0.75 | Richiesta relativa a cedolino/stipendio. |
| 0005-contratto-rinnovo | Francesca Romano | contratto | high | 2026-03-31 | 2026-03-31 | no | rules | 0.90 | Richiesta relativa al contratto di lavoro per il 31 marzo 2026. |
| 0006-rimborso-trasferta | Davide Colombo | rimborso | normal | 2026-02-10 | 2026-02-10 | no | rules | 0.85 | Richiesta di rimborso spese per il 10 febbraio 2026. |
| 0007-ferie-ponte-maggio | Paolo Marino | ferie | low | 2026-04-29 | 2026-05-05 | no | rules | 0.90 | Richiesta ferie dal 29 aprile 2026 al 5 maggio 2026. |
| 0008-sollecito-stipendio | Chiara Lombardi | cedolino | urgent | 2026-01-27 | 2026-01-27 | no | rules | 0.90 | Richiesta relativa a cedolino/stipendio per il 27 gennaio 2026. |
| 0009-richiesta-generica | - | altro | low | - | - | yes | rules | 0.25 | Messaggio da classificare: «avrei bisogno di un'informazione: è possibile avere un appuntamento con qualcuno…» |
| 0010-permesso-visita-medica | Stefano Greco | permesso | normal | 2026-02-24 | 2026-02-24 | no | rules | 0.85 | Richiesta permesso per il 24 febbraio 2026. |
