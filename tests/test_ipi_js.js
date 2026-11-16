const assert = require('assert');
const Ipi = require('../static/ipi/ipi.js');

assert.deepStrictEqual(Ipi.mundPlan('Ja.', 50), [[50, 0.15], [50, 1], [300, 0]]);
assert.deepStrictEqual(Ipi.mundPlan('o, i', 10), [[10, 0.85], [30, 0], [10, 0.1], [10, 0.4]]);
assert.deepStrictEqual(Ipi.mundPlan('', 50), []);
assert.deepStrictEqual(Ipi.mischung(0), { unten: 0, oben: 1, alpha: 0 });
assert.deepStrictEqual(Ipi.mischung(0.5), { unten: 1, oben: 2, alpha: 0.5 });
assert.deepStrictEqual(Ipi.mischung(1), { unten: 2, oben: 3, alpha: 1 });
assert.deepStrictEqual(Ipi.mischung(2), { unten: 2, oben: 3, alpha: 1 });
assert.deepStrictEqual(Ipi.mischung(-1), { unten: 0, oben: 1, alpha: 0 });
console.log('ipi.js OK');
