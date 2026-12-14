// Базовый аудит структуры, безопасности и HTML/CSS/JS инвариантов лендинга.
// Запуск: node verify_site.js <путь_к_папке_сайта>

const fs = require('fs');
const path = require('path');

const targetDir = process.argv[2] || 'cosmetology-site';
const root = path.resolve(targetDir);

const requiredFiles = ['index.html', 'css/styles.css', 'js/data.js', 'js/app.js'];
const errors = [];

for (const f of requiredFiles) {
  const full = path.join(root, f);
  if (!fs.existsSync(full)) errors.push('MISSING: ' + f);
  else if (fs.statSync(full).size === 0) errors.push('EMPTY: ' + f);
}

if (errors.length === 0) {
  const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8');
  const css = fs.readFileSync(path.join(root, 'css/styles.css'), 'utf8');
  const appJs = fs.readFileSync(path.join(root, 'js/app.js'), 'utf8');

  if (!html.includes('<html lang="ru">')) errors.push('Missing lang="ru"');
  if (!html.includes('rel="icon"')) errors.push('Missing favicon');
  if (html.includes('<iframe')) errors.push('Eager <iframe> found in HTML (use click-to-load facade)');

  const imgSrcs = [...html.matchAll(/<img[^>]+src="([^"]+)"/g)].map(m => m[1]);
  for (const src of imgSrcs) {
    if (!src.startsWith('http') && !src.startsWith('data:')) {
      if (!fs.existsSync(path.join(root, src))) errors.push('Broken img src: ' + src);
    }
  }

  if (!css.includes('[hidden]') || !css.includes('display: none !important')) {
    errors.push('Missing [hidden] { display: none !important; } in CSS');
  }
  if (!css.includes('prefers-reduced-motion')) errors.push('Missing prefers-reduced-motion');

  if (appJs.includes('innerHTML')) errors.push('Unsafe innerHTML found in app.js');
  if (appJs.includes('toISOString')) errors.push('toISOString() found in app.js (use local date formatting)');
}

if (errors.length) {
  console.error('AUDIT_FAILED:\n' + errors.join('\n'));
  process.exit(1);
}

console.log('AUDIT_PASSED:', root);
