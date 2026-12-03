// Build a small local sprite from the installed Lucide library.
const fs = require('node:fs');
const path = require('node:path');
const lucide = require('lucide');

const icons = {
  'scan-line': 'ScanLine', search: 'Search', bookmark: 'Bookmark', moon: 'Moon', sun: 'Sun',
  rss: 'Rss', menu: 'Menu', 'arrow-up-right': 'ArrowUpRight', 'arrow-right': 'ArrowRight',
  'arrow-up': 'ArrowUp', 'arrow-down': 'ArrowDown', 'chevron-right': 'ChevronRight',
  'flask-conical': 'FlaskConical', sparkles: 'Sparkles', 'code-2': 'Code2', cpu: 'Cpu',
  'globe-2': 'Globe2', plus: 'Plus', copy: 'Copy', link: 'Link', 'share-2': 'Share2',
  'car-front': 'CarFront', smartphone: 'Smartphone', orbit: 'Orbit',
  clock: 'Clock', archive: 'Archive', check: 'Check', x: 'X',
};
const escape = (value) => String(value).replaceAll('&', '&amp;').replaceAll('"', '&quot;');
const elements = (nodes) => nodes.map(([tag, attrs]) => `<${tag} ${Object.entries(attrs).map(([key, value]) => `${key}="${escape(value)}"`).join(' ')}/>`).join('');
const symbols = Object.entries(icons).map(([id, name]) => {
  if (!lucide[name]) throw new Error(`Missing Lucide icon: ${name}`);
  return `<symbol id="${id}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${elements(lucide[name])}</symbol>`;
}).join('');
const assets = path.join(__dirname, '..', 'assets');
fs.mkdirSync(assets, { recursive: true });
fs.writeFileSync(path.join(assets, 'icons.svg'), `<svg xmlns="http://www.w3.org/2000/svg">${symbols}</svg>`);
fs.writeFileSync(path.join(assets, 'favicon.svg'), `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48"><rect width="48" height="48" rx="8" fill="#182a23"/><g transform="translate(8 8) scale(1.333)" fill="none" stroke="#d8ef91" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${elements(lucide.ScanLine)}</g></svg>`);
const license = path.join(path.dirname(require.resolve('lucide/package.json')), 'LICENSE');
fs.copyFileSync(license, path.join(assets, 'lucide-LICENSE.txt'));
console.log(`Built ${Object.keys(icons).length} Lucide icons.`);
