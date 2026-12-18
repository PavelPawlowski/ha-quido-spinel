# Instalace, aktualizace, návrat na starší verzi, odebrání

**Jazyk:** [English](../en/installation.md) · Česky &nbsp;|&nbsp; Zpět na [rozcestník](index.md)

Tato příručka vás provede od nenastaveného Quida ETH po běžící integraci. Pro každodenní nastavení pokračujte v [configuration.md](configuration.md).

| Cesta | Stav |
| --- | --- |
| **Marketplace / HACS jako vlastní repozitář** (doporučeno) | vlastník hlásí úspěšnou instalaci tímto způsobem |
| **Ruční zkopírování** | zdokumentováno; průvodce přidáním zařízení pokrývají testy se simulátorem |

Integrace se instaluje z adresy repozitáře na GitHubu; zařazení do výchozího katalogu HACS se netvrdí.

## 1. Podporovaný hardware a požadavky

* **Pouze Quido ETH** (Spinel formát 97 přes TCP, Quido v režimu **TCP server**). USB, RS232/RS485, WIFI a další řady Quido, UDP ani Quido jako TCP klient se nepodporují; takové zařízení se odmítne chybou „only Quido ETH is supported“.
* **Home Assistant 2026.12.0 nebo novější** (nativní spouštěče tlačítka a API podřízených zařízení). Automatické testy běží na 2026.12.0 se skutečným jádrem; maximální verze se nevynucuje.
* Textový název/verze `0xF3` musí uvádět řadu přesně `Quido ETH`. Použitelný text `0xF3` je **nutný**: zařízení, které jej odmítne, neodpoví nebo vrátí poškozený text, je odmítnuto („no usable name/version text“), i když jeho výrobní údaje a počty vypadají věrohodně. Některý starší firmware tak může být odmítnut (neznámo, že selžou všechna stará zařízení); pokud je to váš případ, založte issue jen s modelem a verzí firmwaru — nikdy ne sériová čísla, MAC adresy ani zachycenou komunikaci.
* **Počty vstupů/výstupů/teploměrů** se čtou ze zařízení strojově čitelným požadavkem `0xF3`, kdykoli na něj zařízení odpoví. Manuál výrobce uvádí jen to, že firmware 4.50 tento požadavek přidal; o podpoře rozhoduje skutečná odpověď zařízení, ne číslo firmwaru.
  Jen když zařízení na požadavek výslovně odpoví „neplatná instrukce“ (ACK 02), počty se odvodí z přesných řetězců modelu `Quido ETH 3/0`, `10/1`, `4/4`, `8/8`, `30/3`, `60/3`, `100/3`, `0/2`, `2/2`, `2/16` a `2/32` (platný text `0xF3` svázaný s výrobní identitou je přesto nutný; timeout, poškozený text či jiná chybová odpověď se odmítne; nulový počet vstupů či výstupů je povolen jen u `3/0` a `0/2`).
  Seznam vychází z katalogu kombinací kanálů výrobce (<https://en.papouch.com/io-modules/quido/ethernet/>); jde jen o důkaz *modelů*. Co starší firmware skutečně odpovídá, **není známo**, a výsledek pro jednotlivý uvedený řetězec není zaznamenán. Žádný konkrétní model ani firmware se neuvádí jako ověřený a úplná kompatibilita se netvrdí (viz [support.md](support.md)).
* **Síť:** některý firmware omezuje počet souběžných TCP klientů a přístup přes WEB/SNMP/Modbus; Spinel Terminal a Home Assistant se mohou vzájemně vylučovat. Zavřete jiné klienty Spinelu. Nevystavujte port Spinelu mimo svou LAN.

## 2. Příprava Quida

Integrace ve výchozím stavu nastavení zařízení jen čte. V Quidu (Spinel Terminal nebo webová stránka zařízení):

1. Nastavte síťový režim **TCP server** a poznamenejte si lokální **datový TCP port** (ne port webu ani Modbusu).
2. **Notifikace změn** (jednovstupové `0x15` a/nebo celovstupové `0x10`) jsou potřeba pro okamžité vstupy a gesta tlačítek. Zvolte jednu ze dvou cest:
   * **Ponechat nastavení Quida (výchozí).** Notifikace zapnete sami v zařízení. Integrace je jen *čte*.
   * **Spravovat notifikace automaticky (výslovné přihlášení).** Běžící integrace smí notifikace zapnout a nastavit masku. Týká se to všech vstupů zařízení (device-wide), může to ovlivnit jiné klienty téhož Quida a krátce přerušit události vstupů; přečtená konfigurace není důkazem, že notifikace dorazí do Home Assistantu, a selhání či nejistý výsledek se hlásí, neopakuje se naslepo ani se nevrací zpět. Volba sama o sobě nemění filtry, síť ani názvy a je oddělená od ovládání výstupů a správy hrany čítačů. Přepnutí zpět na Ponechat nastavení Quida i odebrání integrace ponechají konfiguraci zařízení tak, jak právě je, a žádnou dřívější konfiguraci neobnoví.
   Bez notifikací integrace jen dotazuje (výchozí 30 s), zobrazí upozornění v *Opravách* a **gesto tlačítka nemůže vzniknout**.
3. **Pulzní čítače:** nastavte v zařízení režim čítače (hrany) a vstupní filtr. Ve výchozím stavu integrace jen čte režim čítače; vstupní filtr se nečte, nezobrazuje ani nespravuje. Samotná volba profilu čítače nikdy nezapisuje. Jen zvlášť potvrzená správa hrany jednoho vstupu (*Spravovat hranu čítače*) smí po čerstvém čtení `0x6B` odeslat jeden zápis `0x6A`, když se režim liší; to může hardwarový čítač vynulovat, ovlivní jiné spotřebitele a impulzy v nejistém okně nelze obnovit (Home Assistant si ponechá součty a začne novou základní hodnotu). Viz [counters.md](counters.md).

## 3. Instalace integrace

### Marketplace / HACS (vlastní repozitář)

1. V Home Assistantu otevřete Marketplace (HACS) a přidejte vlastní repozitář z odkazu na GitHub.
2. Zadejte `https://github.com/PavelPawlowski/ha-quido-spinel` a zvolte typ **integrace**.
3. Nainstalujte (stáhněte) *Quido ETH (Spinel TCP)* a případně restartujte Home Assistant.

Přesné názvy nabídek se mezi verzemi Home Assistantu a HACS liší; české názvy položek HACS zde proto neuvádíme (nebyly ověřeny). Jen pro Marketplace zabudovaný do Home Assistantu je v českém překladu rozhraní Home Assistantu (frontend 20261125.6) položka *Přidat z odkazu*, typ *Integrace* a tlačítko *Nainstalovat*; u HACS se mohou lišit.

### Ruční zkopírování

Zkopírujte složku `custom_components/quido_spinel` tohoto repozitáře do `<config>/custom_components/` a restartujte Home Assistant.

## 4. Přidání zařízení

*Nastavení → Zařízení a služby → Přidat integraci → Quido ETH (Spinel TCP)*, zadejte adresu a datový TCP port.

<p><a href="../assets/screenshots/cs/add-quido-eth-device.png"><img src="../assets/screenshots/cs/add-quido-eth-device.png" width="420" alt="Dialog Přidat Quido ETH: prázdné pole Hostitel nebo IP adresa a Datový TCP port 10001"></a><br>
<sub>Dialog <em>Přidat Quido ETH</em>. Port 10001 je výchozí; použijte datový port nastavený v Quidu. <a href="../assets/screenshots/cs/add-quido-eth-device.png">V plné velikosti</a>.</sub></p>

Kontrola připojení se připojí jen na tuto adresu, přečte výrobní údaje, počty vstupů/výstupů a název/verzi a nic nezapisuje; stav notifikací nečte. Následuje potvrzení modelu a počtů a vaše volba notifikací; poté se záznam vytvoří a běžící záznam použije zvolená pravidla (*Ponechat nastavení Quida* nebo *Spravovat notifikace automaticky* u notifikací, hrana čítače u vstupu, výstupy). Adresu lze později změnit přes *Přenastavit* u záznamu (jen u téhož fyzického kusu); vyměněný kus použije [průvodce výměnou](replacement.md).

Dále nastavte profil každého vstupu a typ každého výstupu v [inputs-outputs.md](inputs-outputs.md).

## 5. Aktualizace, návrat na starší verzi, odebrání

* **Aktualizace:** přes Marketplace (HACS) nebo nahrazením složky a restartem. Uložené cíle a součty čítačů zůstanou. Předem si zálohujte konfiguraci; nic v tomto repozitáři se vašeho konfiguračního adresáře nedotýká.
* **Návrat na starší verzi:** starší verze, která narazí na novější schéma úložiště, nechá úložiště nedotčené a jen pro čtení s položkou v *Opravách*; nainstalujte znovu novější verzi. Návrat na verzi, která ještě ukládala stráže pulzů, může po restartu hlásit *Pulz na výstupu N vyžaduje potvrzení* (viz [recovery.md](recovery.md)).
* **Odebrání záznamu** (Nastavení → Zařízení a služby → Quido → Smazat): smaže uložené cíle, případná zbytková data stráže pulzu, účetní knihy čítačů a metadata názvů tohoto zařízení; nic neposílá do Quida a nikdy nepřepne výstup.
* **Odinstalace samotného kódu:** záznamy ani uložená data nemaže (záznam se pak nenačte). **Reload/restart:** ponechá uložené cíle, účetní knihy čítačů a metadata názvů, ale **zapomene stav pulzů uchovávaný v paměti** (čekající či neověřené pulzy a jejich historii); neříká to nic o skutečném časovači v zařízení ani o fyzickém stavu zátěže, takže po restartu během pulzu zkontrolujte zařízení.

Potíže? Viz [troubleshooting.md](troubleshooting.md).
