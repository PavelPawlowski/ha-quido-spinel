# Řešení potíží a diagnostika

**Jazyk:** [English](../en/troubleshooting.md) · Česky &nbsp;|&nbsp; Zpět na [rozcestník](index.md). Úplná tabulka položek *Repairs* a toho, co jednotlivé opravy dělají: [recovery.md](recovery.md).

## Rychlé kontroly

| Příznak | Pravděpodobná příčina a postup |
| --- | --- |
| Průvodce hlásí *only Quido ETH is supported* | zařízení není Quido ETH, nebo jeho text `0xF3` neuvedl řadu `Quido ETH`. Viz [installation.md](installation.md#1-podporovaný-hardware-a-požadavky). |
| Průvodce hlásí *no usable name/version text* | zařízení text `0xF3` odmítlo, neodpovědělo nebo vrátilo poškozený text. Zkontrolujte adresu a port; některý starší firmware může být odmítnut. Nahlaste jen model a verzi firmwaru. |
| Nelze se připojit / spojení se stále přerušuje | špatný port (použijte **datový** TCP port, ne web ani Modbus), Quido není v režimu **TCP server**, nebo spojení drží jiný klient (např. Spinel Terminal): některý firmware přijímá jen jednu relaci. Jiného klienta zavřete. |
| Vstupy se obnovují jen každých 30 s, žádná gesta | v Quidu nejsou zapnuté notifikace změn. Zapněte je v zařízení nebo se přihlaste k automatické správě ([installation.md](installation.md#2-příprava-quida)). Když není pokryto nic, objeví se položka v *Repairs*. |
| Gesta tlačítka nereagují | potřebují živé notifikace; dotazování nikdy nevytvoří stisk. Zkontrolujte také, že profil vstupu je *Button gestures*, event entita i podřízené zařízení jsou zapnuté a formát události odpovídá vaší automatizaci ([gesture-formats.md](gesture-formats.md)). |
| *Different Quido at this address* | na adrese odpovídá jiný kus: opravte adresu (*Reconfigure*), nebo při výměně kusu použijte *Replace the Quido device* ([replacement.md](replacement.md)). |
| Výstup se „stále vrací zpět“ | něco jiného (lokální automatizace, webová stránka Quida) výstup mění; po třech pokusech se objeví položka v *Repairs*. Opravte druhý ovladač a potvrďte opravu v *Repairs*, která může znovu odeslat uložený cíl, a tedy ovládat relé. |
| Pulzní tlačítko odmítá | v režimu pulzu *Wait* se nový stisk odmítne, dokud pulz běží nebo jeho konec není ověřen, nebo je zařízení nedostupné. Viz [inputs-outputs.md](inputs-outputs.md#pulzní-tlačítko) a [recovery.md](recovery.md). |
| Příkon / průtok ukazuje 0 nebo skáče | okno výpočtu se chová tak, jak je navrženo: viz [counters.md](counters.md#proč-nízká-zátěž-ukazuje-nuly). |
| Součet čítače po výpadku nenarostl | nejednoznačná období se zapíší jako *mezery v datech* a nehádají se; viz [metering.md](../technical/metering.md) (anglicky). |
| Restart zapomněl stav pulzu | stav pulzu se podle návrhu drží jen v paměti ([inputs-outputs.md](inputs-outputs.md#pulzní-tlačítko)). |
| Po úpravě voleb se integrace znovu načetla | uložení voleb integraci znovu načte; tím se zruší běžící čekání odrušení a rozdělaná gesta. |

## Repairs

*Settings → System → Repairs* uvádí problémy integrace s přeloženým vysvětlením. Týkají se vypnutých notifikací, konfliktu výstupu, pulzu vyžadujícího potvrzení, pozastaveného výstupu, nepoužitelného uloženého stavu, jiného kusu na adrese, změněných schopností, nepodporovaného zařízení, čítače vypnutého v zařízení, selhání nastavení notifikací a hrany čítače (jen když jste se k nim přihlásili) a hlídače formátu událostí Home Assistant. Každá položka a její bezpečná akce: [recovery.md](recovery.md). Potvrzení pulzu a nový základ pozastaveného výstupu neposílají nic do relé; výslovné opakování konfliktu výstupu může vynutit uložený cíl, a tedy ovládat relé.

## Stažení diagnostiky

*Settings → Devices & services → Quido → (nabídka zařízení nebo záznamu) → Download diagnostics* vytvoří redigovaný výpis: model, firmware, počty, režim dotazování, dostupnost skupin, čítače platných/neplatných rámců, u výstupů požadovaný stav / zpětné čtení / konflikt / stav pulzu, pravidlo a stav doručení notifikací, stav hrany čítače a u každého kanálu čítače stav odhadu frekvence (`window_s`, `phase`, `overflows`, zámek obnovy). Neobsahuje **adresy, sériová čísla ani surová data** — výpis je prostě neobsahuje. Přesto si jej před přiložením k issue prohlédněte.

## Hlášení problému

Použijte <https://github.com/PavelPawlowski/ha-quido-spinel/issues>. Uveďte verzi integrace, verzi Home Assistantu, **jen model a verzi firmwaru** Quida, redigovanou diagnostiku a co jste dělali. Nikdy nezveřejňujte sériová čísla, MAC adresy, veřejné IP adresy, tokeny ani zachycenou komunikaci. Logy mohou obsahovat vaši lokální adresu; zakryjte ji.

## Známá omezení (konkrétně)

* Podporováno je pouze Quido ETH přes TCP; kompatibilita se všemi modely a firmware ETH se netvrdí ([support.md](support.md)).
* Stav pulzu je jen v paměti; pulz se nikdy neopakuje ani nepřehrává.
* Gesta vznikají jen z živých notifikací a po výpadku se nepřehrávají; čas události je čas Home Assistantu.
* Frekvence/příkon/průtok je odhad s omezeními v [counters.md](counters.md); čítač není fakturační měřidlo.
* Zrušení rozdělaného stisku na event entitě ve formátu Home Assistant spoléhá na soukromé vnitřnosti Home Assistantu ověřené jen na 2026.12.0 (nejlepší snaha, ne záruka). Selže-li kontrola, tato entita vstupu se stane `unavailable` s položkou v *Repairs* a formát *Quido* funguje dál ([gesture-formats.md](gesture-formats.md)).
* Chyby úložiště, které `Store` Home Assistantu jen zaloguje, integrace nezjistí ([configuration.md](configuration.md#úložiště-a-vypnutí-co-čekat)).
