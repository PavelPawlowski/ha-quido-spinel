# Praktická upozornění a omezení

**Jazyk:** [English](../en/warnings.md) · Česky &nbsp;|&nbsp; Zpět na [rozcestník](index.md). Podrobnosti: [installation.md](installation.md), [counters.md](counters.md), [inputs-outputs.md](inputs-outputs.md), [configuration.md](configuration.md), [troubleshooting.md](troubleshooting.md), [recovery.md](recovery.md).


Integrace ve výchozím stavu nastavení zařízení jen čte. Zápisy do hardware jsou omezené a oddělené; tato stránka shrnuje, co je potřeba vědět dřív, než je zapnete.

## Notifikace změn

* Výchozí volba je *Ponechat nastavení Quida*: integrace čte stav notifikací a nic nezapisuje. Bez zapnutých notifikací se vstupy jen dotazují a **gesta tlačítek nevzniknou**.
* *Spravovat notifikace automaticky* je výslovné přihlášení. Integrace pak smí zapnout notifikace a nastavit masku **pro všechny vstupy zařízení (device-wide)**; to může ovlivnit jiné klienty téhož Quida a krátce přerušit události vstupů.
* Přečtení konfigurace zpět **není důkazem**, že notifikace dorazí do Home Assistantu. Neúspěch nebo nejistý výsledek se hlásí, neopakuje se naslepo ani se nevrací.
* **Přepnutí zpět na *Ponechat* ani odebrání integrace předchozí nastavení Quida neobnoví**: zařízení zůstane tak, jak je.
* Pokrytí notifikacemi je sjednocením obou režimů; o dostupnosti entity gesta nerozhoduje a dotazování nikdy nevytvoří stisk, uvolnění, kliknutí ani podržení.

## Pulzní čítače

* Hardwarový čítač se pouze čte; integrace neposílá reset ani odečet a vstupní filtr se nečte ani nespravuje. Samotná volba profilu čítače nic nezapisuje.
* *Spravovat hranu čítače* je zvlášť potvrzené přihlášení pro jeden vstup: po novém přečtení režimu zapíše jeho režim jen když se liší, nejvýše jednou za bootstrap (nové spojení, nový bootstrap po opětovném zapnutí podřízeného zařízení nebo po poklesu doby běhu Quida a výslovné opakování v Opravách).
* **Takový zápis může hardwarový čítač vynulovat: Home Assistant si ponechá součty a začne novou základní hodnotu, ale impulzy v nejistém okně nelze obnovit, souvislost měření se přeruší a frekvence zůstane neznámá, dokud nebudou souvislé vzorky.** Ovlivní to i jiné spotřebitele čítače. Ztracená odpověď neznamená, že se nic nestalo. Automatický návrat neexistuje.
* Počáteční stav, korekce a vynulování (*Čítač: počáteční stav / korekce / vynulování*) mění jen součet v Home Assistantu, nikdy hardwarový čítač.
* Frekvence, příkon a průtok jsou odhad z okna (výchozí 60 s, 10–3600 s). Dokud neuplyne celé okno, je hodnota počet pulzů ÷ skutečně uplynulý čas; po celém okně je to počet ÷ okno a bez jediného pulzu v okně se zveřejní přesně 0 — to je odhad z timeoutu, ne důkaz nulového odběru. Pomalé zátěže potřebují delší okno. Čítač není fakturační měřidlo.

## Výstupy

* Samotná změna typu výstupu relé nesepne. S autoritou *Home Assistant* se poslední požadavek po restartu nebo obnově spojení **znovu provede** (rozsvícené světlo se po výpadku proudu zase rozsvítí).
* Když výstup stále mění něco jiného, vynucování se po třech pokusech zastaví. **Opakování konfliktu v Opravách může vynutit uložený cíl, a tedy sepnout nebo rozepnout relé.** Potvrzení pulzu a nový základ pozastaveného výstupu povel do relé neposílají.
* **Stav pulzu se drží jen v paměti: restart nebo znovunačtení Home Assistantu ho zapomene** (včetně historie dřívějších pulzů). Neříká to nic o skutečném časovači v zařízení ani o fyzickém stavu zátěže — po restartu během pulzu zkontrolujte zařízení. Pulz se nikdy neopakuje ani nepřehrává; nové stisky se při nedostupném Quidu odmítnou.

## Úložiště a vypnutí

* Pokud disk zápis odmítne, `Store` Home Assistantu chybu jen zaloguje a integrace to nezjistí: může přesto přepnout výstup nebo započítat impuls a stav na disku může zaostávat. Pád nebo výpadek napájení může ztratit poslední změnu.
* Při vypínání Home Assistantu integrace přestane zařízení posílat nové požadavky; bajty už předané síti nelze vzít zpět.
* Odebrání záznamu smaže uložené cíle, účetní knihy čítačů a názvy tohoto zařízení; odinstalace samotného kódu je ponechá. Znovunačtení uložený stav neruší, kromě stavu pulzu výše.

## Rozsah

Podporováno je pouze Quido ETH (Spinel přes TCP). Testování na hardwaru je souhrnné hlášení vlastníka; výsledky jednotlivých funkcí nejsou zvlášť zaznamenány ([support.md](support.md)).
