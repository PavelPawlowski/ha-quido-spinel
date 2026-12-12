# Quido ETH (Spinel TCP) pro Home Assistant

<p align="center"><img src="docs/assets/quido-banner.png" alt="Quido ETH (Spinel TCP) pro Home Assistant" width="700"></p>

Vlastní integrace Home Assistantu **pouze pro I/O moduly Papouch Quido ETH** (USB, RS232/RS485, WIFI a další řady Quido nejsou podporovány) s binárním protokolem *Spinel formát 97* přes TCP
(Quido pracuje jako **TCP server**, Home Assistant se k němu připojuje). Licence MIT
(Copyright (c) 2026 Pavel Pawlowski). Anglická verze: [README.md](README.md).

> **Stav — přečtěte si.** Integraci vlastník otestoval na skutečném modulu Quido ETH s Home Assistantem; kromě toho běží
> automatické testy proti veřejnému manuálu výrobce a *simulátoru na loopbacku*.
> Dokumentace neuvádí konkrétní otestovaný model ani verzi firmware, neuvádí žádná čísla o časování a netvrdí
> kompatibilitu se všemi modely ani verzemi firmware Quido ETH. Instalace z veřejného Marketplace ověřena nebyla.
> Rozdíl mezi dokumentováno, simulováno a otestováno na hardwaru viz [docs/support.md](docs/support.md).

## Co dostanete

| Část Quida | Home Assistant |
| --- | --- |
| modul | jedno nadřazené zařízení (výrobce, model, firmware, sériové číslo) a diagnostický binární senzor *Připojení* (konektivita) |
| každý vstup | skutečné **podřízené zařízení** `Vstup N` s podle profilu: **binárním senzorem** (libovolná třída binárního senzoru nebo žádná, volitelná inverze), **gesty tlačítka** (jedna entita *událost*, primární entita podřízeného zařízení, + spouštěče zařízení) nebo **pulzním čítačem** (senzory); vstupy s čítačem a gesty mají navíc diagnostický binární senzor *Surový stav*, ve výchozím stavu vypnutý |
| každý výstup | podřízené zařízení s právě jednou nativní entitou: **přepínač**, **světlo** zap/vyp, **ventilátor** zap/vyp, **siréna** zap/vyp, jednoduchý **ventil** (zap = otevřeno, vyp = zavřeno, bez polohy) nebo hardwarově časované **pulzní tlačítko** |
| každý teploměr | podřízené zařízení `Teplota N` s teplotním senzorem |

Podřízená zařízení jsou *složení* v registru Home Assistantu (`ChildDeviceInfo`), ne `via_device`. Zachovají identitu, oblast, název
a štítky při změně profilu, typu, názvu, jazyka i IP adresy. Jedna konfigurace = jedna TCP relace na fyzické Quido.

## Požadavky

* Home Assistant **2026.12.0 a novější** (nativní spouštěče tlačítka a API podřízených zařízení). Testováno na **2026.12.0**, Python 3.14, se skutečným jádrem; maximální verze se nevynucuje.
* **Quido ETH** se Spinel formátem 97 v režimu **TCP server**. UDP ani Quido jako TCP klient se nepodporují.
* Textový název/verze `0xF3` musí uvádět řadu přesně `Quido ETH`; cokoli jiného (USB, RS, WIFI, zařízení jiné než Quido) se odmítne chybou „podporováno je pouze Quido ETH“. Použitelný text `0xF3` je **nutný**: zařízení, které jej odmítne, neodpoví nebo vrátí poškozený text, je odmítnuto (chyba „žádný použitelný název/verze“), i když jeho výrobní údaje a počty vypadají věrohodně. Některý starší firmware tak může být odmítnut (neznámo, že selžou všechna stará zařízení); pokud je to váš případ, založte issue jen s modelem a verzí firmwaru — nikdy ne sériová čísla, MAC adresy ani zachycenou komunikaci.
* Počty vstupů/výstupů/teploměrů se čtou ze zařízení strojově čitelným požadavkem `0xF3`, kdykoli na něj zařízení odpoví. Manuál výrobce uvádí jen to, že firmware 4.50 tento požadavek přidal; o podpoře rozhoduje skutečná odpověď zařízení, ne číslo firmwaru.
  Jen když zařízení na požadavek výslovně odpoví „neplatná instrukce“ (ACK 02), počty se odvodí z přesných řetězců modelu `Quido ETH 3/0`, `10/1`, `4/4`, `8/8`, `30/3`, `60/3`, `100/3`, `0/2`, `2/2`, `2/16` a `2/32` (platný text `0xF3` svázaný s výrobní identitou je přesto nutný; timeout, poškozený text či jiná chybová odpověď se odmítne; nulový počet vstupů či výstupů je povolen jen u `3/0` a `0/2`).
  Seznam vychází z katalogu kombinací kanálů výrobce (<https://en.papouch.com/io-modules/quido/ethernet/>); jde jen o důkaz *modelů*. Co starší firmware skutečně odpovídá, **není známo**, a výsledek pro jednotlivý uvedený řetězec není zaznamenán.
* Žádný konkrétní model ani firmware není uváděn jako ověřený a úplná kompatibilita se netvrdí (viz [docs/support.md](docs/support.md)).

## Příprava Quida (integrace ve výchozím stavu nastavení zařízení jen čte)

1. Nastavte síťový režim **TCP server** a poznamenejte si lokální **datový TCP port** (ne port webu ani Modbusu).
2. *Notifikace změn* (jednovstupové `0x15` a/nebo celovstupové `0x10`) jsou potřeba pro okamžité vstupy a gesta tlačítek. Bez nich integrace jen dotazuje (výchozí 30 s), zobrazí upozornění v *Opravách* a **gesto tlačítka nemůže vzniknout**. Dvě cesty:
   * **Ponechat nastavení Quida (výchozí):** zapnete je sami v Quidu (např. Spinel Terminal nebo web zařízení). Integrace je jen *čte* a žádná nastavení notifikací nezapisuje; částečná maska či zapnuté oba režimy se ponechají tak, jak jsou, a neopravují se. Pokrytí je sjednocením obou režimů (režim jednoho vstupu pokrývá všechny vstupy, maska ve formátu 97 maskované vstupy); zobrazuje se v diagnostice a Opravách, ale **nerozhoduje o dostupnosti entity gesta** — ověřená živá notifikace se k logice gest dostane vždy, i když čtení konfigurace selhalo. Dotazování jen obnovuje úrovně vstupů a nikdy nevytvoří stisk, uvolnění, kliknutí ani podržení. Upozornění v Opravách se objeví jen tehdy, když není pokryto nic.
   * **Spravovat notifikace automaticky (výslovné přihlášení):** běžící integrace smí notifikace zapnout a nastavit masku (preferuje jednovstupový režim, jinak celovstupový se všemi známými vstupy), vždy ověřeno zpětným čtením. **To může ovlivnit jiné klienty téhož Quida a krátce přerušit události vstupů**; zapisuje jen nastavení notifikací (`0x10`/`0x15`, pro všechny vstupy zařízení) a až po ověření identity a schopností zařízení; volba sama o sobě nemění filtry, síť ani názvy a je oddělená od ovládání výstupů a správy hrany čítačů. Přečtená konfigurace není důkazem, že notifikace dorazí do Home Assistantu, a selhání či nejistý výsledek se hlásí, neopakuje se naslepo ani se nevrací zpět. Přepnutí zpět na *Ponechat* ani vypnutí integrace zařízení nevrací a předchozí konfiguraci neobnoví. Volba je v kroku nastavení nebo v *Možnosti → Obecné*; kontrola připojení při nastavení nikdy nezapisuje.
   „Nastaveno“ (přečteno ze zařízení) není „doručení pozorováno“ (od posledního nastavení nebo obnovy spojení přišla skutečná zpráva o vstupu); diagnostika ukazuje obojí zvlášť.
3. Pro pulzní čítače nastavte v zařízení režim čítače (hrany) a vstupní filtr. Ve výchozím stavu integrace jen čte režim čítače (vstupní filtr se nečte, nezobrazuje ani nespravuje) a samotná volba profilu čítače není souhlas se zápisem. Volitelně lze u každého čítacího vstupu zvolit *Spravovat hranu čítače* (náběžná/sestupná/obě) a potvrdit ji: integrace pak po novém přečtení režimu zapíše režim jen tohoto jednoho vstupu, jen pokud se liší a nejvýše jednou za bootstrap (nový povolený pokus začíná každé nové spojení, nový bootstrap na témže spojení po opětovném zapnutí podřízeného zařízení nebo po poklesu doby běhu Quida a výslovné opakování v Opravách), nikdy selektor 0. **To může hardwarový čítač vynulovat** (Home Assistant si ponechá součty a začne novou základní hodnotu, ale impulzy v nejistém okně nelze obnovit a frekvence zůstane neznámá, dokud nebudou souvislé vzorky) a ovlivní to jiné spotřebitele; ztracená odpověď neznamená, že se nic nestalo, a výsledek se ověřuje zpětným čtením. Nedotkne se vstupního filtru ani jiných kanálů; opuštění správy ponechá zařízení tak, jak je, bez automatického návratu.
4. Zavřete jiné klienty Spinelu (např. Spinel Terminal): některé firmware přijímá jen jednu relaci.

## Instalace

*Veřejný Marketplace/HACS (neověřeno):* Nastavení → Marketplace → *Přidat z odkazu* →
`https://github.com/PavelPawlowski/ha-quido-spinel` → Integrace → Instalovat → případně restart.

*Ruční:* zkopírujte složku `custom_components/quido_spinel` do `config/custom_components/`, restartujte Home Assistant, pak
Nastavení → Zařízení a služby → **Přidat integraci** → *Quido ETH (Spinel TCP)* → adresa a datový port. Kontrola připojení v průvodci se připojí jen na tuto adresu, přečte výrobní údaje, počty vstupů/výstupů a název/verzi a nic nezapisuje; stav notifikací nečte. Záznam se vytvoří po potvrzení a pak běží podle zvolených pravidel (Ponechat nebo Automaticky u notifikací, hrana čítače u vstupu, výstupy).

**Aktualizace:** nahraďte složku (nebo aktualizujte přes Marketplace) a restartujte; uložené cíle a součty čítačů zůstanou.
**Návrat na starší verzi:** starší verze odmítne novější schéma úložiště (objeví se oprava, nic se nepřepíše); nainstalujte
novější verzi znovu nebo záznam odeberte. **Odebrání vs odinstalace:** *odebrání záznamu* smaže uložené cíle,
účetní knihy čítačů a metadata názvů tohoto zařízení a nikdy nepřepne výstup; *odinstalace kódu* ponechá záznam i úložiště (záznam se pak nenačte).
Opětovné načtení uložený stav nezapomíná.

## Vstupy

* **Binární senzor** — libovolná třída nabízená vaším Home Assistantem, nebo žádná. Inverze je na třídě nezávislá. Třída nastavená přes
  *Nastavení → Entity → Zobrazit jako* má přednost a nikdy se nepřepisuje.
  Hlavní binární senzor má dva atributy: `inverted` (vaše volba inverze) a `raw_state` (poslední úroveň vstupu přečtená z Quida *před* inverzí, `true` = vstup je na vodiči aktivní). Když je vstup nedostupný nebo neznámý, je `raw_state` `null`, nikdy poslední hodnota
  prezentovaná jako aktuální. Samotný stav inverzi respektuje. Diagnostický binární senzor *Surový stav* u vstupů s gesty a čítačem ukazuje skutečnou surovou úroveň a volbu inverze ignoruje (logika gest a čítačů inverzi používá); je ve výchozím stavu vypnutý.
  **Zpoždění zveřejnění** (pro každý vstup, nastavení → vstup → binární senzor): 0 až 10000 ms po 50, výchozí 0 = okamžitě (stávající položky zůstávají okamžité). Režim *pevné okno* (výchozí): první změna spustí čekání, další změny jeho konec neposouvají a na konci se zobrazí nejnovější úroveň. Režim *restart při změně*: každá další skutečná změna spustí celé čekání znovu. Pokud je úroveň na konci shodná s již zobrazenou, nic se nemění (žádný vymyšlený mezistav ani hrana). `state`, `raw_state` a `inverted` vždy popisují **zveřejněnou** úroveň, takže během zpoždění je `raw_state` zveřejněná úroveň před inverzí, ne aktuální stav vodiče. Při ztrátě spojení je senzor okamžitě nedostupný a všechna čekání se zruší; po obnovení se čerstvě přečtená úroveň zobrazí bez zpoždění a nic z doby před výpadkem se nepřehrává. První stav po spuštění se také zobrazí bez zpoždění. Běžící čekání doběhne s hodnotami, se kterými začalo; uložení nastavení integraci znovu načte a běžící čekání zruší. Čítače, gesta a diagnostický senzor *Surový stav* nejsou nikdy zpožděny a do Quida se nic nezapisuje. Zpoždění zpomaluje skutečné změny a může skrýt krátké pulzy (pulz, který přesahuje konec již běžícího pevného okna, se přesto může zveřejnit); dotazování ani notifikace nezaručí, že bude zachycen každý zákmit. Automatický důkaz: simulátor s řízenými hodinami; pro tuto funkci není ze souhrnného testování vlastníka na skutečném Quidu ETH zaznamenán samostatný výsledek.
* **Gesta tlačítka** — Quido hlásí jen surové hrany; gesta rozpoznává tato integrace z živých notifikací (nikdy z dotazování) a nabízí je jako jednu entitu *událost* (primární entita podřízeného zařízení vstupu, pojmenovaná stejně, např. *Tlačítko Pracovna*) a jako spouštěče zařízení `press`, `release`, `click_1 … click_N`, `hold_1 … hold_N` na podřízeném zařízení vstupu. Události se zastaví, dokud je vstup nedostupný nebo je vypnutá jeho event entita či podřízené zařízení; rozdělaný klik se zahodí a po obnovení se už nedokončí. Gesta se zahodí při odpojení, opětovném načtení nebo změně nastavení a nikdy se nepřehrávají.
  Výsledek kliků se oznámí po *mezeře* (kromě N-tého kliku, který je okamžitý). Stisk delší nebo rovný *T* je dlouhý (úrovně v T, 2T, … N×T, každá jednou); dlouhý stisk zruší nedokončenou sérii kliků.
  Typy událostí podle *Formátu události* nastaveného u vstupu: **Quido** (výchozí) `press`, `release`, `click_1 … click_N`, `hold_1 … hold_N`; **Home Assistant** `press_start`, `press_end`, `single_press`, `multi_press` s `press_count`, `long_press_start`, `long_press_end`, použitelné s nativními spouštěči tlačítka. Entita nabízí jen typy událostí zvoleného formátu; její atributy odpovídají zvolenému formátu a mezeru neobsahují. Podrobnosti: [docs/gesture-formats.cs.md](docs/gesture-formats.cs.md).
  Volby (v UI *Počet úrovní*, *Krok držení T*, *Mezera multiklik*, *Formát události*): **Počet úrovní N** 1–10 (výchozí 4; jedno společné nastavení pro počty kliků 1…N *i* úrovně držení 1…N), **krok držení T** 100–10000 ms po 10 (výchozí 250), **mezera** 100–1000 ms po 10 (výchozí 200). Jen celá čísla, bez zaokrouhlování. Čas události je čas Home Assistantu, ne fyzického stisku.
* **Pulzní čítač** (prvních 60 vstupů): senzory, které vyberete v možnostech čítače (výchozí: *Celkem pulzů*; k dispozici *Surový čítač*, *Celkem pulzů*, *Pulzů od posledního čtení*, *Frekvence pulzů* a — jen s jednotkou a koeficientem — *Energie kWh* / *Objem m³* a *Příkon W* / *Průtok m³/h*; koeficient = pulzů na kWh nebo na m³). Hardwarový čítač se ve výchozím stavu
  jen čte (integrace neposílá reset ani odečet čítače; nulovat jej smí jen výše popsaná zvlášť potvrzená správa hrany jednoho vstupu, jako vedlejší účinek zápisu režimu). Reset, přetečení a dlouhý výpadek se rozpoznávají z doby běhu zařízení a vámi zadané meze frekvence (výchozí 50 hran/s, rozsah 0,001–10000); nejednoznačná období
  se zapíší jako **mezery v datech**, nehádají se. Není to fakturační měřidlo. Změna koeficientu se týká jen budoucích pulzů. *Frekvence pulzů*, *Příkon* a *Průtok* jsou **odhad** z času mezi pozorovanými přírůstky čítače (volba u vstupu *Okno výpočtu / timeout*, 10–3600 s, výchozí 60): po restartu, znovupřipojení nebo selhaném čtení jsou neznámé, dokud se neuvidí další přírůstek, a přesně 0 jsou až po celém okně bez zjištěného pulzu (odhad z timeoutu, ne důkaz, že příkon je skutečně nulový); viz [docs/metering.md](docs/metering.md). V Možnostech → *Čítač: počáteční stav / korekce / vynulování* můžete s potvrzením jednou přičíst počáteční odečet měřidla, upravit přepočtený součet nebo jej vynulovat — jen v Home Assistantu: tyto tři akce hardwarový čítač nikdy nezapisují (režim čítače zapisuje, `0x6A`, jen zvlášť potvrzená správa hrany jednoho vstupu výše; viz [docs/metering.md](docs/metering.md)).

## Výstupy

* Typ se volí u každého výstupu v *Možnostech*. Samotná změna typu relé nesepne (uložený cíl s autoritou Home Assistantu se může později obnovit po opětovném připojení nebo načtení).
* **Autorita** — *Home Assistant* (výchozí): poslední požadavek se uloží a po restartu či obnově spojení se obnoví, jakmile je ověřena
  identita zařízení (rozsvícené světlo se tedy po výpadku proudu zase rozsvítí — ujistěte se, že to chcete). *Zařízení*: vždy vyhrává
  stav zařízení a nic se neobnovuje.
* Entity ukazují **zpětné čtení** ze zařízení; požadovaný stav a příznaky `pending`/`conflict` jsou atributy. Pokud výstup stále mění
  něco jiného, vynucování se po třech pokusech zastaví a v *Opravách* jej lze zkusit znovu. Dotazování, obnova spojení ani restart tento zámek konfliktu nikdy nezruší; zruší jej jen vaše výslovná akce — oprava v Opravách, nový výslovný příkaz od vás, výslovná změna autority nebo typu výstupu či obnovení pozastaveného výstupu.
* **Pulzní tlačítko** — délka 0,5–127,5 s po 0,5 s. Odešle se jeden hardwarově časovaný povel, nikdy se neopakuje, neřadí do fronty ani nepřehrává a integrace výstup sama nikdy nevypne.
  Konec pulzu se automaticky ověří (jen čtením) krátce po `délce + 0,1 s`. Při ztrátě odpovědi je výsledek *neznámý*: ve výchozím **režimu pulzu *Čekat*** jsou další pulzy blokovány, dokud se neověří nečinnost
  zařízení nebo to nepotvrdíte v *Opravách*; pulz je také odmítnut, dokud relé čte jako zapnuté nebo běží hardwarový časovač. U každého výstupu lze zvolit režim **Restartovat** (Možnosti → výstup): nový výslovný stisk pak
  může přepsat běžící nebo neověřený pulz i při zapnutém výstupu; kratší nový pulz může zkrátit starší. Stisk při nedostupném Quidu se odmítne a nikdy se neřadí do fronty; stisk, který se překrývá s odesíláním předchozího stisku, se v obou režimech odmítne (vlastník zatím nerozhodl, zda místo toho řadit do fronty).
  **Stav pulzu se drží jen v paměti (nic se neukládá): restart nebo znovunačtení Home Assistantu ho zapomene, historie dřívějších pulzů se ztratí a skutečný časovač v zařízení ani fyzický stav zátěže se tím neprokazuje.**
* Offline: nové příkazy se odmítnou chybou, nic se nezařazuje do fronty, požadované stavy zůstanou; po obnovení spojení a ověření identity se obnoví poslední cíl s autoritou Home Assistantu.
* **Ventil** je jen jiné zobrazení téhož relé zap/vyp (zap = otevřeno, vyp = zavřeno, bez polohy): přepnutí mezi přepínačem, světlem, ventilátorem, sirénou a ventilem zachová uložený stav a nic neodešle.
* Vypnutí podřízeného zařízení kanálu (nebo nadřízeného, nebo vypnutí integrace) zruší každý zápis, který ještě nedošel do soketu; zápis již odeslaný nelze vzít zpět. Vypnutí, znovunačtení ani odebrání integrace nikdy nevypne výstup.

## Názvy

Uživatelský název v Home Assistantu > první převzatý název z hardware při vytvoření podřízeného zařízení > přeložený náhradní název s fyzickým
číslem (Vstup 3, Přepínač 3, Světlo, Ventilátor, Siréna, Ventil, Pulz). Názvy z hardware se jen čtou, jen ASCII (jiné kódování
→ náhradní název); opětovné načtení vaše názvy nikdy nepřepíše.

## Dotazování, atributy kanálů a úložiště

* **Obecný interval** (výchozí 30 s, 5–300 s) obnovuje vstupy, výstupy a teplotu. **Interval hardwarových čítačů** (výchozí 5 s, 1–60 s) čte jen hardwarové čítače nastavených čítačových vstupů a bez nich nedotazuje vůbec. Kratší interval čítačů více zatěžuje Quido i Home Assistant; 30 s / 5 s je výchozí návrh, nikoli certifikované nastavení.
* Každá entita *kanálu* (vstup/výstup) má atributy `physical_channel` (celé číslo) a `channel_type` (`input` nebo `output`); nadřazené zařízení je nemá. V nastavení ukazují výběry kanálů číslo a aktuální název podřízeného zařízení v Home Assistantu.
* Nezměněné čítače se při každém čtení nezapisují do úložiště; každý pulz, změna stavu nebo starý trvalý kontrolní bod se uloží.
* **Omezení úložiště:** integrace používá standardní úložiště Home Assistantu (`Store`). Hlásí-li úložiště chybu výjimkou (poškozený nebo cizí soubor, selhávající backend), nic se do zařízení neodešle a změna se nepovažuje za uloženou. **Známé omezení:** když disk zápis odmítne, `Store` Home Assistantu chybu pouze zaloguje a integraci ji nesdělí; v tomto vzácném případě integrace neví, že uložení selhalo, a může přesto přepnout výstup nebo započítat impuls, přičemž stav na disku může zaostávat. Uložení přijaté ve chvíli, kdy se Home Assistant už vypíná, zapíše později sám Home Assistant a nelze je zrušit. Pád nebo výpadek napájení může ztratit poslední změnu (bez záruky fsync).
* **Vypnutí:** jakmile se Home Assistant začne vypínat, integrace se zastaví tak brzy, jak to veřejný signál vypnutí Home Assistantu dovolí: od té chvíle neodešle zařízení žádný nový požadavek (ani čtení, ani zápis, včetně ručních opakování), odmítá povely, přestane dotazovat i znovu připojovat, zahodí čekající časovače gest, nedokončí nastavení, které právě probíhalo, a zavře spojení, aniž by čekala na zařízení. Bajty, které už byly předány síti, nelze vzít zpět. Omezení: položka nastavená úplně poprvé poté, co Home Assistant už spustil své úlohy vypnutí, signál nedostane.

## Konfigurace kanálů jako YAML (export / import)

*Konfigurovat → Export / Import konfigurace kanálů (YAML)* exportuje nastavení Home Assistantu pro všechny vstupy a výstupy (profil/typ, volby,
uživatelský název a oblast zařízení kanálu; bez adresy, `entity_id`, živých stavů a hodnot čítačů) a importuje soubor s libovolnou podmnožinou kanálů. Uvedený
kanál nahradí celé své nastavení, neuvedené se nemění, kanály nad rozsahem modelu se s upozorněním vynechají, oblasti už musí existovat a import se před
jedním reloadem integrace ověří, zobrazí v náhledu a potvrdí. V options flow Home Assistantu není tlačítko ke stažení: exportovaný text zkopírujte; import přijme vložený
text nebo nahraný soubor. Součástí je JSON Schema pro VS Code. Automatický důkaz: simulátor a Home Assistant v procesu; pro tuto funkci není ze souhrnného testování vlastníka na skutečném Quidu ETH zaznamenán samostatný výsledek. Podrobnosti:
[docs/import-export.cs.md](docs/import-export.cs.md).

**Výměna Quida (0.1.10).** Každá identita v Home Assistantu (zařízení, unikátní ID entit, spouštěče) používá stabilní logické ID, zatímco fyzický kus se ověřuje při každém připojení, takže *Konfigurovat → Vyměnit zařízení Quido* přesune záznam na jiný fyzický kus a zachová entity_id, názvy, oblasti, automatizace i součty měřičů. Náhled uvádí společné/nové/chybějící kanály a fyzické důsledky znovunačtení; chybějící kanály se nikdy automaticky nemažou; nový čítač začne novou základnu a zapíše se jedna mezera v datech. *Překonfigurovat* jen mění adresu téhož kusu (funguje i když vlastní spojení integrace obsazuje jediného klienta Quida). Automatický důkaz je simulovaný; žádný scénář výměny na skutečném hardwaru není zvlášť zaznamenán (souhrnné hlášení vlastníka tím není zpochybněno). Podrobnosti: [docs/replacement.cs.md](docs/replacement.cs.md).

## Chyby a Opravy

Chyby služeb jsou přeložené (např. *Quido je offline; příkaz nebyl zařazen do fronty*). Položky Oprav: notifikace vypnuty, konflikt výstupu
(zkusit znovu), pulz vyžaduje potvrzení (jen když nelze ověřit konec pulzu; běžný pulz se ověří automaticky `délka + 0,1 s` po spuštění a nic nevyvolá), pozastavený výstup (obnovit), nepoužitelný uložený stav, jiné zařízení na adrese, změněné schopnosti, nepodporované zařízení,
čítač vypnutý v zařízení, notifikace se nepodařilo nastavit (jen v automatickém režimu), hranu čítače se nepodařilo použít (jen u spravovaných vstupů), formát událostí Home Assistant vypnutý u vstupu (viz níže) a nepoužitelný uložený záznam čítače (z Oprav jej opravit nelze). Potvrzení pulzu a nový základ pozastaveného výstupu neposílají povel do relé a neopravňují jiná nastavení výstupu; výslovné opakování konfliktu může vynutit uložený cíl, a tedy ovládat relé; opakování nastavení notifikací a hrany čítače nejprve čte zařízení a smí zapsat jen dokud je tato volba stále zapnutá. Viz [docs/recovery.md](docs/recovery.md).

## Omezení kompatibility formátu událostí Home Assistant

Zrušení rozdělaného stisku na event entitě ve formátu Home Assistant spoléhá na soukromé vnitřnosti `EventEntity` Home Assistantu, které jsou ověřeny jen na Home Assistantu 2026.12.0 (nejlepší snaha, ne záruka). Integrace je za běhu kontroluje; selže-li kontrola, event entita ve formátu Home Assistant příslušného vstupu se stane `unavailable` s Opravou, a formát *Quido* takové vnitřnosti nepotřebuje. Podrobnosti: [docs/gesture-formats.cs.md](docs/gesture-formats.cs.md).

## Diagnostika

Redigované stažení: model, firmware, počty, režim dotazování, dostupnost skupin, čítače platných/neplatných rámců, u výstupů požadovaný stav /
zpětné čtení / konflikt / stav pulzu, politika a stav doručení notifikací, stav hrany čítače. Bez adres, sériových čísel a surových dat (výpis je prostě neobsahuje).

## Vývoj

```
python -m pytest tests -q        # vyžaduje venv s homeassistant==2026.12.0
```
Kanonický návrh: [docs/design.md](docs/design.md) · protokol: [docs/protocol.md](docs/protocol.md) · sledovatelnost A01–A23:
[docs/traceability.md](docs/traceability.md) · rozsah: [docs/requirements-freeze.md](docs/requirements-freeze.md) · přispívání: [docs/contributing.md](docs/contributing.md).
