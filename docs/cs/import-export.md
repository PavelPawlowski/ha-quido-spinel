# Konfigurace kanálů: export a import v YAML

**Jazyk:** [English](../en/import-export.md) · Česky &nbsp;|&nbsp; Zpět na [rozcestník](index.md)

Od verze 0.1.8 umí volby integrace exportovat a importovat **integrační nastavení Home Assistantu pro všechny vstupy a výstupy** jako jeden
YAML dokument – například 100 vstupních kanálů lze připravit v editoru místo ručního nastavování po jednom. Není to konfigurace uložená
uvnitř Quida a do konfigurace samotného Quida se nic nezapisuje.

Úroveň důkazu: chování níže je **simulované** (skutečné jádro Home Assistantu 2026.12.0 v procesu, skutečný správce options flow, skutečné
registry zařízení a oblastí, loopback simulátor Quida, skutečné HTTP nahrání souboru v procesu). Pro prohlížeč, běžící
instalaci Home Assistantu ani běh této funkce na hardwaru není zaznamenán samostatný výsledek (souhrnné hlášení vlastníka o testování na skutečném Quidu ETH není zpochybněno; výsledky po funkcích se nezaznamenávají).

## Kde to je a co UI skutečně nabízí

*Nastavení → Zařízení a služby → Quido → Nastavit* má dvě nové položky menu.

- **Export konfigurace kanálů (YAML)** ukáže YAML v textovém poli. Options flow Home Assistantu neumí nabídnout stažení souboru, takže tu
  **není tlačítko ke stažení**: označte text, zkopírujte jej, vložte do editoru a uložte jako soubor `.yaml`.
- **Import konfigurace kanálů (YAML)** přijme **buď** vložený text, **nebo** nahraný soubor `.yaml` (právě jedno). Pole pro nahrání se objeví
  jen tehdy, je-li načtena komponenta `file_upload` (je v každé instalaci se standardním frontendem); jinak je k dispozici jen textové pole.
  Cesta nahrání (`/api/file_upload` → flow) byla v procesu vyzkoušena skutečným HTTP požadavkem, widget v prohlížeči ne.

Import je vždy: **ověření celého dokumentu → náhled → výslovné potvrzení → provedení → jeden reload**. Před potvrzením se nic nezapíše.

<p><a href="../assets/screenshots/cs/export-channel-configuration-yaml.png"><img src="../assets/screenshots/cs/export-channel-configuration-yaml.png" width="340" alt="Dialog Export konfigurace kanálů s textem YAML: format_version 1 a vstup Elektroměr"></a>
<a href="../assets/screenshots/cs/import-channel-configuration-yaml.png"><img src="../assets/screenshots/cs/import-channel-configuration-yaml.png" width="340" alt="Dialog Import konfigurace kanálů s prázdným polem Text YAML a oblastí pro nahrání souboru YAML"></a><br>
<sub>Vlevo: dialog <em>Export konfigurace kanálů</em> (text YAML je v poli; „Elektroměr“ je obecný příklad názvu). Vpravo: dialog <em>Import konfigurace kanálů</em> s polem pro vložení a oblastí
pro nahrání souboru. Snímky jsou z českého rozhraní; komentáře v exportovaném YAML a odkaz na dokumentaci v textu dialogu Import (zde starší znění `docs/import-export.cs.md`) jsou tak, jak je integrace vypsala. <a href="../assets/screenshots/cs/export-channel-configuration-yaml.png">Export v plné velikosti</a> · <a href="../assets/screenshots/cs/import-channel-configuration-yaml.png">Import v plné velikosti</a>.</sub></p>

Související návody: [configuration.md](configuration.md) · [rozcestník](index.md).

## Formát (`format_version: 1`)

```yaml
format_version: 1          # povinné; nepodporované verze se odmítnou
inputs:                    # volitelná mapa, klíč = kanál
  channel_001:             # klíč: "channel_" + přesně tři číslice, 001..255, každý klíč jednou
    name: "Vchodové dveře" # povinný text; "" = bez uživatelského názvu (zobrazí se hardwarový/výchozí)
    area: "Chodba"         # povinný text; "" = odebrat oblast; jinak NÁZEV EXISTUJÍCÍ oblasti
    profile: binary        # povinné: binary | gestures | counter
    invert: false          # volitelné, všechny profily
    binary:                # povinné: sekce se jménem profilu (binary | gestures | counter)
      device_class: door   #   volby profilu patří JEN sem; každá volba je volitelná
outputs:                   # volitelná mapa, klíč = kanál
  channel_001:             # 001..127
    name: ""
    area: ""
    type: switch           # povinné: switch | light | fan | siren | valve | button
    switch:                # povinné: sekce se jménem typu
      authority: ha
```

**Toto je jediný přijímaný tvar od verze 0.1.9** (0.1.8 používala seznamový tvar). Dřívější seznamový tvar (`inputs:` / `outputs:` jako seznam záznamů s polem `channel:`) se už
**nepřijímá** a odmítne se srozumitelnou chybou; žádný režim zpětné kompatibility neexistuje. Export vždy zapisuje klíčovaný tvar.

Pravidla (shodná v importu i v `channels.schema.json`, kromě uvedených výjimek):

- **Uvedený kanál je kompletní záznam** a nahradí celé integrační nastavení daného kanálu. Chybějící volitelný klíč znamená výchozí
  hodnotu níže, **nikdy** „ponechat stávající“. `null` se nepřijímá nikde. Neuvedené kanály se nemění žádným způsobem; soubor s menším počtem
  kanálů nic nemaže.
- **Klíče kanálů** jsou přesně `channel_` a tři ASCII číslice (`channel_001`, nikdy `channel_1`, `Channel_001` ani `1`): vstupy 001–255,
  výstupy 001–127, čítač jen 001–060. Klíč mimo pravidla je chyba (`bad_channel_key`). Klíč uvedený kdekoli dvakrát je duplicitní YAML klíč
  a parser odmítne celý soubor; nic se tiše nepřepíše. Čísla kanálů, která syntakticky platí, ale na cílovém modelu neexistují, jsou
  schválený případ „vynecháno s upozorněním“ (viz níže).
- **Profil / typ určuje právě jednu sekci**, pojmenovanou stejně, a ta je povinná (smí být prázdná: `binary: {}` = samé výchozí hodnoty).
  Chybějící sekce, sekce jiného profilu/typu, přebytečná sekce i volba profilu mimo svou sekci jsou chyby. `name`, `area`, `profile`/`type`
  a `invert` (všechny vstupní profily) zůstávají na úrovni kanálu.
- Neznámé klíče a klíče, které k profilu/typu nepatří, jsou chyba (nic se tiše neignoruje).
- Text bez mezer na začátku/konci a bez řídicích znaků (nejvýše 255 znaků). Hodnoty jako `"no"`, `"123"` dávejte do uvozovek – holé
  `no`/`yes`/`on`/`off` je v YAML logická hodnota a jako název se odmítne.
- Kde se čeká celé číslo, musí být celé (`250` nebo `250.0`, nikdy `250.5`).

| profil (sekce stejného jména) | klíče uvnitř sekce (výchozí) |
|---|---|
| všechny vstupy (na úrovni kanálu, ne v sekci) | `invert` (false) |
| `binary` | `device_class` (`none`; libovolná třída binárního senzoru HA), `binary_delay_ms` (0; 0–10000, krok 50), `binary_delay_mode` (`fixed` \| `restart`) |
| `gestures` | `max_clicks` (4; 1–10), `hold_ms` (250; 50–10000, krok 10), `gap_ms` (200; 50–1000, krok 10), `gesture_format` (`quido` \| `home_assistant`) |
| `counter` (jen vstupy 1–60) | `sensors` (`[total]`; raw, total, period, rate, converted, derived, každý nejvýše jednou), `unit_kind` (`none` \| `energy` \| `volume`), `coefficient` (kladné; povinné s jednotkou energy/volume, zakázané s `none`), `max_rate_hz` (50; 0,001–10000), `rate_window_s` (60; 10–3600), `counter_management` (`preserve` \| `managed`), `counter_edge` (`rising` \| `falling` \| `both`; povinné s `managed`, jinak zakázané) |

| typ výstupu (sekce stejného jména) | klíče uvnitř sekce (výchozí) |
|---|---|
| `switch`, `light`, `fan`, `siren`, `valve` | `authority` (`ha` \| `device`; výchozí `ha`) |
| `button` (jeden časovaný impulz) | `pulse_s` (0,5; 0,5–127,5, krok 0,5), `pulse_mode` (`wait` \| `restart`) |

Export obsahuje přesně tyto klíče s platnými hodnotami, všechny kanály zařízení a **jen** to: žádnou adresu/host/port, sériové číslo,
`entity_id`, živý stav relé/vstupů, hodnoty ani historii čítačů, interní generace/epochy, interval dotazování ani politiku notifikací (jde
o nastavení zařízení, ne kanálu). Název zařízení je název, který jste kanálu nastavili vy (`name_by_user`); oblast je její název, ne vnitřní id.

### Bezpečné čtení

Soubor čte omezený parser: nejvýše 512 KiB, jeden dokument, jen textové klíče; **duplicitní klíče, tagy, kotvy, aliasy a merge klíče se
odmítají**, s limitem uzlů. Ověření nikdy nic nezapisuje.

## Náhled, ověření a cílové zařízení

Strukturální pravidla výše na cíli nezávisí. Na cílovém zařízení závisí a v náhledu se kontrolují tyto:

- **Kanály nad rozsahem modelu.** Správně zapsaný kanál s číslem vyšším než počet vstupů/výstupů tohoto zařízení se **nepoužije**. Není to
  chyba: náhled jej uvede (`VYNECHÁNO …`). Ostatní kanály se po potvrzení provedou. Nezbude-li nic, import skončí „není co měnit“. Vynechané kanály
  se kontrolují jen strukturálně; názvy jejich oblastí se **nehledají**.
- **Oblasti.** Hledají se podle názvu (nejprve přesně, pak bez ohledu na velikost písmen a mezery); chybějící nebo nejednoznačná oblast import
  **zablokuje**; oblasti se nikdy nevytvářejí. `area: ""` oblast zařízení odebere. Zapisuje se jen název a oblast **zařízení** (kanálu); vlastní
  názvy/oblasti jednotlivých entit i jejich `entity_id` se nikdy nemění. Entity s vlastní oblastí si ji ponechají.
- **Změna domény/profilu.** Změna profilu nebo typu výstupu může nahradit entity (nové `entity_id`); náhled to řekne. Stabilní ID při změně
  domény se neslibuje; automatizace opravte po importu.
- **Dopady na hardware.** (Platí pro každou skutečnou změnu, protože každá skutečná změna integraci znovu načte.) Samotný import do Quida nic nezapisuje. Reload však nechá integraci spustit již dříve povolené funkce a náhled uvádí ty,
  které jsou z aktuálních dat skutečně možné: správa notifikací `automatic`; **spravovaná hrana čítače** (nová nebo změněná hrana vyžaduje
  **druhé výslovné potvrzení**, nezměněná ne); výstupy, jejichž uložený požadovaný stav se liší od hardwaru – reload jej znovu uplatní. Výstupy/impulzy:
  import nikdy neposílá příkaz do relé; změna typu nebo autority výstupu prochází stejnými kroky řadiče jako formulář voleb (nová epocha, nový základ,
  žádný příkaz). Čítače import nikdy nenuluje ani neodečítá; změna profilu pryč z `counter` uložené součty zachová.
- **Kanál shodný se současným nastavením** se nepřepisuje (zachová se uložené interní, např. generace čítače).

## Provedení, reload a selhání

Náhledy, výsledky a chyby, které integrace sama vytváří (včetně popisků v nich), se řídí systémovým jazykem Home Assistantu (`hass.config.language`: česky pro každý jazyk `cs*`, jinak anglicky), zatímco názvy kroků a popisky polí se řídí jazykem rozhraní každého uživatele, takže se mohou lišit; Home Assistant nepředává průvodcům žádný jazyk jednotlivého uživatele.

HA ukládá volby a registry odděleně, import tedy **není atomická transakce**. Pořadí: přechody řadiče výstupů (jen kde se mění sémantika; **všechny v jednom zápisu Store**, takže selhání zápisu nic nezmění; žádný příkaz do relé, jen čtení z hardwaru při změně autority na Home Assistant) →
názvy/oblasti zařízení → volby config entry (jen když se liší) → **jeden** standardní reload config entry po **jakékoli** skutečné změně (voleb a/nebo jen názvů/oblastí). Soubor, který nic nemění nebo obsahuje jen kanály nad rozsahem modelu, nic nezapíše a nic nenačte znovu. Reload restartuje spojení, časovače a entity a zapomene běžící impulzy (z návrhu jen v RAM).

Selže-li některý pozdější krok, předchozí kroky se vrátí zpět: názvy a oblasti zařízení se obnoví a změny režimu výstupů se vrátí dalším jedním zápisem do úložiště Home Assistantu. Při tom se smaže značka rozpracovaného importu, nastaví se epocha a autorita podle voleb a **dříve požadovaný stav výstupu se neobnoví**: cíl kanálu zůstane vymazaný a při příštím čtení se z hardwaru znovu převezme jeho skutečný stav (stejně jako při vrácení změn po startu). Nový základ se ukládá jen tehdy, když mezitím nikdo jiný neuložil nic novějšího. Pokud explicitní příkaz (služba, automatizace) po přečtení hardwaru uložil *novější* cíl, zastaralý základ se zahodí a platí ten novější, takže pozdější reload nikdy neodešle starý stav. Stejné pravidlo platí při startu a po obnovení spojení: před přečtením stavu hardwaru se poznamená, v jakém stavu jsou záznamy kanálů. Kanál, jehož záznam se mezitím změnil (import jeho cíl vymazal, nebo příkaz uložil nový), se podle zastaralého snímku ani nezakládá, ani nevynucuje. Přečte se čerstvý stav, a když to nejde, kanál počká na další připojení; do relé se přitom nic nezapíše. Kanály zůstávají na sobě nezávislé (žádný společný zámek; zámky kanálů v řadiči se nemění).

Pokud se při vracení změn nepodaří přečíst hardware nebo uložit základ, dotčené výstupy se jmenují jako kanály **bez základu**; jde o dva různé případy. Když se **hardware nepodařilo přečíst**, kanál nemá žádný požadovaný stav, čeká na čtení z hardwaru (`pending_bootstrap`) a příkaz mu je z tohoto důvodu odmítnut. Když čtení **proběhlo, ale základ se nepodařilo uložit**, kanál je zablokovaný úložištěm (není `pending_bootstrap`) a příkaz je odmítnut s chybou úložiště.

Oba stavy skončí až při dalším reloadu nebo obnovení spojení, které převezme základ ze skutečného čtení; kanál zablokovaný úložištěm jen tehdy, když úložiště zase funguje. Není slíbeno, že příkaz poté znovu projde. **Do relé se v žádném z těchto případů nic nezapíše.** Není-li dostupný samotný registr zařízení, všechny kanály importu se uvedou jako *neznámé*, nikdy jako nula. Hlášení o selhání nepředpokládá, že se vrácení zpět povedlo: uvede kanály, jejichž název či oblast **skutečně zůstaly změněné** (přečteno z registru), kanály, které se nepodařilo zpětně přečíst (neznámé), a výstupy, jejichž změnu režimu nešlo vrátit (při startu je reload srovná, aniž by cokoli poslal do relé).

Před zápisem se plán znovu sestaví ze skutečných dat; liší-li se volby, zařízení, oblasti, počty nebo hardwarová upozornění od potvrzeného,
import **nepokračuje** a ukáže nový náhled („zastaralé“). Každý výsledek se hlásí zvlášť:

| výsledek | význam |
|---|---|
| hotovo | volby a/nebo názvy/oblasti uloženy, entry se po jednom reloadu znovu načetla |
| není co měnit | soubor odpovídá současnému nastavení všech existujících kanálů (žádný reload ani zápis) |
| selhání (fáze …) | volby se **nezměnily**; hlášení uvádí skutečně zůstalé změny názvů/oblastí, nečitelné kanály a nedokončené přechody výstupů (reload je srovná; může se objevit oprava) |
| hotovo, neověřeno | volby a názvy/oblasti uloženy a integrace se restartovala, ale start pozastavil uvedené výstupy (přechod neodpovídá uloženým volbám) – viz poznámka ke Store níže |
| uloženo, start selhal | volby **byly** uloženy, ale integrace znovu nenaběhla; opravte spojení a integraci znovu načtěte; pro návrat naimportujte dřívější export |

**Omezení Store (přijaté, existující).** `Store` Home Assistantu selhání zápisu na disk (`WriteError`) zapíše do logu a nevyvolá výjimku, takže integrace o selhání uložení neví. Import proto nemůže zaručit trvanlivost a nic zde netvrdí o atomickém zápisu ani fsync. Pozorovat lze následek: chybí-li uložený přechod po reloadu, start kanál pozastaví (`mode_epoch_mismatch`/`authority_mismatch`) a import místo prostého úspěchu ohlásí „hotovo, neověřeno“ s kanály. Ztrátu zápisu, která takový nesoulad nezanechá, nelze zjistit. V žádném testovaném případě se nic neposlalo do relé.

HA ukládá config entries na disk asynchronně; zda import dokáže pozdější selhání disku zjistit, zde nebylo ověřeno. Testy pokrývají selhání registru, aktualizace voleb i reloadu.

**Obnova:** před importem si vždy uložte export fungující konfigurace. Jeho opětovný import obnoví integrační nastavení kanálů, které uvádí
(neobnoví hodnoty čítačů, výstupy ani entity_id – těch se import nikdy nedotkne).

## JSON Schema a VS Code

`custom_components/quido_spinel/channels.schema.json` je JSON Schema (draft 2020-12) dokumentu, vytvořené ze stejných konstant jako parser;
`tests/test_channels_schema.py` pomocí balíku `jsonschema` ověřuje, že schema a parser dávají stejný verdikt na pevném souboru případů i na 6000
náhodných záznamech (včetně chybných či přebytečných sekcí, plochých voleb a špatných klíčů). Rozsahy kanálů vyjadřují vzory na klíčích
`channel_NNN` (profil čítače jen 001–060). Schema nevyjádří: duplicitní klíče (JSON Schema duplicitní klíče nekontroluje; jazykový server YAML ve
VS Code je hlásí sám), YAML tagy/aliasy, existenci oblasti a počty kanálů cílového modelu – ty kontroluje jen import.

VS Code s rozšířením Red Hat *YAML*: zkopírujte `docs/examples/vscode-settings.json` do `.vscode/settings.json` (cestu upravte podle umístění
schématu, např. `/config/custom_components/quido_spinel/channels.schema.json` na připojeném sdílení konfigurace), nebo dejte na první řádek souboru
`# yaml-language-server: $schema=<cesta nebo URL>` (viz `docs/examples/channels-example.yaml`). Schema bylo ověřeno pomocí python-jsonschema;
zobrazení/chování ve VS Code (včetně zacházení rozšíření s `if/then`) **čeká na ověření** a zde vyzkoušeno nebylo.

Ukázkový dokument: [examples/channels-example.yaml](../examples/channels-example.yaml).
