# Vstupy, výstupy a teploměry

**Jazyk:** [English](../en/inputs-outputs.md) · Česky &nbsp;|&nbsp; Zpět na [rozcestník](index.md). Pulzní čítače mají vlastní příručku: [counters.md](counters.md).

Každý kanál Quida se v Home Assistantu stane skutečným **podřízeným zařízením** (`Vstup N`, výstup, `Teplota N`) pod jedním nadřazeným zařízením modulu. Podřízená zařízení zachovají identitu, oblast, název a štítky při změně profilu, typu, názvu, jazyka i IP adresy.

Nastavení otevřete přes *Settings → Devices & services → Quido → Configure*.

<p><a href="../assets/screenshots/quido-options-menu.png"><img src="../assets/screenshots/quido-options-menu.png" width="340" alt="Menu Quido options: General, Edit an input, Edit an output, Counter offset/adjustment/reset, Export, Import a Replace the Quido device"></a><br>
<sub>Menu <em>Quido options</em>: v této příručce se používají položky <em>Edit an input</em> a <em>Edit an output</em>. <a href="../assets/screenshots/quido-options-menu.png">V plné velikosti</a>.</sub></p>

## Vstupy

**Profil** vstupu zvolíte v *Edit an input*: *Binary input*, *Button gestures* nebo *Pulse counter*. *Invert* prohodí zap/vyp jen v Home Assistantu; nemění hardware ani to, co čítač počítá.

<p><a href="../assets/screenshots/input-28-profile-binary-input.png"><img src="../assets/screenshots/input-28-profile-binary-input.png" width="340" alt="Dialog profilu vstupu 28: Profile je Binary input, přepínač Invert vypnutý"></a><br>
<sub>Volba profilu vstupu 28 (<em>Binary input</em>). Stejný první krok nabízí i <em>Button gestures</em> a <em>Pulse counter</em>. <a href="../assets/screenshots/input-28-profile-binary-input.png">V plné velikosti</a>.</sub></p>

### Binární vstup

* Zvolte libovolnou třídu binárního senzoru nabízenou vaším Home Assistantem, nebo žádnou (generic on/off). Třída, kterou později nastavíte v *Settings → Entities → Show as*, má přednost a nikdy se nepřepisuje.
* Inverze je na třídě nezávislá. Hlavní binární senzor má dva atributy: `inverted` (vaše volba inverze) a `raw_state` (poslední úroveň vstupu přečtená z Quida *před* inverzí, `true` = vstup je na vodiči aktivní). Když je vstup nedostupný nebo neznámý, je `raw_state` `null`, nikdy poslední hodnota prezentovaná jako aktuální. Samotný stav inverzi respektuje. Vstupy s gesty a čítačem mají navíc diagnostický binární senzor *Raw state*, který ukazuje skutečnou surovou úroveň a volbu inverze ignoruje; je ve výchozím stavu vypnutý.

#### Zpoždění zveřejnění (odrušení)

Pro každý vstup: 0 až 10000 ms po 50, výchozí 0 = okamžitě.

<p><a href="../assets/screenshots/input-28-binary-sensor-publication-delay.png"><img src="../assets/screenshots/input-28-binary-sensor-publication-delay.png" width="340" alt="Dialog binárního senzoru vstupu 28: Device class None, Publication delay 0 ms, Delay mode Fixed window"></a><br>
<sub>Volby binárního senzoru vstupu 28: třída, zpoždění zveřejnění a režim zpoždění. <a href="../assets/screenshots/input-28-binary-sensor-publication-delay.png">V plné velikosti</a>.</sub></p>

* Režim *Fixed window* (výchozí): první změna spustí čekání, další změny jeho konec neposouvají a na konci se zobrazí nejnovější úroveň.
* Režim *Restart on every change*: každá další skutečná změna spustí celé čekání znovu, takže poslední úroveň se zobrazí až po celém zpoždění bez jakékoli změny.
* Pokud je úroveň na konci shodná s již zobrazenou, nic se nemění (žádný vymyšlený mezistav ani hrana).
* `state`, `raw_state` a `inverted` vždy popisují **zveřejněnou** úroveň. Při ztrátě spojení je senzor okamžitě nedostupný a všechna čekání se zruší; po obnovení se čerstvě přečtená úroveň zobrazí bez zpoždění a nic z doby před výpadkem se nepřehrává. První stav po spuštění se také zobrazí bez zpoždění.
* Čítače, gesta a diagnostický senzor *Raw state* nejsou nikdy zpožděny; do Quida se nic nezapisuje. Uložení voleb integraci znovu načte a běžící čekání zruší.
* Zpoždění zpomaluje skutečné změny a může skrýt krátké pulzy (pulz, který přesahuje konec již běžícího pevného okna, se přesto může zveřejnit); dotazování ani notifikace nezaručí, že bude zachycen každý zákmit. Automatický důkaz: simulátor s řízenými hodinami; pro tuto funkci není ze souhrnného testování vlastníka na skutečném Quidu ETH zaznamenán samostatný výsledek.

### Gesta tlačítka

Quido hlásí jen surové hrany; gesta rozpoznává tato integrace z **živých notifikací** (nikdy z dotazování) a nabízí je jako jednu entitu *event* (primární entita podřízeného zařízení vstupu, pojmenovaná stejně) a jako spouštěče zařízení `press`, `release`, `click_1 … click_N`, `hold_1 … hold_N`. Gesta proto potřebují zapnuté notifikace (viz [installation.md](installation.md)).

<p><a href="../assets/screenshots/input-28-button-gestures.png"><img src="../assets/screenshots/input-28-button-gestures.png" width="340" alt="Dialog gest vstupu 28: Number of levels 4, Hold step 250 ms, Multiclick gap 200 ms, Event format Quido"></a><br>
<sub>Volby gest vstupu 28 s výchozími hodnotami. <a href="../assets/screenshots/input-28-button-gestures.png">V plné velikosti</a>.</sub></p>

| Volba (popisek v UI) | Rozsah | Výchozí |
| --- | --- | --- |
| *Number of levels* N | 1–10 (jedno společné nastavení pro počty kliků 1…N *i* úrovně držení 1…N) | 4 |
| *Hold step T* | 100–10000 ms po 10 | 250 |
| *Multiclick gap* | 100–1000 ms po 10 | 200 |
| *Event format* | *Quido* nebo *Home Assistant* | *Quido* |

Jen celá čísla, bez zaokrouhlování. Pravidla: výsledek kliků se oznámí po *gap* (kromě N-tého kliku, který je okamžitý). Stisk delší nebo rovný *T* je dlouhý (úrovně v T, 2T, … N×T, každá jednou); dlouhý stisk zruší nedokončenou sérii kliků. Čas události je čas Home Assistantu, ne fyzického stisku.

Typy událostí podle formátu: **Quido** `press`, `release`, `click_1 … click_N`, `hold_1 … hold_N`; **Home Assistant** `press_start`, `press_end`, `single_press`, `multi_press` s `press_count`, `long_press_start`, `long_press_end`, použitelné s nativními spouštěči tlačítka. Entita nabízí jen typy událostí zvoleného formátu; její atributy odpovídají zvolenému formátu a mezeru neobsahují. Události se zastaví, dokud je vstup nedostupný nebo je vypnutá jeho event entita či podřízené zařízení; rozdělaný klik se zahodí a po obnovení se už nedokončí. Gesta se zahodí při odpojení, opětovném načtení nebo změně nastavení a nikdy se nepřehrávají. Podrobnosti a omezení kompatibility formátu Home Assistant: [gesture-formats.md](gesture-formats.md).

## Výstupy

**Typ** zvolíte u každého výstupu v *Edit an output*: **switch**, **light** zap/vyp, **fan** zap/vyp, **siren** zap/vyp, jednoduchý **valve** (zap = otevřeno, vyp = zavřeno, bez polohy) nebo hardwarově časované **pulse button**. Každé podřízené zařízení výstupu má právě jednu nativní entitu. Ventil je jen jiné zobrazení téhož relé: přepnutí mezi switch, light, fan, siren a valve zachová uložený stav a nic neodešle.

<p><a href="../assets/screenshots/output-2-switch-pulse-options.png"><img src="../assets/screenshots/output-2-switch-pulse-options.png" width="340" alt="Dialog výstupu 2: Type Switch, Authority Home Assistant (restore after restart), Pulse length 0.5 s, Pulse mode Wait"></a><br>
<sub>Volby výstupu 2: typ, autorita, délka pulzu a režim pulzu. Délka a režim pulzu platí jen pro pulzní tlačítko. <a href="../assets/screenshots/output-2-switch-pulse-options.png">V plné velikosti</a>.</sub></p>

* Samotná změna typu relé nesepne (uložený cíl s autoritou Home Assistant se může později obnovit po opětovném připojení nebo načtení).
* **Authority** — *Home Assistant* (výchozí): poslední požadavek se uloží a po restartu či obnově spojení se obnoví, jakmile je ověřena identita zařízení (rozsvícené světlo se tedy po výpadku proudu zase rozsvítí — ujistěte se, že to chcete). *Device*: vždy vyhrává stav zařízení a nic se neobnovuje.
* Entity ukazují **zpětné čtení** ze zařízení; požadovaný stav a příznaky `pending`/`conflict` jsou atributy. Pokud výstup stále mění něco jiného, vynucování se po třech pokusech zastaví a v *Repairs* jej lze zkusit znovu. Dotazování, obnova spojení ani restart tento zámek konfliktu nikdy nezruší; zruší jej jen vaše výslovná akce.
* **Offline:** nové příkazy se odmítnou chybou, nic se nezařazuje do fronty, požadované stavy zůstanou; po obnovení spojení a ověření identity se obnoví poslední cíl s autoritou Home Assistant (bez fronty).
* Vypnutí podřízeného zařízení kanálu (nebo nadřízeného, nebo vypnutí integrace) zruší každý zápis, který ještě nedošel do soketu; zápis již odeslaný nelze vzít zpět. Vypnutí, znovunačtení ani odebrání integrace nikdy nevypne výstup.

### Pulzní tlačítko

Délka 0,5–127,5 s po 0,5 s. Odešle se jeden hardwarově časovaný povel, nikdy se neopakuje, neřadí do fronty ani nepřehrává a integrace výstup sama nikdy nevypne. Konec pulzu se automaticky ověří (jen čtením) krátce po `délce + 0,1 s`.

* Režim pulzu **Wait** (výchozí): při ztrátě odpovědi je výsledek *neznámý* a další pulzy jsou blokovány, dokud se neověří nečinnost zařízení nebo to nepotvrdíte v *Repairs*; pulz je také odmítnut, dokud relé čte jako zapnuté nebo běží hardwarový časovač.
* Režim pulzu **Restart**: nový výslovný stisk může přepsat běžící nebo neověřený pulz i při zapnutém výstupu; kratší nový pulz může zkrátit starší.
* Stisk při nedostupném Quidu se odmítne a nikdy se neřadí do fronty; stisk, který se překrývá s odesíláním předchozího stisku, se v obou režimech odmítne.
* **Stav pulzu se drží jen v paměti (nic se neukládá): restart nebo znovunačtení Home Assistantu ho zapomene, historie dřívějších pulzů se ztratí a skutečný časovač v zařízení ani fyzický stav zátěže se tím neprokazuje.**

## Teploměry

Každý slot teploměru je podřízené zařízení `Teplota N` s teplotním senzorem. Jednotka se bere ze zařízení; nelze-li ji přečíst, je senzor nedostupný. Detekce čidla může trvat asi 10 s (manuál výrobce).

## Názvy

Uživatelský název v Home Assistantu > první převzatý název z hardware při vytvoření podřízeného zařízení > přeložený náhradní název s fyzickým číslem (Vstup 3, Přepínač 3, Světlo, Ventilátor, Siréna, Ventil, Pulz). Názvy z hardware se jen čtou, jen ASCII (jiné kódování → náhradní název); opětovné načtení vaše názvy nikdy nepřepíše. Každá entita *kanálu* (vstup/výstup) má atributy `physical_channel` (celé číslo) a `channel_type` (`input` nebo `output`).

## Mnoho kanálů najednou

Místo úprav 100 kanálů po jednom použijte export/import YAML popsaný v [import-export.md](import-export.md).
