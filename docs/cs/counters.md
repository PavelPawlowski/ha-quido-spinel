# Pulzní čítače, energie, příkon a průtok

**Jazyk:** [English](../en/counters.md) · Česky &nbsp;|&nbsp; Zpět na [rozcestník](index.md). Technická pravidla účetní knihy (přetečení, reset, mezery, ukládání): [metering.md](../technical/metering.md) (anglicky).

Prvních 60 vstupů Quida má hardwarový pulzní čítač. Nastavte-li profil vstupu na **Pulzní čítač** (*Upravit vstup*), dostanete pro něj senzory čítače. Není to **fakturační měřidlo**: je to pohled Home Assistantu na dotazovaný hardwarový čítač.

## Co integrace s hardwarovým čítačem dělá

* Ve výchozím stavu se hardwarový čítač pouze **čte**. Integrace neposílá žádný reset ani odečet čítače. Režim čítače a vstupní filtr se nastavují v zařízení (vstupní filtr se nečte, nezobrazuje ani nespravuje).
* Reset, přetečení a dlouhý výpadek se rozpoznávají z doby běhu zařízení a vámi zadané meze *Maximální frekvence hran (1/s)* (výchozí 50 hran/s, rozsah 0,001–10000). Nejednoznačná období se zapíší jako **mezery v datech**, nehádají se; poslední součet zůstane.
* Součty ukládá Home Assistant a přežijí restart. Změna koeficientu se týká jen budoucích pulzů; historie se nepřepočítává.

## Dialog čítače

<p><a href="../assets/screenshots/cs/input-28-pulse-counter-sensors-and-conversion.png"><img src="../assets/screenshots/cs/input-28-pulse-counter-sensors-and-conversion.png" width="340" alt="Dialog pulzního čítače vstupu 28, horní část: senzory, Přepočtená veličina Energie (kWh), Pulzů na kWh 1000, Maximální frekvence hran 50, Okno výpočtu 60 s"></a><br>
<sub><strong>Část 1 ze 2 — horní část dialogu.</strong> Senzory, převod, maximální frekvence hran a okno výpočtu frekvence. Nápověda pod polem okna je na dolním okraji tohoto snímku useknutá; pokračuje v části 2. <a href="../assets/screenshots/cs/input-28-pulse-counter-sensors-and-conversion.png">V plné velikosti</a>.</sub></p>

<p><a href="../assets/screenshots/cs/input-28-pulse-counter-edge-mode-scrolled.png"><img src="../assets/screenshots/cs/input-28-pulse-counter-edge-mode-scrolled.png" width="340" alt="Dialog pulzního čítače vstupu 28 odrolovaný dolů: celá nápověda okna výpočtu, přepínač Potvrdit změnu koeficientu / jednotky, Režim hrany čítače Ponechat režim čítače Quida"></a><br>
<sub><strong>Část 2 ze 2 — tentýž dialog odrolovaný dolů</strong> (při pořízení snímku byl dialog odrolován; <em>Maximální frekvence hran</em> a <em>Okno výpočtu</em> se objevují znovu). Ukazuje úplnou nápovědu okna, potvrzovací přepínač změny koeficientu/jednotky a režim hrany čítače. <a href="../assets/screenshots/cs/input-28-pulse-counter-edge-mode-scrolled.png">V plné velikosti</a>.</sub></p>

**Senzory** (volba v dialogu; výchozí *Celkem pulzů*): *Surový hardwarový čítač*, *Celkem pulzů*, *Pulzů od posledního čtení*, *Frekvence pulzů* a — jen s jednotkou a koeficientem — *Energie / objem* (kWh nebo m³) a *Příkon / průtok* (W nebo m³/h).

**Převod:** *Přepočtená veličina* = *Energie (kWh)* nebo *Objem (m³)*; *Pulzů na kWh / na m³* je koeficient (výchozí 1000). Koeficient je počet pulzů na jednotku při **použitém režimu hrany hardware**: při počítání *Obě hrany* (`both`) může jeden fyzický pulzní cyklus dát dva pulzy, takže koeficient nastavte podle toho, jak čítač počítá. Změna koeficientu nebo jednotky vyžaduje potvrzovací přepínač. Změna koeficientu platí od dalšího intervalu (interval přes změnu se zapíše jako mezera v datech a nepřevádí se); změna mezi energií a objemem začne nový součet a nová ID entit, aby statistiky nikdy tiše nepokračovaly s jinou veličinou.

## Prakticky: okno výpočtu frekvence (plynulost × odezva)

*Frekvence pulzů*, *Příkon* a *Průtok* jsou **odhad** z pulzů, které úspěšná čtení čítače zjistila během posledního **okna** W (*Okno výpočtu / timeout příkonu a průtoku (s)*, celé sekundy 10–3600, výchozí 60). Totéž W je **timeout do nuly**. Je nezávislé na *Interval čítačů v zařízení (s)* (výchozí 5 s; viz [configuration.md](configuration.md)), které nemění a nemusí se mu přizpůsobovat.

* **Delší okno → plynulejší, pomalejší reakce, lépe rozliší pomalejší zátěže.** Krátký výkyv se zprůměruje a po vypnutí zátěže hodnota klesá pomalu.
* **Kratší okno → rychlejší odezva, ale skokovější a častěji 0.** Každý pulz je velký krok a pomalá zátěž může mezi dvěma pulzy klesnout na 0.
* **Jakmile je okno pokryté** (od základní hodnoty uplynulo celé W), odpovídá jeden započtený pulz `1/W` frekvence; ve wattech je jeden pulz `3 600 000 / (pulzů_na_kWh × W)`. Během prvního W po základní hodnotě je hodnota počet zjištěných pulzů dělený **skutečně uplynulým časem** (1 pulz po 5 s je tedy 0,2 pulzu/s, ne `1/W`). Příklady pro pokryté okno při 1000 pulzech/kWh:

| Okno W | Výkon na jeden pulz | Zhruba pro |
| --- | --- | --- |
| 30 s | 120 W | rychlá reakce, jen zátěže v řádu stovek wattů |
| 60 s (výchozí) | 60 W | obecné použití |
| 120 s | 30 W | plynulejší u středních zátěží |
| 300 s | 12 W | malé pomalé zátěže |
| 600 s | 6 W | velmi malé zátěže; reaguje pomalu |

### Proč nízká zátěž ukazuje nuly

Přesně `0` se zveřejní po celém okně bez zjištěného pulzu. Je to **odhad z timeoutu, ne důkaz, že zátěž je skutečně nulová.** S intervalem pulzů `3 600 000 / (příkon_W × pulzů_na_kWh)` sekund může zátěž, jejíž interval je delší než W, mezi dvěma pulzy ukázat `0`. Příklad z návrhových poznámek: **12 W na měřidle s 2000 pulzy/kWh dá jeden pulz asi za 150 s, takže okno 120 s může mezi dvěma pulzy hlásit `0`.** Zvolte okno výrazně delší než nejpomalejší interval pulzů, který chcete rozlišit (pravidlo palce, ne záruka: dva až tři pulzy na okno dají stabilnější hodnotu). Nízké zátěže také mohou střídat `1/W` a 0; to je kvantizace, ne chyba.

### Co ještě hodnotu ovlivňuje

* Po restartu Home Assistantu, znovupřipojení nebo selhaném čtení je frekvence **neznámá** a první platné čtení je jen základní hodnota. Dokud neuplyne celé W, zůstane neznámá, dokud se nezjistí pulz (potom pulzy ÷ uplynulý čas). Když se nezjistí žádný pulz, **první úspěšné čtení po jednom celém čistém okně W zveřejní přesně `0`** (nezůstane neznámá). Výjimka: po překročení vnitřní paměťové meze (v diagnostice `recovering`) zůstane hodnota neznámá, dokud neuplyne celé čisté okno.
  Krátce po základní hodnotě může jeden brzký pulz ukázat vysokou hodnotu (1 pulz po 5 s = 360 W při 2000 pulzech/kWh).
* Pulzy se přiřazují čtení, které je zjistilo (kvantizační chyba až jeden interval čítače na každém konci); okno kratší než interval čítače není průměr.
* Změna okna restartuje odhad tohoto vstupu (neznámý do nové základní hodnoty). Nemění čítač, součty ani interval čtení.
* Odhad žije jen v paměti a nikdy nezapisuje do Quida ani do úložiště. Diagnostika Home Assistantu ukazuje u kanálu `window_s`, `phase`, počet `overflows` a zámek obnovy.
* **Netvrdí se:** pro tento odhad nejsou zaznamenány žádné údaje o přesnosti ani časování a žádný výsledek v panelu *Energie*. Je to metoda s uvedenými omezeními, ne zaručené měření.

## Nastavení počátečního stavu měřidla (jen v Home Assistantu)

*Nastavit → Čítač: počáteční stav / korekce / vynulování* (jen vstupy s profilem čítače).

<p><a href="../assets/screenshots/cs/input-6-counter-action-initial-offset.png"><img src="../assets/screenshots/cs/input-6-counter-action-initial-offset.png" width="340" alt="Dialog akce čítače vstupu 6: Akce Počáteční stav (jednou), prázdné pole Odečet v kWh nebo m³, přepínač Potvrzuji tuto změnu vypnutý"></a><br>
<sub>Akce čítače vstupu 6 (<em>Počáteční stav</em>). Do Quida se nic nezapisuje. <a href="../assets/screenshots/cs/input-6-counter-action-initial-offset.png">V plné velikosti</a>.</sub></p>

| Akce | Účinek |
| --- | --- |
| *Počáteční stav (jednou)* (`initial_offset`) | přičte počáteční odečet vašeho měřidla k přepočtenému součtu, **jen jednou** (druhý pokus se odmítne) |
| *Korekce součtu* (`adjust`) | nastaví přepočtený součet na zadaný odečet (součet pulzů se nemění) |
| *Vynulovat součet* (`reset_total`) | nastaví součet pulzů i přepočtený součet na nulu; pozdější pulzy se neztratí ani nezapočítají dvakrát |

Každá akce vyžaduje potvrzovací přepínač a mění **jen vlastní součet Home Assistantu** — nikdy hardwarový čítač ani jeho režim. Hodnoty musí být konečné a ≥ 0 a musí být nastavena jednotka a koeficient (kromě vynulování). Snížený součet vidí statistiky Home Assistantu jako nový cyklus; historie před ním se nepřepisuje.

## Správa hrany čítače (volitelné, může vynulovat hardwarový čítač)

*Režim hrany čítače* ve výše uvedeném dialogu je ve výchozím stavu *Ponechat režim čítače Quida*: režim se jen čte. Volba *Spravovat hranu čítače* (*Náběžná hrana (0→1)* `rising`, *Sestupná hrana (1→0)* `falling` nebo *Obě hrany* `both`; pole *Počítaná hrana*) a její potvrzení dovolí integraci zapsat započítávanou hranu **jednoho vstupu** (`0x6A`) po čerstvém čtení, jen když se liší, nejvýše jednou za bootstrap (každé nové spojení, nový bootstrap na témže spojení po opětovném zapnutí podřízeného zařízení nebo po poklesu doby běhu Quida a výslovné opakování v *Opravách* začínají jeden povolený pokus). Nikdy se nedotkne vstupního filtru, jiných kanálů ani selektoru 0.

* **To může hardwarový čítač vynulovat a ovlivní to jiné spotřebitele.** Home Assistant si ponechá součty a začne novou základní hodnotu, ale impulzy v nejistém okně nelze obnovit a frekvence zůstane neznámá, dokud nebudou souvislé vzorky. Ztracená odpověď neznamená, že se nic nestalo; výsledek se ověřuje zpětným čtením.
* Opuštění *Spravovat hranu čítače* ponechá zařízení tak, jak je; automatický návrat neexistuje. Chování vašeho firmware (reset při zápisu režimu) zde není ověřeno.

Odkazy na pravidla a nápravu: [metering.md](../technical/metering.md) (anglicky), [recovery.md](recovery.md).
