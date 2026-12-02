#!/usr/bin/env node
/*
 * 產生 index.html 裡「繁體 → 簡體（只換字形）」的對照字串。
 * 遊戲介面固定文字選「简体」時，用這張表把繁體字換成簡體字；用語不換（台灣用字，只是字形用簡體）。
 * 用法：node tools/build_t2s.js          重新產生（改了介面文字、加了新字之後要跑）
 *       node tools/build_t2s.js --check  只檢查表是不是最新（不是最新結束碼 1）
 * 需要 opencc-js：cd tools && npm install opencc-js
 */
'use strict';
const fs = require('fs'), path = require('path');
let OpenCC; try { OpenCC = require('opencc-js'); } catch (e) { OpenCC = require(path.join(__dirname, 'node_modules', 'opencc-js')); }
const t2s = OpenCC.Converter({ from: 't', to: 'cn' });
const FILE = path.join(__dirname, '..', 'index.html');
const BEGIN = '/*T2S-BEGIN*/', END = '/*T2S-END*/';
let src = fs.readFileSync(FILE, 'utf8');
const a = src.indexOf(BEGIN), b = src.indexOf(END);
if (a < 0 || b < 0) { console.error('找不到 T2S-BEGIN／T2S-END 記號'); process.exit(2); }
const rest = src.slice(0, a) + src.slice(b + END.length);
const chars = [...new Set(rest.match(/[㐀-鿿]/g) || [])].sort();
let from = '', to = '';
for (const c of chars) { const s = t2s(c); if (s !== c && [...s].length === 1) { from += c; to += s; } }
const block = `${BEGIN}\nconst T2S_FROM = '${from}';\nconst T2S_TO   = '${to}';\n${END}`;
const out = src.slice(0, a) + block + src.slice(b + END.length);
if (process.argv.includes('--check')) { if (out !== src) { console.error('簡體對照表不是最新，請執行 node tools/build_t2s.js'); process.exit(1); } console.log('簡體對照表是最新的（' + from.length + ' 字）'); }
else { fs.writeFileSync(FILE, out); console.log('已更新簡體對照表（' + from.length + ' 字）'); }
