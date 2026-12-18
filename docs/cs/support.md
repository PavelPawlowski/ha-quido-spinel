# Matice podpory a stav přejímky

**Jazyk:** [English](../en/support.md) · Česky &nbsp;|&nbsp; Zpět na [rozcestník](index.md)

Tři různé úrovně — nikdy je nemíchejte:

* **Documented** (dokumentováno) = popsáno ve veřejném manuálu výrobce (s uvedením stránek).
* **Simulated** (simulováno) = ověřeno automatickými testy proti simulátoru na loopbacku a skutečnému jádru Home Assistantu.
* **Hardware** = chování skutečného modulu Quido. Vlastník hlásí, že integrace a všechny její funkce byly **otestovány na skutečném Quidu ETH**, navíc k simulátoru a skutečnému jádru Home Assistantu. Toto souhrnné hlášení platí. Jednotlivé scénáře, výsledky, přesný model a firmware i časování se v tomto repozitáři **zvlášť nezaznamenaly** a automatické testy hardware nepoužívají. Tabulka proto uvádí *souhrnné hlášení vlastníka; bez samostatného záznamu*: neznamená to tvrzení o úspěchu u jednotlivé funkce ani o modelu, firmwaru, časování či úplné kompatibilitě, a neznamená to, že funkce nebyla testována. Hlášení z dalších zařízení jsou vítána (jen model a verze firmwaru).

| Položka | Documented | Simulated | Hardware |
| --- | --- | --- | --- |
| Rámec 97, kontrolní součet, SIG, ACK | ano | ano | souhrnné hlášení vlastníka; bez samostatného záznamu |
| Vstupy `0x31`, notifikace `0x0D`/`0x0C`, čtení `0x11`/`0x16` | ano (s jednou nesrovnalostí v textu, viz [protocol.md](../technical/protocol.md)) | ano | souhrnné hlášení vlastníka; bez samostatného záznamu |
| Výstupy `0x20`, zpětné čtení `0x30` | ano | ano | souhrnné hlášení vlastníka; bez samostatného záznamu |
| Časovaný pulz `0x23`, zbývající čas `0x33` | ano (sémantika restartu pulzu zdokumentována) | ano | souhrnné hlášení vlastníka; bez samostatného záznamu (manuál neuvádí návrat kontaktu po ztrátě spojení) |
| Hardwarové čítače `0x60`/`0x6B`/`0xF1` (prvních 60 vstupů) | ano | ano | souhrnné hlášení vlastníka; bez samostatného záznamu (manuál neuvádí chování firmware při přetečení/resetu) |
| Teplota `0x58`/`0x51`/`0x1D` | ano | ano | souhrnné hlášení vlastníka; bez samostatného záznamu (zpoždění detekce ≈ 10 s podle manuálu) |
| Názvy `0x3B`/`0x3A` | délka ano, **kódování není zdokumentováno** | jen ASCII | souhrnné hlášení vlastníka; bez samostatného záznamu |
| Modely: libovolné Quido ETH, které na `0xF3 0x01` odpoví počty (changelog manuálu, s. 4, uvádí, že verze 4.50 přidala strojově čitelné počty I/O a dobu běhu, kde *verze* = `[hw].[sw]` z `0xF3`; je to jen důkaz z dokumentace: přijetí závisí na skutečné odpovědi, nikdy na čísle firmwaru) | počty ano | simulováno 8/8, 16/3, 30/3 (syntetická fixtura), 100/32, šířky bitů ve stylu 100/3 | souhrnné hlášení vlastníka o skutečném Quidu ETH; model a firmware se zde neuvádějí a úplná kompatibilita se netvrdí |
| Modely: záložní odvození jen po ČISTÉM ACK 02 na `0xF3 0x01`, platném textu `0xF3` svázaném s FA a přesném řetězci z `Quido ETH 3/0`, `10/1`, `4/4`, `8/8`, `30/3`, `60/3`, `100/3`, `0/2`, `2/2`, `2/16` a `2/32` | katalogové/manuálové tabulky modelů (jen důkaz o modelech: <https://en.papouch.com/io-modules/quido/ethernet/> uvádí 11 kombinací ETH včetně 2/2; <https://cdn.en.papouch.com/data/user-content/spolecne/quido_eth/012026/manual-quido-eth_en.pdf> tabulka 1 uvádí všechny kromě 2/2, u uvedených modelů s jedním teploměrem); manuál Spinel (<https://cdn.en.papouch.com/data/user-content/products/quido-standard-spolecne/quido-spinel_en.pdf>) určuje formát `0xF3` a dává příklady, ale **není** důkazem každé přesné historické odpovědi | simulováno, smyšlené FA/jednotky, řetězce modelů výrobce jen jako text | souhrnné hlášení vlastníka; výsledek pro jednotlivý řetězec se nezaznamenává |
| Zápisy zapnutí/masky notifikací `0x10`/`0x15` (přihlášení `automatic`) | ano (s. 17–19, manuál konkrétního Quida) | ano (věrný simulátor, záložní odvození single/whole/ACK02, maska 30 vstupů `3FFFFFFF`) | souhrnné hlášení vlastníka; bez samostatného záznamu jednotlivého zápisu |
| Zápisy hrany čítače `0x6A` (přihlášení u vstupu, `managed`) | ano (tabulky CZ 2020 + označený příklad čtení; tabulky 2023 souhlasí, popisky 2023 jsou obrácené) | ano (věrný simulátor včetně resetu při zápisu) | souhrnné hlášení vlastníka; bez samostatného záznamu jednotlivého zápisu; chování firmware při resetu se netvrdí |
| Gesta: krok držení T (nově 100–10000 ms, výchozí 250), mezera multiklik (nově 100–1000 ms, výchozí 200), N úrovní (společné N, výchozí 4), souběžné kanály | softwarové rozpoznávání, ne funkce manuálu | logika na falešných hodinách; živá cesta na loopbacku | souhrnné hlášení vlastníka; bez samostatného záznamu, žádná časování se netvrdí |
| Běh Home Assistantu 2026.12.0 (podřízená zařízení, Event API, nativní spouštěče/podmínka tlačítka) | ano (zdroj vydání) | **ano, celá sada na 2026.12.0** (dřívější vydání 2026.11.x se nepodporují) | nelze použít |
| Chování senzorů čítače v Energy dashboardu | — | jen metadata | souhrnné hlášení vlastníka; bez samostatného záznamu |
| Instalace přes Marketplace/HACS jako vlastní repozitář (aktualizace, odebrání a opětovné přidání nemají samostatný záznam; výchozí katalog HACS není součástí tvrzení) | — | offline nelze spustit | souhrnné hlášení vlastníka; hlášena úspěšná instalace, záznam po krocích se nevede |
| `hassfest` | — | kontrola GitHub Actions na `main` (commit `972aa0a`, Home Assistant 2026.12.0): úspěch | nelze použít |
| Validátor HACS | — | kontrola GitHub Actions na `main` (commit `972aa0a`, veřejný repozitář): úspěch | nelze použít |

Zařízení, jehož textový název/verze `0xF3` je odmítnut, mlčí nebo je poškozen, se odmítne (nepřijímá se jen podle výrobních údajů a počtů), což se může týkat některého staršího firmwaru; netvrdí se, že selžou všechna stará zařízení. Takové zařízení nahlaste s modelem a verzí firmwaru (žádná sériová čísla, MAC adresy ani zachycená komunikace). **Mezery ve výzkumu (nevymyšlené):** který firmware odpovídá na getio ACK 02, který firmware tiskne které pole `t` (chybějící pole `t` znamená 0 teploměrů, uvedené `t` se použije tak, jak je) a zda některý fyzický kus odpovídá na uvedené řetězce, není známo. Seznam modelů opravňuje záložní odvození; není důkazem, že hardware odpovídá stejně. Netvrdí se, že „všechny moduly Quido fungují“. Neznámé modely/počty se odmítnou jako nepodporované, nehádají se.

**Rozsah: podporováno je pouze Quido ETH (Spinel přes TCP).** USB, RS232/RS485, WIFI a další řady Quido i zařízení jiná než Quido se nepodporují a odmítnou se výslovnou chybou „only Quido ETH“; kompatibilita se všemi modely a firmware Quido ETH se netvrdí (viz souhrnné hlášení vlastníka výše).
