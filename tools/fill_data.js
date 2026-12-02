#!/usr/bin/env node
/*
 * 補題庫的「簡體」和「注音」欄（只補空的格子，已經填的不會動）。
 * 用法：cd tools && npm install opencc-js && node fill_data.js        （在 repo 根目錄執行 node tools/fill_data.js 也可）
 *   classifiers.csv：第 8 欄 簡體名詞、第 9 欄 英文（要手寫）、第 10 欄 注音（由拼音轉）
 *   measure-words.csv：第 4 欄 簡體、第 5 欄 注音
 * 簡體：只換字形（opencc 的 t→cn，不換用語；台灣用字照 Ben 的規定），腳→脚 這類跟其他遊戲一致。
 * 注音：由拼音轉；沒有聲調符號的音節一律當輕聲（˙ㄗ）。拼音本身照 GoodTeacher，這裡不改它。
 */
'use strict';
const fs = require('fs'), path = require('path');
const DATA = path.join(__dirname, '..', 'data');
let OpenCC; try { OpenCC = require('opencc-js'); } catch (e) { OpenCC = require(path.join(__dirname, 'node_modules', 'opencc-js')); }
const t2s = OpenCC.Converter({ from: 't', to: 'cn' });

/* ---- 拼音切成一字一段（同遊戲裡的 splitPinyin） ---- */
const PY_SYL = /^(?:(?:zh|ch|sh|[bpmfdtnlgkhjqxrzcsyw])?(?:iang|iong|uang|ueng|ang|eng|ing|ong|iao|ian|uai|uan|ai|ei|ao|ou|an|en|er|in|un|ia|ie|iu|ua|uo|ui|ue|a|o|e|i|u))$/;
function splitPinyin(py, n) {
  const chunks = (py || '').split(/[\s'’]+/).filter(Boolean);
  const bare = c => [...c].map(ch => ch.normalize('NFD')[0].toLowerCase()).join('');
  const go = (k, i, left) => {
    if (k === chunks.length) return left === 0 ? [] : null;
    if (left === 0) return null;
    const c = [...chunks[k].normalize('NFC')], b = bare(chunks[k].normalize('NFC'));
    for (let j = Math.min(c.length, i + 6); j > i; j--) {
      const syl = b.slice(i, j);
      if (!PY_SYL.test(syl) || (i > 0 && /^[aoe]/.test(syl))) continue;
      const rest = j === c.length ? go(k + 1, 0, left - 1) : go(k, j, left - 1);
      if (rest) return [c.slice(i, j).join(''), ...rest];
    }
    return null;
  };
  return go(0, 0, n);
}

/* ---- 一個音節：拼音 → 注音 ---- */
const INIT = { b:'ㄅ', p:'ㄆ', m:'ㄇ', f:'ㄈ', d:'ㄉ', t:'ㄊ', n:'ㄋ', l:'ㄌ', g:'ㄍ', k:'ㄎ', h:'ㄏ', j:'ㄐ', q:'ㄑ', x:'ㄒ', zh:'ㄓ', ch:'ㄔ', sh:'ㄕ', r:'ㄖ', z:'ㄗ', c:'ㄘ', s:'ㄙ' };
const FIN = { a:'ㄚ', o:'ㄛ', e:'ㄜ', ê:'ㄝ', ai:'ㄞ', ei:'ㄟ', ao:'ㄠ', ou:'ㄡ', an:'ㄢ', en:'ㄣ', ang:'ㄤ', eng:'ㄥ', ong:'ㄨㄥ', er:'ㄦ',
  i:'ㄧ', ia:'ㄧㄚ', io:'ㄧㄛ', ie:'ㄧㄝ', iao:'ㄧㄠ', iou:'ㄧㄡ', ian:'ㄧㄢ', in:'ㄧㄣ', iang:'ㄧㄤ', ing:'ㄧㄥ', iong:'ㄩㄥ',
  u:'ㄨ', ua:'ㄨㄚ', uo:'ㄨㄛ', uai:'ㄨㄞ', uei:'ㄨㄟ', uan:'ㄨㄢ', uen:'ㄨㄣ', uang:'ㄨㄤ', ueng:'ㄨㄥ',
  v:'ㄩ', ve:'ㄩㄝ', van:'ㄩㄢ', vn:'ㄩㄣ' };
const TONE_MARK = { '̄': 1, '́': 2, '̌': 3, '̀': 4 };
function syl2zy(syl) {
  let tone = 0, base = '';
  for (const ch of syl.normalize('NFD')) { if (TONE_MARK[ch]) tone = TONE_MARK[ch]; else base += ch; }
  base = base.toLowerCase().replace(/ü/g, 'v').replace(/ü/g, 'v');
  let ini = '', fin = base;
  const m = /^(zh|ch|sh|[bpmfdtnlgkhjqxrzcs])(.*)$/.exec(base);
  if (m) { ini = m[1]; fin = m[2]; }
  else if (/^y/.test(base)) {                       // y 開頭：yi→i、yu→v、其他 y 去掉；後面不是 i/u/v 開頭就補 i
    fin = base.slice(1);
    if (/^u/.test(fin)) fin = 'v' + fin.slice(1);
    else if (!/^i/.test(fin)) fin = 'i' + fin;
    if (fin === 'in' || fin === 'ing' || fin === 'i') { /* yin yi ying 已經是 i 開頭 */ }
  } else if (/^w/.test(base)) { fin = base.slice(1); if (!/^u/.test(fin)) fin = 'u' + fin; }
  if (ini && /^[jqx]$/.test(ini) && /^u/.test(fin)) fin = 'v' + fin.slice(1);          // ju → jü
  if (/^(zh|ch|sh|r|z|c|s)$/.test(ini) && fin === 'i') fin = '';                           // zhi chi shi ri zi ci si
  else {
    if (fin === 'iu') fin = 'iou'; else if (fin === 'ui') fin = 'uei'; else if (fin === 'un' && ini && !/^[jqx]$/.test(ini)) fin = 'uen';
    else if (fin === 'vn' || (fin === 'un' && /^[jqx]$/.test(ini))) fin = 'vn';
    if (fin === 'ue' && /^[jqxyn l]?$/.test(ini)) fin = 've';
  }
  if (fin !== '' && !(fin in FIN)) return null;
  const zy = (ini ? INIT[ini] : '') + (fin === '' ? '' : FIN[fin]);
  if (!zy) return null;
  if (tone === 0) return '˙' + zy;                // 沒有聲調符號＝輕聲
  return zy + ['', '', 'ˊ', 'ˇ', 'ˋ'][tone];
}
function py2zy(zh, py) {
  const parts = splitPinyin(py, [...zh].length);
  if (!parts) return null;
  const out = parts.map(syl2zy);
  return out.some(x => x === null) ? null : out.join(' ');
}

/* ---- CSV（簡單版：欄位不含逗號或引號時才用；有的話用雙引號包起來） ---- */
const parse = text => text.replace(/^﻿/, '').split(/\r?\n/).filter(l => l.trim() !== '').map(l => l.split(','));
const out = rows => '﻿' + rows.map(r => r.join(',')).join('\r\n') + '\r\n';

function run() {
  const warn = [];
  /* measure-words.csv */
  let p = path.join(DATA, 'measure-words.csv'), rows = parse(fs.readFileSync(p, 'utf8'));
  rows[0] = [...rows[0].slice(0, 3), '簡體', '注音'];
  for (const r of rows.slice(1)) {
    while (r.length < 5) r.push('');
    if (!r[3]) r[3] = t2s(r[0]);
    if (!r[4]) { r[4] = py2zy(r[0], r[1]) || ''; if (!r[4]) warn.push('量詞注音轉不出來：' + r[0] + ' ' + r[1]); }
  }
  fs.writeFileSync(p, out(rows));
  /* classifiers.csv */
  p = path.join(DATA, 'classifiers.csv'); rows = parse(fs.readFileSync(p, 'utf8'));
  rows[0] = [...rows[0].slice(0, 7), '簡體名詞', '英文', '注音'];
  for (const r of rows.slice(1)) {
    while (r.length < 10) r.push('');
    if (!r[7]) r[7] = t2s(r[2]);
    if (!r[9]) { r[9] = py2zy(r[2], r[3]) || ''; if (!r[9]) warn.push('名詞注音轉不出來：' + r[2] + ' ' + r[3]); }
    if (!r[8]) warn.push('缺英文：' + r[2]);
  }
  fs.writeFileSync(p, out(rows));
  warn.forEach(w => console.log('提醒：' + w));
  console.log('完成');
}
if (require.main === module) run();
module.exports = { py2zy, syl2zy, splitPinyin, t2s };
