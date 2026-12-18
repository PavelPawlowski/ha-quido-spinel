# Formáty gest tlačítka

**Jazyk:** [English](../en/gesture-formats.md) · Česky &nbsp;|&nbsp; Zpět na [rozcestník](index.md)


Schváleno vlastníkem (výjimku „rozpoznávání gest v softwaru“ vlastník akceptoval). Minimální Home Assistant **2026.12.0**.

## Co se rozpoznává a kým

Modul Quido hlásí jen surové hrany vstupu. **Tato integrace** z živých ověřených oznámení (nikdy z pollu ani
snapshotu) rozpoznává stisky, uvolnění, série kliků a úrovně držení, jedním rozpoznávačem na vstup. Nic z toho
nehlásí hardware: rozpoznávání je softwarové. Souhrnné hlášení vlastníka o testování na skutečném Quidu ETH není zpochybněno; výsledek pro jednotlivou funkci ani údaj o časování se nezaznamenává. Společné N (1..10, výchozí 4), krok držení T
(100..10000 ms po 10, výchozí 250) a mezera mezi kliky mají stejný význam: série se měří **uvolnění → další stisk**;
N-té krátké uvolnění dokončí sérii okamžitě; stisk ≥ T je dlouhý (uvolnění přesně v T je dlouhé); úroveň držení k
nastane jednou v čase k×T, k ≤ N.

## Formát události (u každého vstupu, volba `gesture_format`)

| Hodnota | Význam |
|---|---|
| `quido`, v UI *Quido (press, release, click_N, hold_N)* (výchozí, i když chybí nebo je neznámá) | typy `press`, `release`, `click_1 … click_N`, `hold_1 … hold_N` |
| `home_assistant`, v UI *Home Assistant (standardní události tlačítka)* | standardní typy událostí tlačítka Home Assistantu (níže) |

V obou formátech je jedna hlavní event entita na tlačítkový vstup; unique id, entity id, název i zařízení se nemění.
Entita nabízí jen typy událostí zvoleného formátu. Automatizace mají porovnávat typy uvedené níže nebo používat spouštěče zařízení. Atributy entity
odpovídají zvolenému formátu a mezeru neobsahují. Změna formátu entitu znovu načte; všechny rozdělané kliky a časovače držení
se zruší bez syntetické události.

### Formát Quido
Volba v UI: *Quido (press, release, click_N, hold_N)*.

`press` a `release` pro každou fyzickou hranu (i uvolnění dlouhého stisku, atributy `duration_ms`, `hold_level`);
`click_k` právě jednou za dokončenou sérii (atribut `count`); `hold_k` jednou za úroveň (`level`). Na cestě k
`click_3` se nevysílá `click_1` ani `click_2`.

### Formát Home Assistant
Volba v UI: *Home Assistant (standardní události tlačítka)*.

| Událost | Kdy | Atributy |
|---|---|---|
| `press_start` | každý fyzický stisk | |
| `press_end` | uvolnění **krátkého** stisku | `duration_ms` |
| `single_press` | série dokončená právě jedním klikem | |
| `multi_press` | série dokončená 2..N kliky (deklarováno jen pro N ≥ 2) | `press_count` |
| `long_press_start` | jednou, při dosažení prvního prahu T | |
| `long_press_end` | uvolnění dlouhého stisku | `duration_ms` |

Ověřeno proti zdrojům Home Assistantu 2026.12.0: nativní spouštěč `held` a podmínka `is_being_held` považují
**jakoukoli další událost** entity za konec držení. Proto se mezi `long_press_start` a `long_press_end` na entitě
nevysílá nic (žádné `hold_2..N`, `press_end`, klik). Jde o záměrnou odchylku od „každé logické gesto na entitě“;
úrovně držení zůstávají jako spouštěče zařízení. Nativní spouštěč `pressed` se spustí jednou na `single_press`
(nebo na `multi_press` se shodným `press_count`). Standardní slovník HA nemá událost pro stisk člena série, proto
`press_start` a `press_end` přicházejí i u každého kliku série, před jediným výsledkem. Entita ve formátu HA má
vlastní překladový klíč (`gestures_home_assistant`), Quido zůstává na `gestures`.

## Spouštěče zařízení

`press`, `release`, `click_1 … click_N`, `hold_1 … hold_N` (popisky, tvar konfigurace i id zařízení beze změny)
existují v **obou** formátech. Rozpoznávač je předává přes lokální dispatcher signál integrace (podle otisku
zařízení a vstupu), ne ze stavu event entity, takže `hold_2` se spustí i ve formátu HA, kde ho entita neukazuje.
Každý spouštěč se vyvolá právě jednou za gesto; dvě samostatné automatizace na stejný spouštěč se vyvolají obě;
odpojení automatizace odstraní její posluchač; reload ponechá připojené posluchače a zahodí rozdělaná gesta.

## Dostupnost a životní cyklus

Každé odeslání gesta — i z časovače — se kontroluje synchronně: podřízené zařízení je zapnuté, hlavní event entita vstupu
existuje (je zapnutá) a je dostupná (ověřená identita, skupina vstupů v provozu). Jinak se nedoručí nic, ani entitě, ani
spouštěčům zařízení. Selhání čtení vstupů, odpojení, unload, reload nebo změna profilu zruší všechny rozdělané časovače
kliků i držení; po obnovení se rozpoznávač znovu aktivuje jen z čerstvě přečteného uvolněného stavu, takže se nic
nepřehrává. Dostupnost gest nezávisí na ověření konfigurace oznámení.
Dokud je skupina vstupů nedostupná, žádné živé oznámení rozpoznávač nekrmí; po obnovení se znovu aktivuje jen z čerstvě
přečteného uvolněného stavu (nebo živého uvolnění), nikdy z hrany zaznamenané během výpadku.
Při ztrátě kontinuity (výpadek, odpojení, reload, restart) event entita **zapomene** rozdělaný (nedokončený) stisk či držení, které ukazovala
(stav `unknown`, bez `event_type`, jako nová entita), místo aby vysílala syntetickou událost; nativní podmínka
`button.is_being_held` tak neplatí pro tlačítko, které rozpoznávač už nesleduje. Dokončené události (uvolnění, výsledky kliků)
zůstávají jako historie; obnovený typ události, který entita aktuálně nenabízí (např. po snížení N nebo změně formátu), se zahodí. HA nenabízí podporované API pro smazání
poslední události, proto integrace nuluje name-mangled sloty poslední události v `EventEntity` (test hlasitě selže, pokud je
pozdější HA přejmenuje).

### Kontrola kompatibility — nejlepší snaha, ne záruka
Nulování se opírá o vnitřnosti `EventEntity` Home Assistantu, které **nejsou podporované API** a byly ověřeny **jen na Home
Assistantu 2026.12.0**; stejné názvy v pozdějším vydání neznamenají stejný význam a žádná maximální verze HA se nevynucuje.
Proto je formát událostí Home Assistant za běhu hlídán (strukturou i chováním):
* při přípravě entity musí odhozená sonda (nikdy nepřidaná do Home Assistantu, nic se nepublikuje ani nevyvolá) zaregistrovat
  událost a nulování ji musí vyprázdnit;
* každé nulování na skutečné entitě se ověřuje (musí poté vypadat prázdně); jakákoli chyba při nulování či ověřování se zachytí
  na hranici adaptéru (zrušení úlohy se nepolyká) a uzavře jen daný vstup, takže problém jednoho vstupu nepřeruší zrušení
  sousedů ani celé skupiny vstupů;
* každá skutečná událost se na entitě ověří **před odesláním spouštěče zařízení**: typ a atributy musí být mapované a časová
  značka stavu se musí lišit od předchozí (Home Assistant 2026.12.0 řadí události striktně, i při zmrazených hodinách, takže
  rychlá legitimní série se nehlásí; budoucí HA, který dovolí dvěma událostem stejnou značku, by entitu uzavřel — bezpečným
  směrem). Gesta, která z návrhu nemají událost entity (úrovně držení nad 1), vyžadují jen dostupnou ověřenou entitu. Odmítnutá
  událost se nikdy nepublikuje (entita přejde do `unavailable`) a její spouštěč zařízení se nevyvolá. Formát Quido spouštěče
  zařízení touto kontrolou nepodmiňuje.
Selže-li kterákoli kontrola, **event entita ve formátu Home Assistant** daného vstupu se okamžitě publikuje jako `unavailable`
(dříve, než by se zastaralá událost mohla ukázat), nic se nedoručuje ani jí, ani spouštěčům zařízení a Oprava („Formát událostí
Home Assistant je vypnutý“) říká, co dělat: zvolit u vstupu formát *Quido (press, release, click_N, hold_N)* nebo integraci aktualizovat. Nic se nevymýšlí (žádné
`long_press_end`/`press_end`), nic se nemění v nastavení, výstupy, čítače ani ostatní vstupy to neovlivní a znovu ověří až nové
načtení. Formát Quido tyto vnitřnosti pro nativní logiku držení nepotřebuje (standardní typy držení nedeklaruje); nevymazatelný
zastaralý nedokončený stisk je tam jen kosmetický, proto se tento formát nehlídá (zapíše se varování).
Kontrola je jen strukturální a behaviorální a neprokazuje shodu s budoucí sémantikou Home Assistantu. Aktualizace entity a odeslání spouštěče zařízení probíhají jedno po druhém ve stejném callbacku smyčky událostí; žádná atomická transakce mezi nimi neexistuje a změna sémantiky, při níž se typ, atributy i časová značka chovají podle očekávání, se nezjistí.

## Mezera mezi kliky

Výchozí hodnota pro nový nebo chybějící údaj: **200 ms**. Volba: 100..1000 ms po 10. Uložená
hodnota se nikdy nemigruje ani nezaokrouhluje: uložených 100 zůstane 100; formulář ji zobrazí a přijme beze změny
(i když měníte jen formát či jiné pole). Chybějící hodnota se liší od uložené (nezapisuje se zpět).

## Automatizace a Node-RED

* Spouštěče zařízení (`press`, `release`, `click_k`, `hold_k`) jsou v obou formátech stejné a nezávisí na slovníku událostí entity.
* Uzel „device“ trigger v Node-RED nabízí stejné typy spouštěčů zařízení. Skutečný Node-RED **nebyl** testován:
  v procesu byla ověřena jen API `device_automation` Home Assistantu (výpis, validace, připojení, callback).
  Ruční akceptace v Node-RED zůstává otevřená.
* Žádný samostatně zaznamenaný výsledek na hardwaru pro tuto funkci: automatický důkaz je simulovaný na loopbacku s řízeným časem (souhrnné hlášení vlastníka o testování na skutečném Quidu ETH není zpochybněno).
