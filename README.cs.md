# Quido ETH (Spinel TCP) pro Home Assistant

<p align="center"><img src="docs/assets/quido-banner.png" alt="Quido ETH (Spinel TCP) pro Home Assistant" width="700"></p>

Vlastní integrace Home Assistantu **pouze pro I/O moduly Papouch Quido ETH** (USB, RS232/RS485, WIFI a další řady Quido nejsou podporovány) s binárním protokolem *Spinel formát 97* přes TCP
(Quido pracuje jako **TCP server**, Home Assistant se k němu připojuje). Lokální provoz, bez cloudu, doplňku i brokeru. Licence MIT
(Copyright (c) 2026 Pavel Pawlowski). Anglická verze: [README.md](README.md).

> **Stav.** Integraci vlastník otestoval na skutečném modulu Quido ETH s Home Assistantem; kromě toho běží automatické testy proti veřejnému manuálu výrobce a simulátoru na loopbacku.
> Neuvádí se konkrétní model ani firmware a kompatibilita se všemi Quido ETH se netvrdí (jde o souhrnné hlášení vlastníka, výsledky jednotlivých funkcí nejsou zvlášť zaznamenány); viz [docs/support.md](docs/support.md).

Podrobné uživatelské příručky jsou zatím jen anglicky (odkazy níže); česky jsou k dispozici [export a import](docs/import-export.cs.md), [formáty gest](docs/gesture-formats.cs.md) a [výměna Quida](docs/replacement.cs.md).

## Co dostanete

| Část Quida | Home Assistant |
| --- | --- |
| modul | jedno nadřazené zařízení (výrobce, model, firmware, sériové číslo) a diagnostický binární senzor *Připojení* |
| každý vstup | skutečné **podřízené zařízení** `Vstup N` s podle profilu: **binárním senzorem** (volitelná inverze a odrušení), **gesty tlačítka** (jedna entita *událost* + spouštěče zařízení) nebo **pulzním čítačem** (počty, energie/objem, příkon/průtok) |
| každý výstup | podřízené zařízení s jednou nativní entitou: **přepínač**, **světlo**, **ventilátor**, **siréna** (zap/vyp), jednoduchý **ventil** nebo hardwarově časované **pulzní tlačítko** |
| každý teploměr | podřízené zařízení `Teplota N` s teplotním senzorem |

Jedna konfigurace = jedna TCP relace na fyzické Quido. Podrobnosti: [docs/inputs-outputs.md](docs/inputs-outputs.md) (anglicky).

## Požadavky

* Home Assistant **2026.12.0 a novější** (testováno na 2026.12.0 se skutečným jádrem; maximální verze se nevynucuje).
* **Quido ETH** se Spinel formátem 97 v režimu **TCP server** (UDP ani Quido jako TCP klient se nepodporují). Textový název/verze `0xF3` musí uvádět řadu `Quido ETH`; cokoli jiného se odmítne chybou „podporováno je pouze Quido ETH“.
* Počty vstupů/výstupů/teploměrů se čtou ze zařízení (nebo se, jen po výslovné odpovědi „neplatná instrukce“, odvodí z přesného uvedeného řetězce modelu). Podrobnosti a omezení: [docs/installation.md](docs/installation.md#1-supported-hardware-and-requirements) (anglicky).

## Instalace

**Marketplace / HACS (vlastní repozitář):** v Home Assistantu otevřete Marketplace (HACS), *Přidat z odkazu* → `https://github.com/PavelPawlowski/ha-quido-spinel` → kategorie *Integrace* → instalovat → případně restart.
Názvy nabídek se mezi verzemi Home Assistantu a HACS liší.

**Ručně:** zkopírujte `custom_components/quido_spinel` do `config/custom_components/` a restartujte Home Assistant.

**Aktualizace:** přes Marketplace nebo nahrazením složky a restartem; uložené cíle a součty čítačů zůstanou. Návrat na starší verzi a odebrání (odebrání záznamu vs odinstalace kódu):
[docs/installation.md](docs/installation.md#5-update-rollback-removal) (anglicky).

## Rychlý start

1. **Příprava Quida:** nastavte síťový režim **TCP server**, poznamenejte si lokální **datový TCP port** (ne port webu ani Modbusu), pro okamžité vstupy a gesta tlačítek zapněte *notifikace změn* a při použití čítačů nastavte v zařízení režim čítače. Zavřete jiné klienty Spinelu (např. Spinel Terminal): některý firmware přijímá jen jednu relaci.
2. **Přidání zařízení:** *Nastavení → Zařízení a služby → Přidat integraci → Quido ETH (Spinel TCP)* → adresa a datový port. Kontrola připojení přečte výrobní údaje, počty vstupů/výstupů a název/verzi a nic nezapisuje.
3. **Co který kanál je:** *Konfigurovat → Upravit vstup / Upravit výstup*: binární vstup, gesta tlačítka nebo pulzní čítač; přepínač, světlo, ventilátor, siréna, ventil nebo pulzní tlačítko.
4. **Čítače:** zvolte senzory, jednotku a koeficient a okno výpočtu frekvence ([docs/counters.md](docs/counters.md), anglicky).
5. **Mnoho kanálů:** nastavení kanálů exportujte/importujte jako YAML ([docs/import-export.cs.md](docs/import-export.cs.md)).

## Dokumentace

| Chci … | Číst |
| --- | --- |
| nainstalovat, aktualizovat nebo odebrat | [docs/installation.md](docs/installation.md) (anglicky) |
| změnit intervaly a notifikace | [docs/configuration.md](docs/configuration.md) (anglicky) |
| nastavit vstupy, gesta, výstupy | [docs/inputs-outputs.md](docs/inputs-outputs.md) (anglicky) |
| použít pulzní čítače, energii, příkon, průtok | [docs/counters.md](docs/counters.md) (anglicky) |
| exportovat či importovat nastavení kanálů | [docs/import-export.cs.md](docs/import-export.cs.md) |
| vyměnit Quido nebo změnit jeho adresu | [docs/replacement.cs.md](docs/replacement.cs.md) |
| formáty událostí gest | [docs/gesture-formats.cs.md](docs/gesture-formats.cs.md) |
| řešit problém | [docs/troubleshooting.md](docs/troubleshooting.md) · [docs/recovery.md](docs/recovery.md) (anglicky) |
| celý seznam včetně vývojářských dokumentů | [docs/index.md](docs/index.md) |

## Bezpečné výchozí chování a upozornění

Integrace ve výchozím stavu nastavení zařízení jen čte; zápisy do hardware jsou omezené a oddělené. Úplná česká upozornění: **[docs/warnings.cs.md](docs/warnings.cs.md)**. Ve zkratce:

* **Notifikace:** výchozí je *Ponechat nastavení Quida*. *Spravovat notifikace automaticky* zapisuje pro všechny vstupy zařízení, může ovlivnit jiné klienty a **přepnutí zpět předchozí nastavení neobnoví**.
* **Čítače:** hardwarový čítač se jen čte. *Spravovat hranu čítače* může hardwarový čítač vynulovat; impulzy v nejistém okně se ztratí a souvislost měření se přeruší.
* **Výstupy:** stav pulzu se drží jen v paměti a **restart ho zapomene**; opakování konfliktu v Opravách **může ovládat relé**; s autoritou Home Assistant se poslední požadavek po restartu znovu provede.
* **Úložiště:** chybu zápisu na disk Home Assistant jen zaloguje a integrace ji nezjistí.
* **Omezení:** pouze Quido ETH; frekvence/příkon/průtok jsou odhad a čítač není fakturační měřidlo.

## Diagnostika a podpora

*Stáhnout diagnostiku* vytvoří redigovaný výpis (bez adres, sériových čísel a surových dat). Problémy hlaste na <https://github.com/PavelPawlowski/ha-quido-spinel/issues> jen s modelem a verzí firmwaru.

## Vývoj

```
python -m pytest tests -q        # vyžaduje venv s homeassistant==2026.12.0
```
Vstupní body pro vývojáře: [docs/design.md](docs/design.md) (závazný návrh) · [docs/protocol.md](docs/protocol.md) · [docs/traceability.md](docs/traceability.md) ·
[docs/requirements-freeze.md](docs/requirements-freeze.md) · [docs/contributing.md](docs/contributing.md) · [docs/index.md](docs/index.md).
