# Rozcestník dokumentace

**Jazyk:** [English](../en/index.md) · Česky &nbsp;|&nbsp; Zpět na [README](../../README.cs.md)

Kanonická dokumentace **Quido ETH (Spinel TCP)** pro Home Assistant. Tyto soubory v `docs/` jsou zdrojem pravdy; žádná samostatná wiki neexistuje. Snímky obrazovky jsou z českého rozhraní Home Assistantu; texty používají české popisky z českého rozhraní (Home Assistant i integrace). Identifikátory, názvy služeb, hodnoty událostí a klíče YAML zůstávají anglicky.

## Uživatelské příručky

| Příručka | Co obsahuje |
| --- | --- |
| [installation.md](installation.md) | podporovaný hardware, příprava Quida, instalace přes Marketplace/HACS i ručně, přidání zařízení, aktualizace, návrat na starší verzi, odebrání |
| [configuration.md](configuration.md) | menu voleb, intervaly dotazování a čítačů, pravidlo notifikací, chování úložiště a vypnutí |
| [inputs-outputs.md](inputs-outputs.md) | binární vstupy a odrušení, gesta tlačítka, výstupy (přepínač, světlo, ventilátor, siréna, ventil, pulzní tlačítko), teploměry, názvy |
| [counters.md](counters.md) | pulzní čítače, energie/příkon/průtok, okno výpočtu frekvence (plynulost × odezva, proč nízké zátěže ukazují nuly), ruční počáteční stav/korekce/vynulování, správa hrany čítače |
| [gesture-formats.md](gesture-formats.md) | formáty událostí a spouštěče zařízení pro gesta tlačítka |
| [import-export.md](import-export.md) | konfigurace kanálů jako YAML: export, import, JSON Schema |
| [replacement.md](replacement.md) | výměna Quida a změna jeho adresy |
| [troubleshooting.md](troubleshooting.md) | rychlé kontroly, stažení diagnostiky, hlášení problému, známá omezení |
| [recovery.md](recovery.md) | každá položka *Opravy* a co její oprava dělá |
| [warnings.md](warnings.md) | praktická upozornění: notifikace, hrana čítače, paměť pulzu, opakování konfliktu, úložiště |
| [support.md](support.md) | matice podpory: dokumentováno, simulováno a testováno na hardwaru; uvedené meze důkazů |

## Technická dokumentace (jen anglicky, nepřekládá se)

| Dokument | Co obsahuje |
| --- | --- |
| [architecture.md](../technical/architecture.md) | kanonický návrh: rozsah, pevné volby, chování, zachovaná fakta |
| [protocol.md](../technical/protocol.md) | poznámky ke Spinel formátu 97, použité instrukce, nesrovnalosti manuálu |
| [metering.md](../technical/metering.md) | pravidla účetní knihy čítače a podrobnosti odhadu frekvence |
| [traceability.md](../technical/traceability.md) | sledovatelnost požadavek → test |
| [contributing.md](../technical/contributing.md) | jak přispívat |
| [documentation-map.md](../technical/documentation-map.md) | mapa dokumentace starý → nový |

## Snímky obrazovky

Snímky v příručkách jsou oříznuté dialogy integrace v Home Assistantu, uložené v [../assets/screenshots/cs/](../assets/screenshots/cs/) (české rozhraní; anglické příručky používají stejné názvy souborů z [../assets/screenshots/en/](../assets/screenshots/en/), pořízené v anglickém rozhraní). Každý je vložen jako malý náhled, který odkazuje na obrázek v plné velikosti. Neobsahují adresy (jediná hodnota hostitele je zakryta šedým pruhem), sériová čísla ani osobní údaje. Dva dialogy čítače jsou odrolované záběry jednoho dialogu a jsou označeny *Část 1 ze 2* a *Část 2 ze 2*.
