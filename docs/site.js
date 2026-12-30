'use strict';

const byId = id => document.getElementById(id);
const nav = byId('nav');
const menu = byId('menu');

function setMenu(open) {
  menu.setAttribute('aria-expanded', String(open));
  nav.classList.toggle('open', open);
  if (open) nav.querySelector('a').focus({preventScroll: true});
}

menu.addEventListener('click', () => setMenu(!nav.classList.contains('open')));
document.addEventListener('click', event => {
  if (!menu.contains(event.target)) setMenu(false);
});
document.addEventListener('focusin', event => {
  if (!nav.contains(event.target) && !menu.contains(event.target)) setMenu(false);
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && nav.classList.contains('open')) {
    setMenu(false);
    menu.focus();
  }
});

const domains = byId('domains');
byId('schema-toggle').addEventListener('click', event => {
  domains.hidden = !domains.hidden;
  event.currentTarget.setAttribute('aria-expanded', String(!domains.hidden));
});

let copyTimeout;
const copy = byId('copy');
copy.addEventListener('click', async () => {
  const text = byId('commands');
  let success = false;
  try {
    await navigator.clipboard.writeText(text.textContent);
    success = true;
  } catch {
    const range = document.createRange();
    range.selectNodeContents(text);
    window.getSelection().removeAllRanges();
    window.getSelection().addRange(range);
    try { success = document.execCommand('copy'); } catch {}
    if (success) window.getSelection().removeAllRanges();
  }
  copy.querySelector('span').textContent = success ? 'Copied' : 'Select & copy';
  copy.querySelector('use').setAttribute('href', success ? '#tick' : '#copy-icon');
  clearTimeout(copyTimeout);
  copyTimeout = setTimeout(() => {
    copy.querySelector('span').textContent = 'Copy';
    copy.querySelector('use').setAttribute('href', '#copy-icon');
  }, 2200);
});

function* instances(bound) {
  const payloads = [];
  for (const aux of [0, 1, null]) {
    for (const info of ['a', 'b', null]) {
      for (const val of [-1, 0, 1, null]) payloads.push({val, aux, info});
    }
  }
  const keys = [0, 1, 2];
  yield [];
  for (const id of keys) {
    for (const row of payloads) yield [{id, ...row}];
  }
  if (bound === 1) return;
  for (const a of keys) {
    for (const b of keys) {
      if (a >= b) continue;
      for (const x of payloads) {
        for (const y of payloads) yield [{id: a, ...x}, {id: b, ...y}];
      }
    }
  }
}

const examples = {
  range: {
    queries: ['<strong>MIN</strong>(val)', '<strong>MAX</strong>(val)'],
    predicate: '(<b>NOT</b> (id &lt; 0))',
    evaluate(rows) {
      const values = rows.filter(row => row.id <= 1 && !(row.id < 0) && row.val !== null).map(row => row.val);
      return values.length ? [[Math.min(...values)], [Math.max(...values)]] : [[null], [null]];
    },
    eq: 'At most one value qualifies. Both aggregates return it, or both return NULL.',
    neq: 'Two distinct values can now qualify. The minimum and maximum can disagree.'
  },
  bag: {
    queries: ['<strong>DISTINCT</strong> val', 'val'],
    predicate: '((id = 0 <b>OR</b> id = 1))',
    evaluate(rows) {
      const values = rows.filter(row => row.id <= 1 && (row.id === 0 || row.id === 1)).map(row => row.val);
      return [Array.from(new Set(values)), values];
    },
    eq: 'With at most one row, there are no duplicates for DISTINCT to remove.',
    neq: 'Different IDs can share a value. DISTINCT returns it once, while Query B keeps both copies.'
  }
};

function equalBags(a, b) {
  const sorted = list => JSON.stringify([...list].sort((x, y) => (x ?? -Infinity) - (y ?? -Infinity)));
  return a.length === b.length && sorted(a) === sorted(b);
}

const format = n => n.toLocaleString('en-US');
const value = x => x === null ? 'NULL' : typeof x === 'string' ? "'" + x + "'" : String(x).replace('-', '−');
const output = list => list.length ? list.map(value).join('\n') : 'No rows';
const slider = byId('scrub');
const reset = byId('reset');
let cases = [];
let first = -1;
let start = 0;

function inspect(index) {
  const record = cases[index];
  slider.value = String(index + 1);
  slider.setAttribute('aria-valuetext', 'Database ' + format(index + 1) + ' of ' + format(cases.length));
  byId('position').textContent = format(index + 1) + ' / ' + format(cases.length);
  byId('back').disabled = index === 0;
  byId('next').disabled = index === cases.length - 1;
  byId('instance-name').textContent = index === first ? 'First counterexample' : record.same ? 'Match on this database' : 'Counterexample';
  byId('rows').replaceChildren();
  if (record.rows.length === 0) {
    const cell = byId('rows').insertRow().insertCell();
    cell.colSpan = 4;
    cell.textContent = 'Empty table';
  }
  for (const data of record.rows) {
    const row = byId('rows').insertRow();
    for (const name of ['id', 'val', 'aux', 'info']) row.insertCell().textContent = value(data[name]);
    if (data.id > 1) {
      row.className = 'filtered';
      row.title = 'Both queries ignore this row because its id is 2.';
    }
  }
  byId('out-a').textContent = output(record.a);
  byId('out-b').textContent = output(record.b);
  byId('same').textContent = record.same ? '=' : '≠';
  byId('same').setAttribute('aria-label', record.same ? 'Same results' : 'Different results');
  reset.disabled = start === index;
}

function check() {
  const example = examples[byId('pair').value];
  const bound = Number(document.querySelector('input[name="bound"]:checked').value);
  byId('a').innerHTML = example.queries[0];
  byId('b').innerHTML = example.queries[1];
  for (const filter of document.querySelectorAll('.predicate')) filter.innerHTML = example.predicate;
  cases = [];
  let different = 0;
  for (const rows of instances(bound)) {
    const [a, b] = example.evaluate(rows);
    const same = equalBags(a, b);
    if (!same) different++;
    cases.push({rows, a, b, same});
  }
  first = cases.findIndex(record => !record.same);
  const equivalent = first === -1;
  document.querySelector('.verdict').classList.toggle('eq', equivalent);
  byId('sign').textContent = equivalent ? '=' : '≠';
  byId('conclusion').textContent = equivalent ? 'Equivalent within this schema' : 'Not equivalent';
  byId('why').textContent = equivalent ? example.eq : example.neq;
  byId('different').textContent = format(equivalent ? cases.length : different) + ' of ' + format(cases.length);
  byId('stat-label').textContent = equivalent ? 'databases give the same result' : 'databases give different results';
  slider.max = String(cases.length);
  start = equivalent ? 1 : first;
  reset.firstChild.textContent = equivalent ? 'Reset table ' : 'Reset to first difference ';
  inspect(start);
}

byId('pair').addEventListener('change', check);
for (const input of document.querySelectorAll('input[name="bound"]')) input.addEventListener('change', check);
slider.addEventListener('input', () => inspect(Number(slider.value) - 1));
byId('back').addEventListener('click', () => inspect(Number(slider.value) - 2));
byId('next').addEventListener('click', () => inspect(Number(slider.value)));
reset.addEventListener('click', () => inspect(start));
check();
