const assert = require('assert');
const Ipi = require('../static/ipi/ipi.js');

// Sprechplan aus Text: [dauer_ms, öffnung, mundform] – Form aus dem Vokal (a / o = rund / e = breit), sonst null
assert.deepStrictEqual(Ipi.mundPlan('Ja.', 50), [[50, 0.15, null], [50, 1, 'a'], [300, 0, null]]);
assert.deepStrictEqual(Ipi.mundPlan('o, i', 10), [[10, 0.85, 'o'], [30, 0, null], [10, 0.1, null], [10, 0.4, 'e']]);
assert.deepStrictEqual(Ipi.mundPlan('', 50), []);
assert.deepStrictEqual(Ipi.mundPlan('üä', 10).map(p => p[2]), ['o', 'e']);

// Klangfarbe -> Mundform, relativ zum gelernten Durchschnitt der Stimme (z-Wert), mit Hysterese
assert.strictEqual(Ipi.klangForm(0, 'a'), 'a');
assert.strictEqual(Ipi.klangForm(-1, 'a'), 'o');            // dunkler als üblich: rund
assert.strictEqual(Ipi.klangForm(1, 'a'), 'e');             // heller als üblich: breit
assert.strictEqual(Ipi.klangForm(-0.6, 'a'), 'a');          // knapp innerhalb: bleibt A
assert.strictEqual(Ipi.klangForm(-0.6, 'o'), 'o');          // Hysterese: einmal rund, bleibt rund bis deutlich zurück
assert.strictEqual(Ipi.klangForm(-0.3, 'o'), 'a');

// Stimmstatistik: gleitender Mittelwert/Streuung des Klangschwerpunkts; z-Wert unabhängig von der Stimmlage
let st = { mittel: 1200, varianz: 250 * 250 };
for (let i = 0; i < 600; i++) { st = Ipi.klangStat(st, i % 2 ? 900 : 1500, 1000 / 60); }  // 10 s Stimme um 1200 ± 300
assert.ok(Math.abs(st.mittel - 1200) < 60, 'Mittel ' + st.mittel);
assert.ok(Math.abs(Math.sqrt(st.varianz) - 300) < 60, 'Streuung ' + Math.sqrt(st.varianz));
assert.ok(Ipi.klangZ(st, 800) < -1 && Ipi.klangZ(st, 1600) > 1, 'z-Werte');

// Daumenkino-Stufe: genau eine Stufe 0..n, mit Toleranz gegen Hin- und Herspringen
assert.strictEqual(Ipi.stufe(0, 9, null), 0);
assert.strictEqual(Ipi.stufe(1, 9, null), 9);
assert.strictEqual(Ipi.stufe(2, 9, null), 9);
assert.strictEqual(Ipi.stufe(-1, 9, null), 0);
assert.strictEqual(Ipi.stufe(0.5, 9, null), 5);          // 4,5 -> gerundet 5
assert.strictEqual(Ipi.stufe(0.5, 9, 4), 4);             // nahe an der alten Stufe: bleibt
assert.strictEqual(Ipi.stufe(0.62, 9, 4), 6);            // deutlich weg (5,58): springt
assert.strictEqual(Ipi.stufe(0.06, 9, 1), 1);            // 0,54 – noch innerhalb der Toleranz (0,55)
assert.strictEqual(Ipi.stufe(0.0, 9, 1), 0);

// Hüllkurve: schnell auf, langsamer zu, zeitbasiert (unabhängig von der Bildrate)
const auf = Ipi.huelle(0, 1, Ipi.ANSTIEG_MS);             // eine Anstiegszeit
assert.ok(auf > 0.6 && auf < 0.66, 'Anstieg ' + auf);     // 1 - e^-1 ≈ 0,632
const zu = Ipi.huelle(1, 0, Ipi.ANSTIEG_MS);              // gleiche Zeit beim Schließen: weniger weit
assert.ok(zu > 0.55 && zu < 0.75, 'Abfall ' + zu);        // e^(-40/90) ≈ 0,641 bleibt offen
assert.ok(Ipi.ANSTIEG_MS < Ipi.ABFALL_MS, 'öffnet schneller als es schließt');
let m = 0;
for (let i = 0; i < 4; i++) { m = Ipi.huelle(m, 1, 16); } // 4 Bilder à 16 ms
let m2 = 0;
for (let i = 0; i < 2; i++) { m2 = Ipi.huelle(m2, 1, 32); } // 2 Bilder à 32 ms – gleiches Ergebnis
assert.ok(Math.abs(m - m2) < 1e-9, 'bildratenunabhängig');
assert.strictEqual(Ipi.huelle(0.3, 0.3, 16), 0.3);

// Lautstärke -> Mundöffnung: leises Rauschen bleibt zu, laut wird ganz offen
assert.strictEqual(Ipi.pegelZuMund(0), 0);
assert.strictEqual(Ipi.pegelZuMund(0.01), 0);
assert.strictEqual(Ipi.pegelZuMund(0.5), 1);
const mitte = Ipi.pegelZuMund(0.08);
assert.ok(mitte > 0.3 && mitte < 0.7, 'mittel ' + mitte);
assert.ok(Ipi.pegelZuMund(0.05) < Ipi.pegelZuMund(0.1), 'steigend');

// Kontrast: relativ zur jüngsten Spitze – Silbentäler werden tiefer, die Spitze klingt langsam ab
let k = Ipi.kontrast(0.8, 0.05, 16);
assert.ok(k.spitze >= 0.8 - 1e-9 && k.z > 0.95, 'Spitze übernimmt, voll offen ' + JSON.stringify(k));
const tal = Ipi.kontrast(0.4, k.spitze, 16);               // halb so laut wie die Spitze
assert.ok(tal.z < 0.55 && tal.spitze < k.spitze, 'Tal tiefer, Spitze klingt ab ' + JSON.stringify(tal));
assert.strictEqual(Ipi.kontrast(0, 0.05, 16).z, 0);
const leise = Ipi.kontrast(0.1, 0.05, 16);                 // leise Passage: Mindest-Bezug 0,25 verhindert Übersteuern
assert.ok(leise.z < 0.5, 'leise bleibt klein ' + JSON.stringify(leise));
// Unterer Boden: bis 40 % der Spitze bleibt der Mund ganz zu (Pausen zwischen Silben, M/B/P)
assert.strictEqual(Ipi.kontrast(0.3, 0.8, 0).z, 0);         // 0,375 der Spitze -> zu
assert.ok(Ipi.kontrast(0.5, 0.8, 0).z > 0, 'über dem Boden öffnet er');

// Höchste Öffnung begrenzt: voll laut erreicht bei 9 Stufen höchstens Stufe 7
assert.strictEqual(Ipi.stufe(1 * Ipi.MAX_OEFFNUNG, 9, null), 7);

console.log('ipi.js OK');
