# Výměna Quida (0.1.10)

**Jazyk:** [English](../en/replacement.md) · Česky &nbsp;|&nbsp; Zpět na [rozcestník](index.md)

**Průvodce výměnou** použijte, když je fyzické Quido nahrazeno jiným kusem (porucha, upgrade, stejný nebo jiný model).
**Není** to totéž co *Překonfigurovat* (stejný kus, nová IP adresa nebo port).

| | Překonfigurovat | Průvodce výměnou |
| --- | --- | --- |
| Kde | nabídka záznamu → *Překonfigurovat* | *Konfigurovat* záznamu (možnosti) → *Vyměnit zařízení Quido* |
| Fyzický kus | musí být **stejný** (porovnává se otisk) | musí být **jiný** (stejný se odmítne) |
| Mění | hostitele, port | hostitele, port, fyzickou identitu záznamu, počty, model |
| Staré zařízení | musí odpovídat | smí být vypnuté nebo nedostupné |

<p><a href="../assets/screenshots/replace-quido-device-host-redacted.png"><img src="../assets/screenshots/replace-quido-device-host-redacted.png" width="340" alt="Dialog Replace the Quido device (anglické rozhraní): vysvětlující text, pole pro hostitele s hodnotou překrytou šedým pruhem, datový TCP port 10001"></a><br>
<sub>První krok průvodce, <em>Replace the Quido device</em> (anglické rozhraní). Adresa zapsaná do pole je na obrázku překryta šedým pruhem; jinak nebylo nic upraveno. <a href="../assets/screenshots/replace-quido-device-host-redacted.png">V plné velikosti</a>.</sub></p>

## Identita (co zůstává a co se mění)

* Každý nový záznam dostane náhodné **logické ID** (32 hex číslic). Podle něj se tvoří **identifikátory nadřazeného/podřízených zařízení**,
  **unikátní ID entit**, signál gest a spouštěče zařízení. Nikdy se nemění, takže Home Assistant vidí před výměnou i po ní stejná zařízení a entity.
* **Fyzický otisk** (typ výroby + číslo kusu) je uložen zvlášť, je klíčem proti duplicitám (`entry.unique_id`) a ověřuje se vůči zařízení při **každém** připojení.
  Odpovídá-li jiný kus, je odmítnut (*nesouhlasí identita*) a nic se neobnoví ani nepřepne.
* Záznamy vytvořené před 0.1.10 logické ID nemají. **Záznamy bez logického ID nejsou pro výměnu podporovány; odeberte je a přidejte znovu.** Migrace takových
  záznamů se neposkytuje ani není schválena.
* Jedno fyzické Quido smí patřit jen jednomu záznamu: průvodce přidání to odmítne, druhý záznam se pro něj odmítne při spuštění (*duplicate_device*)
  a dvě souběžné výměny či přidání ke stejnému kusu nemohou uspět obě (nárok se zabírá synchronně před jakýmkoli čekáním).

## Změna adresy při živém spojení

Quido v režimu TCP server obsluhuje **jednoho klienta**. Kontrola identity z průvodce je druhý klient, takže dokud je vlastní spojení integrace připojené,
je pokus o ověření téhož zařízení (např. pod jiným jménem či přesměrováním portu) odmítnut a dříve vypadal jako „nelze se připojit“.
*Překonfigurovat* proto nejdřív zkusí ověření; teprve když selže a vlastní spojení záznamu běží, **spojení pozastaví** (zavře socket; nic neposílá,
na výstupy nesahá), ověření zopakuje a pak buď znovu načte s novou adresou, nebo při chybě, jiném zařízení či zrušeném/opuštěném průvodci spojení **obnoví**
(také po 5 minutách). Nepoužívá se žádná zapisovací instrukce. Je-li záznam offline, nic se nepozastavuje.

## Průvodce výměnou

1. **Adresa náhrady.** Jen čtení (identita, počty, název/verze). Nic se nezapisuje ani nemění. Zařízení, které je právě připojené k tomuto záznamu,
   zůstane nedotčeno (průvodce nikdy nepozastaví živé ověřené spojení); offline staré zařízení nevadí, ani na stejné IP/portu.
2. **Náhled.** Vypíše kanály podle směru a čísla: společné, nové a chybějící; důsledky znovunačtení; práci s čítači.
3. **Potvrzení.** Před provedením se cíl znovu ověří a vše se zkontroluje. Změnil-li se od náhledu cíl, jeho vlastnictví nebo konfigurace,
   zobrazí se **nový náhled** a nic se neprovede. Po výslovném potvrzení se záznam přepne a **jednou znovu načte**.

### Fyzické důsledky (uvedeny v náhledu)

Znovunačtení použije stávající pravidla připojení pro **nové** zařízení, přesně jako při opětovném použití konfigurace (vlastník to výslovně přijal):

* trvalým výstupům s autoritou Home Assistantu se **uložený požadovaný stav** znovu použije, pokud se přečtený stav nového zařízení liší (zápis do relé, `0x20`);
* se správou notifikací *Automatic* se mohou zapsat nastavení notifikací nového zařízení (`0x10`/`0x15`);
* *spravovaná* hrana čítače se může zapsat (`0x6A`, což může vynulovat daný hardwarový čítač);
* během náhledu ani před potvrzením se nikdy nic nezapisuje; impulzní výstupy se nikdy neopakují.

## Stejný, menší, větší model

Kanály se přiřazují podle **směru a fyzického čísla** (vstup 3 ↔ vstup 3, výstup 2 ↔ výstup 2, teploměr 1 ↔ teploměr 1).

* **Stejný model a počty:** všechna zařízení, entity_id, názvy, oblasti, stav zakázání, volby a odkazy z automatizací / spouštěčů zařízení zůstanou.
* **Větší:** společné kanály si ponechají vše; nadbytečné kanály se vytvoří jako nově přidaná zařízení s běžnými výchozími hodnotami.
* **Menší:** chybějící kanály se **už neposkytují** (entity budou *nedostupné*), ale **nic se automaticky nemaže** — ani zařízení, ani entity, názvy, oblasti
  či nastavení, ani uložené volby. Vrátí se se stejnými identitami, pokud je bude mít i pozdější náhrada. Nechcete-li je, smažte je ručně. Jádro Home
  Assistantu tyto záznamy samo neodstraňuje (ověřeno v testech proti Home Assistantu 2026.12); integrace dříve mazala entity, které neposkytuje,
  a kanály nad rámec hardwaru už nemaže.
* Teploměry se řídí stejným pravidlem indexu v rámci možností nového zařízení; žádné chování se nevymýšlí.

## Měřiče (pulzní čítače)

* Nasbírané součty (impulzy i přepočtené kWh / m³), jednotka, koeficient a historie se **zachovají**. Dlouhodobé statistiky si drží identitu (stejná entity_id / unikátní ID).
* Surový čítač nového zařízení se **nikdy neporovnává** se starým. Starý surový kontrolní bod, doba chodu zařízení i případné okno hrany se zahodí;
  **první čtení nového zařízení je nová základna** a počítá se jako **jedna mezera v datech** (`data_gaps` +1). Přírůstky se počítají až poté.
  Spotřeba během výměny se nevymýšlí.
* Nelze-li nové zařízení zatím přečíst, součet zůstane a senzory čítače nesou `replacement_pending: true`, dokud základna neexistuje. Čítače kanálů,
  které nové zařízení nemá, si ponechají záznam a po návratu kanálu potřebují novou základnu.
* Fyzický *surový* senzor může skočit na novou hodnotu.

## Selhání se hlásí tak, jak proběhla

Náhledy, výsledky a chyby, které integrace sama vytváří (včetně popisků v nich), se řídí systémovým jazykem Home Assistantu (`hass.config.language`: česky pro každý jazyk `cs*`, jinak anglicky), zatímco názvy kroků a popisky polí se řídí jazykem rozhraní každého uživatele, takže se mohou lišit; Home Assistant nepředává průvodcům žádný jazyk jednotlivého uživatele.

Home Assistant drží záznam a data této integrace v oddělených úložištích, takže výměna **není jedna atomická transakce**:

1. nárok na cíl (v paměti) → 2. spojení záznamu se zastaví → 3. do dokumentu integrace (stále patří starému kusu) se uloží značka „starý → nový“
   → 4. záznam se přepne a znovu načte.

Selhání před krokem 4 nechá záznam beze změny; spojení záznamu, který běžel, se obnoví. Selže-li načtení po kroku 4, výsledek to řekne (záznam už ukazuje na nový kus);
běžné znovunačtení nebo restart práci dokončí, protože nový záznam dokument převezme sám. Pokud se zápis značky tiše ztratil (Home Assistant ho jen zaloguje), načtení
proběhne, ale úložiště záznamu je **cizí a jen pro čtení**; po načtení se to zjistí a ohlásí jako *uloženo, úložiště nepoužitelné* (samotný krok výměny do žádného Quida nic
nezapsal; znovunačtení mohlo použít stávající dobrovolnou politiku notifikací nového kusu, je-li správa notifikací *Automatic*, zatímco zápisy spravované hrany
čítače a obnovení relé se při nepoužitelném úložišti neprovádějí; takto to v tomto vydání zůstává; cílové stavy výstupů a součty čítačů předchozího kusu záznam nemá k dispozici). Obnova: vraťte soubor úložiště integrace ze zálohy a načtěte znovu,
nebo záznam odeberte a přidejte znovu (vynuluje cílové stavy a čítače). Bezpečná automatická obnova se nenárokuje; mimořádně vzácné složité obnovy jsou odloženy do budoucího vydání. Pokud se značka uložila, ale přepnutí se nikdy nezapsalo (např. pád),
starý záznam dál funguje a zbylá značka je neškodná. `Store.async_save` v Home Assistantu chyby zápisu na disk jen **zaloguje**, takže krok „uloženo“ není záruka trvanlivosti.

## Omezení

* Výsledek pro skutečné Quido při druhém TCP klientovi není zaznamenán (simulátor ho odmítne); ověření zvládá odmítnutý i mlčící koncový bod.
* Zde zaznamenané výsledky vycházejí ze simulátorů na loopbacku a Home Assistantu 2026.12.0 v procesu; žádný scénář výměny na skutečném hardwaru ani v živé instalaci Home Assistantu není zvlášť zaznamenán. Souhrnné hlášení vlastníka o testování na skutečném Quidu ETH tím není zpochybněno.
* Záznamy z doby před 0.1.10 (bez logického ID) nejsou pro výměnu podporovány (viz Identita); takový záznam odeberte a přidejte znovu.
