const { chromium } = require('playwright');
const OUT = process.env.SHOTS || 'e2e-shots'; require('fs').mkdirSync(OUT, { recursive: true });
const [DIR_PW, AN_PW] = [process.env.E2E_DIRECTOR_PW, process.env.E2E_ANALYST_PW];
const B = process.env.BX_URL || 'http://127.0.0.1:8000';
const problems = [];
(async () => {
  const br = await chromium.launch();
  async function session(email, pw, pages, tag) {
    const ctx = await br.newContext({ viewport: { width: 1360, height: 900 } });
    const p = await ctx.newPage();
    p.on('console', m => { if (m.type() === 'error') problems.push(`[${tag}] console: ${m.text()} @ ${p.url()}`); });
    p.on('pageerror', e => problems.push(`[${tag}] pageerror: ${e.message}`));
    p.on('response', r => { const s = r.status(); if (s >= 400 && !(tag === 'analista' && s === 403)) problems.push(`[${tag}] HTTP ${s} ${r.request().method()} ${r.url()}`); });
    await p.goto(B + '/');
    await p.fill('input[type=email]', email); await p.fill('input[type=password]', pw);
    await p.click('button.btn');
    await p.waitForURL(/\/w\/.+\/overview/);
    for (const path of pages) {
      await p.goto(B + path); await p.waitForLoadState('networkidle');
      const txt = await p.locator('main').innerText();
      if (/Algo deu errado|Something went wrong/.test(txt)) problems.push(`[${tag}] error state on ${path}: ${txt.slice(0,200)}`);
      await p.screenshot({ path: `${OUT}/${tag}${path.replace(/\//g, '_')}.png`, fullPage: true });
    }
    return { ctx, p };
  }
  const all = ['overview','fronts','accounts','catalog','plays','kill-switches','ai','integrations','audit'];
  const { p } = await session('dir@binaryxz.com', DIR_PW, [...all.map(x => `/w/binary/${x}`), ...['overview','accounts','fronts'].map(x => `/w/demo/${x}`), '/w/core/fronts'], 'diretor');
  // interações: frente (409 sem prontidão não acontece pela UI: campo desabilitado), play, kill switch, IA em off, catálogo
  await p.goto(B + '/w/binary/plays'); await p.click('text=Rodar agora'); await p.waitForSelector('text=#1');
  await p.goto(B + '/w/binary/kill-switches'); await p.fill('form >> input >> nth=0', 'binary'); await p.fill('form >> input >> nth=1', 'teste e2e');
  await p.click('text=Acionar kill switch'); await p.waitForSelector('text=Liberar'); await p.click('text=Liberar'); await p.waitForLoadState('networkidle');
  await p.goto(B + '/w/binary/ai'); await p.waitForSelector('text=Polímata');
  await p.fill('main label:has-text("Motivo") input', 'teste e2e em off'); 
  const resp = p.waitForResponse(r => r.url().includes('/ai/tools/'));
  await p.click('text=Enviar'); const r = await resp;
  const off = r.status(); await p.waitForTimeout(300);
  await p.screenshot({ path: OUT + '/diretor_ai_off_action.png', fullPage: true });
  problems.splice(0, problems.length, ...problems.filter(x => !(x.includes('/ai/tools/criar_ia') && x.includes('409'))));
  console.log('ai action in off ->', off);
  await p.goto(B + '/w/binary/fronts'); await p.click('button.front >> nth=0'); await p.waitForSelector('[role=dialog]');
  await p.screenshot({ path: OUT + '/diretor_front_drawer.png' });
  await p.goto(B + '/w/demo/accounts'); await p.click('table a >> nth=0'); await p.waitForLoadState('networkidle');
  await p.screenshot({ path: OUT + '/diretor_account360.png', fullPage: true });
  await p.goto(B + '/w/binary/catalog'); await p.click('tbody button >> nth=0'); await p.waitForSelector('[role=dialog] pre');
  await p.screenshot({ path: OUT + '/diretor_catalog_item.png' });
  // idioma
  await p.selectOption('select[aria-label=idioma]', 'de-DE'); await p.goto(B + '/w/binary/overview'); await p.waitForLoadState('networkidle');
  await p.screenshot({ path: OUT + '/diretor_overview_de.png' });
  await p.selectOption('select[aria-label=idioma]', 'pt-BR');
  // analista: sem nav de auditoria/kill write; acesso direto à auditoria mostra "sem acesso"
  const a = await session('analista@binaryxz.com', AN_PW, ['/w/binary/overview', '/w/binary/kill-switches', '/w/binary/ai', '/w/binary/audit'], 'analista');
  const nav = await a.p.locator('nav').innerText();
  console.log('analista nav:', nav.replace(/\n/g, ' | '));
  // login errado
  const ctx = await br.newContext(); const lp = await ctx.newPage();
  await lp.goto(B + '/'); await lp.fill('input[type=email]', 'ninguem@binaryxz.com'); await lp.fill('input[type=password]', 'xxxxxxxxxxxxx'); await lp.click('button.btn');
  await lp.waitForSelector('[role=alert]'); console.log('bad login msg:', await lp.locator('[role=alert]').innerText());
  await br.close();
  const real = problems.filter(x => !x.includes('/api/auth/login') && !x.includes('/api/me') && !/console: Failed to load resource.*40[13]/.test(x));
  console.log('ignored (expected 401 before login / bad login):', problems.length - real.length);
  console.log(real.length ? 'PROBLEMS:\n' + real.join('\n') : 'NO PROBLEMS');
})().catch(e => { console.error('FAIL', e.message); process.exit(1); });
