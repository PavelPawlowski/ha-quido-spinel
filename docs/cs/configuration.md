# Konfigurace (volby, intervaly, notifikace, úložiště)

**Jazyk:** [English](../en/configuration.md) · Česky &nbsp;|&nbsp; Zpět na [rozcestník](index.md). Nastavení jednotlivých kanálů: [inputs-outputs.md](inputs-outputs.md), [counters.md](counters.md).

Veškeré nastavení je v *Settings → Devices & services → Quido → Configure* (menu *Quido options*). *Reconfigure* v nabídce záznamu (tři tečky) mění jen adresu a port **téhož** fyzického kusu; jiný kus použije *Replace the Quido device* ([replacement.md](replacement.md)).

| Položka menu | K čemu slouží | Příručka |
| --- | --- | --- |
| General (intervals and notifications) | intervaly dotazování, pravidlo notifikací | tato stránka |
| Edit an input | profil, binární senzor, gesta, pulzní čítač | [inputs-outputs.md](inputs-outputs.md), [counters.md](counters.md) |
| Edit an output | typ, autorita, pulzní tlačítko | [inputs-outputs.md](inputs-outputs.md) |
| Counter: offset / adjustment / reset | počáteční stav, korekce či vynulování součtu v Home Assistantu | [counters.md](counters.md) |
| Export / Import channel configuration (YAML) | mnoho kanálů najednou, záloha | [import-export.md](import-export.md) |
| Replace the Quido device | výměna fyzického kusu se zachováním entit | [replacement.md](replacement.md) |

## Obecné volby (General)

<p><a href="../assets/screenshots/general-options-polling-and-notifications.png"><img src="../assets/screenshots/general-options-polling-and-notifications.png" width="340" alt="Dialog General: Poll interval 30 s, Hardware counter interval 5 s, Input notifications Keep Quido settings"></a><br>
<sub>Dialog <em>General</em> s výchozími hodnotami. <a href="../assets/screenshots/general-options-polling-and-notifications.png">V plné velikosti</a>.</sub></p>

* **Poll interval** (výchozí 30 s, celé sekundy 5–300): úplné čtení vstupů, výstupů a teploty.
* **Hardware counter interval** (výchozí 5 s, celé sekundy 1–60): čte jen hardwarové čítače nastavených čítacích vstupů a bez nich nedotazuje vůbec. Kratší interval více zatěžuje Quido i Home Assistant; 30 s / 5 s je výchozí návrh, nikoli certifikované nastavení. Interval je nezávislý na okně výpočtu frekvence u čítače ([counters.md](counters.md)).
* **Input notifications:** *Keep Quido settings* (výchozí; integrace jen čte a žádná nastavení notifikací nezapisuje) nebo *Manage notifications automatically* (výslovné přihlášení, pro všechny vstupy zařízení). Před zapnutím automatického režimu si přečtěte upozornění v [installation.md](installation.md#2-příprava-quida): může ovlivnit jiné klienty téhož Quida, krátce přerušit události vstupů a přepnutí zpět na *Keep* předchozí konfiguraci neobnoví.

Pokrytí notifikacemi je sjednocením obou režimů (režim jednoho vstupu pokrývá všechny vstupy, maska ve formátu 97 maskované vstupy). Zobrazuje se v diagnostice a v *Repairs*, ale **nerozhoduje o dostupnosti entity gesta**: ověřená živá notifikace se k logice gest dostane vždy. Dotazování jen obnovuje úrovně vstupů a nikdy nevytvoří stisk, uvolnění, kliknutí ani podržení. Upozornění v *Repairs* se objeví jen tehdy, když není pokryto nic. „Nastaveno“ (přečteno ze zařízení) není „doručení pozorováno“ (od posledního nastavení nebo obnovy spojení přišla skutečná zpráva o vstupu); diagnostika ukazuje obojí zvlášť.

## Úložiště a vypnutí (co čekat)

* Cíle, součty čítačů a metadata názvů používají standardní úložiště Home Assistantu (`Store`). Hlásí-li úložiště chybu výjimkou (poškozený nebo cizí soubor, selhávající backend), nic se do zařízení neodešle a změna se nepovažuje za uloženou. Nezměněné čítače se při každém čtení nezapisují.
* **Známé omezení:** když disk zápis odmítne, `Store` Home Assistantu chybu pouze zaloguje a integraci ji nesdělí; v tomto vzácném případě integrace neví, že uložení selhalo, a může přesto přepnout výstup nebo započítat impuls, přičemž stav na disku může zaostávat. Pád nebo výpadek napájení může ztratit poslední změnu (bez záruky fsync). Uložení přijaté ve chvíli, kdy se Home Assistant už vypíná, zapíše později sám Home Assistant a nelze je zrušit.
* **Vypnutí:** jakmile se Home Assistant začne vypínat, integrace neodešle zařízení žádný nový požadavek (ani čtení, ani zápis), odmítá povely, přestane dotazovat i znovu připojovat, zahodí čekající časovače gest a zavře spojení, aniž by čekala na zařízení. Bajty, které už byly předány síti, nelze vzít zpět. Položka nastavená úplně poprvé poté, co Home Assistant už spustil své úlohy vypnutí, signál nedostane.

## Záloha a přenos nastavení

Exportujte konfiguraci kanálů jako YAML ([import-export.md](import-export.md)) a uložte si textovou kopii nastavení všech vstupů a výstupů. Je to soubor nastavení Home Assistantu, ne vlastní konfigurace Quida, a neobsahuje adresu, `entity_id` ani hodnoty čítačů.
